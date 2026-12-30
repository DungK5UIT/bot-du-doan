"""Chạy bot với Metaculus giả và AI giả, không tốn tiền, không cần mạng.  uv run python thu_nghiem.py"""
import json, os, re, sys, threading, time
from datetime import date, datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import numpy as np

nay = datetime.now(timezone.utc)
iso = lambda n: (nay + timedelta(days=n)).isoformat().replace("+00:00", "Z")
NOP, CMT, GOI, GOI_THU_TU, CHE_DO = {}, {}, [], [], {"het_tien": False}


def cau(i, loai, ten, dong, **k):
    return {"id": 1000 + i, "published_at": iso(-1), "nr_forecasters": 1, "forecasts_count": 1,
            "projects": {"tournament": [{"slug": "minibench"}], "default_project": {"id": 1}},
            "question": {"id": i, "title": ten, "type": loai, "status": "open", "description": "nền",
                         "resolution_criteria": "theo nguồn chính thức", "fine_print": "", "open_time": iso(-1),
                         "scheduled_close_time": iso(dong), "scheduled_resolve_time": iso(14), "unit": "USD",
                         "group_variable": "", "my_forecasts": {"history": k.pop("lich_su", [])}, **k}}


def thang(lo, hi, n=None):
    s = {"range_min": lo, "range_max": hi, "nominal_min": lo, "nominal_max": hi, "zero_point": None,
         "inbound_outcome_count": n, "continuous_range": None}
    return s


CAU = [cau(1, "binary", "Will ABC close above 110?", 5),
       cau(2, "multiple_choice", "Who wins?", 3, options=["Đỏ", "Xanh", "Khác"]),
       cau(3, "numeric", "ABC price?", 2, scaling=thang(50.0, 200.0), open_upper_bound=True, open_lower_bound=False),
       cau(4, "discrete", "How many cuts?", 4, scaling=thang(-0.5, 9.5, 10), open_upper_bound=False,
           open_lower_bound=False),
       cau(5, "binary", "Already done", 1, lich_su=[{"forecast_values": [0.5, 0.5], "start_time": 1.0e9,
                                                      "end_time": None}]),
       cau(6, "binary", "CAUHONG", 1)]
# Giải phụ Animal Futures: trống cho tới bước 6. Máy chủ giả trả câu theo đúng giải được hỏi
ANIMAL = []
GIA_TRI = {"sonnet": .60, "sol": .70, "helium": .80, "opus": .90}
# Lệnh claude giả: cùng tham số và cùng kiểu trả lời như Claude Code thật
CLAUDE_GIA = """
import json, os, sys
sys.path.insert(0, {thu_muc!r})
import thu_nghiem as t
a = sys.argv
assert not any(os.environ.get(k) for k in ("METACULUS_TOKEN", "OPENROUTER_API_KEY", "ANTHROPIC_API_KEY"))
m, cu = a[a.index("--model") + 1], a[a.index("--tools") + 1]
loi = sys.stdin.buffer.read().decode()
if os.environ["CLAUDE_CODE_OAUTH_TOKEN"] == "het":
    print(json.dumps(dict(is_error=True, api_error_status=429, result="You've hit your session limit")))
    sys.exit(1)
sys.stdout.reconfigure(encoding="utf-8")
print(json.dumps(dict(is_error=False, result=t.ai_gia(m + (":online" if cu else ""), loi))))
"""


def ai_gia(model, loi):
    GOI.append((model, loi))
    hang = next((v for k, v in GIA_TRI.items() if k in model), .5)
    if "End with exactly one JSON object" in loi:   # chế độ treo: một lần gọi làm hết
        assert ":online" in model and ("Mechanical baseline" in loi or "DAIHAN" in loi)
        dai = "This is a long-dated question" in loi        # câu dài hạn phải dùng đề riêng, câu MiniBench thì không
        assert dai == ("DAIHAN" in loi) and dai != ("Lessons from earlier closed rounds" in loi)
        if "CAUHONG" in loi:
            return "chịu"
        if "DAIHAN cham" in loi:
            time.sleep(20)
        if "DAIHAN số lộn" in loi:
            return 'Lý do\n{"10": 424242, "20": 1, "40": 1, "60": 1, "80": 1, "90": 1}'
        if "thang log" in loi:
            return 'Lý do\n{"10": 60000, "20": 65000, "40": 72000, "60": 78000, "80": 90000, "90": 99000}'
        if '"p": [' in loi:
            return 'Lý do {x}\n{"p": [60, 30, 10]}'
        if '"p": probability' in loi:
            return 'Lý do\n{"p": 65}'
        if "How many cuts" in loi:                 # câu đếm: nhiều mốc trùng nhau
            return 'Lý do\n{"10": 0, "20": 0, "40": 0, "60": 0, "80": 1, "90": 2}'
        t = 105
        return "Lý do\n" + json.dumps({str(m): t + d * t / 20 for m, d in
                                         ((10, -3), (20, -2), (40, -.5), (60, .5), (80, 2), (90, 3))})
    if ":online" in model:
        return "ABC hiện 105 USD (2026-12-26)."
    if "Reply with one JSON object only" in loi:
        return 'Đây: {"markets": ["ABC price"], "source": "yahoo", "id": "ABC", "threshold": 110}'
    if "haiku" in model:                          # vai đọc kết quả
        if "CAUHONG" in loi:
            return "không đọc được"
        so = [float(x) for x in re.findall(r"KQ=([\d.]+)", loi)]
        if "prediction_in_decimal" in loi:
            return json.dumps({"prediction_in_decimal": so[-1]})
        if "predicted_options" in loi:
            return json.dumps({"predicted_options": [{"option_name": o, "probability": p} for o, p in
                                                     (("Đỏ", so[-1]), ("Xanh", .9 - so[-1]), ("Khác", .1))]})
        t = float(re.findall(r"TAM=([\d.]+)", loi)[-1])
        return json.dumps([{"percentile": p, "value": t + d * t / 20} for p, d in
                           ((.1, -3), (.2, -2), (.4, -.5), (.6, .5), (.8, 2), (.9, 3))])
    if "CAUHONG" in loi:
        return "CAUHONG"
    return f"Suy nghĩ... KQ={hang} TAM={(4 if 'How many cuts' in loi else 105) + hang * 1}"


class H(BaseHTTPRequestHandler):
    def tra(self, d, ma=200):
        b = json.dumps(d).encode()
        self.send_response(ma)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        assert self.headers["Authorization"] == "Token gia"
        off = int(re.search(r"offset=(\d+)", self.path).group(1)) if "offset=" in self.path else 0
        m = re.search(r"/posts/(\d+)/", self.path)
        if m:                                       # bảng điểm hỏi từng câu
            q = next(c for c in CAU if c["id"] == int(m.group(1)))["question"]
            return self.tra({"question": {**q, "resolution": "yes", "my_forecasts": {
                "score_data": {"spot_peer_score": 12.5} if q["id"] == 1 else {}}}})
        g = "animal" if "tournaments=33016" in self.path else "mini"
        self.tra({"results": [] if off else ANIMAL if g == "animal" else CAU})

    def do_POST(self):
        d = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if "chat/completions" in self.path:
            if CHE_DO["het_tien"]:
                return self.tra({"error": {"message": "Insufficient credits", "code": 402}}, 402)
            nd = "\n".join(m["content"] if isinstance(m["content"], str) else json.dumps(m["content"], ensure_ascii=False)
                           for m in d["messages"])
            return self.tra({"id": "x", "object": "chat.completion", "created": 1, "model": d["model"], "choices": [
                {"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": ai_gia(d["model"], nd)}}],
                "usage": {"prompt_tokens": 4000, "completion_tokens": 2000, "total_tokens": 6000}})
        if "forecast" in self.path:
            for x in d:
                NOP[x["question"]] = x
                GOI_THU_TU.append(x["question"])
        else:
            CMT[d["on_post"]] = d
        self.tra({}, 201)

    def log_message(self, *a):
        pass


def soat_cdf(c, n, mo_duoi, mo_tren):
    """Luật của Metaculus cho câu hỏi số."""
    c = np.array(c)
    assert len(c) == n + 1, len(c)
    b = np.diff(c)
    assert (b >= 0.01 / n - 1e-9).all() and (b <= 0.2 * 200 / n + 1e-9).all(), (b.min(), b.max())
    assert (c[0] >= 0.001 - 1e-9) if mo_duoi else abs(c[0]) < 1e-9
    assert (c[-1] <= 0.999 + 1e-9) if mo_tren else abs(c[-1] - 1) < 1e-9


def thu_animal(bot_dung):
    """6. Giải phụ: làm sau MiniBench, có hạn mức, làm lại theo lịch, hỏng không lây, không lộ dự đoán."""
    import io, logging
    from contextlib import redirect_stderr, redirect_stdout
    import animal
    from forecasting_tools import MetaculusClient
    luc = lambda n: (nay - timedelta(days=n)).timestamp()
    ls = lambda n, het=None: [{"forecast_values": [0.5, 0.5], "start_time": luc(n), "end_time": het}]
    so = lambda: json.loads(Path("so_tay.json").read_text())

    def chay(*them):
        NOP.clear(), GOI_THU_TU.clear()
        kho = io.StringIO()
        with redirect_stdout(kho), redirect_stderr(kho):
            ma = bot_dung.main(["--giai", "minibench", *them])
        return ma, kho.getvalue()

    os.environ.update(CLAUDE_CODE_OAUTH_TOKEN="gia", GITHUB_ACTIONS="true")
    giu = list(CAU)
    CAU[:] = [c for c in giu if c["id"] in (1001, 1002)]
    ANIMAL[:] = [
        cau(21, "binary", "DAIHAN luật?", 180), cau(22, "binary", "DAIHAN sắp đóng?", 2),
        cau(23, "numeric", "DAIHAN thang log", 180, scaling={**thang(30000., 200000.), "zero_point": 0.0},
            open_upper_bound=True, open_lower_bound=False),
        cau(24, "multiple_choice", "DAIHAN chọn?", 3000, options=["Đỏ", "Xanh", "Khác"]),
        cau(25, "date", "DAIHAN ngày nào?", 180, scaling=thang(1.8e9, 1.9e9), open_upper_bound=True,
            open_lower_bound=True),
        cau(26, "binary", "DAIHAN mới làm", 180, lich_su=ls(13)),
        cau(27, "binary", "DAIHAN đủ 14 ngày", 180, lich_su=ls(15)),
        cau(28, "binary", "DAIHAN rất xa, chưa đủ 30", 3000, lich_su=ls(20)),
        cau(29, "binary", "DAIHAN bị gỡ vì hết hạn", 3000, lich_su=ls(5, luc(1))),
        cau(30, "binary", "DAIHAN đã đóng", -1)]
    # Tắt được
    NOP.clear()
    assert bot_dung.main(["--giai", "chi_minibench"]) == 0 and set(NOP) == {1, 2}
    # Lượt đầu: MiniBench trước, rồi 3 câu mới, câu sắp đóng trước
    ma, ra = chay()
    assert ma == 0 and GOI_THU_TU == [2, 1, 22, 21, 23], (GOI_THU_TU, ra)
    assert abs(NOP[21]["probability_yes"] - .65) < 1e-6 and len(NOP[23]["continuous_cdf"]) == 201
    assert (np.diff(NOP[23]["continuous_cdf"]) > 0).all()
    assert CMT[1021]["is_private"]
    assert "bỏ 1 câu dạng lạ" in ra and not re.search(r"65 ?%|0\.65|72000|60\.0", ra), ra
    # Lượt sau: Metaculus giả không nhớ, sổ tay nhớ nên không làm lại; rồi tới câu đến hạn
    ma, ra = chay()
    assert GOI_THU_TU == [2, 1, 24, 27, 29], (GOI_THU_TU, ra)
    ma, ra = chay()
    assert GOI_THU_TU == [2, 1] and "0 câu tới lượt" in ra, (GOI_THU_TU, ra)
    # Trần 9 câu trong 24 giờ
    ANIMAL[:] = [cau(40 + i, "binary", "DAIHAN thêm", 100 + i) for i in range(6)]
    chay()
    assert GOI_THU_TU == [2, 1, 40, 41, 42]
    ma, ra = chay()
    assert GOI_THU_TU == [2, 1] and "3 câu tới lượt" in ra
    # MiniBench còn câu chờ thì giải phụ nhường
    Path("so_tay.json").unlink()
    chay("--so-cau", "1")
    assert GOI_THU_TU == [2], GOI_THU_TU
    # Câu hỏng: không nộp, không lộ số trong nhật ký, 3 lần thì nghỉ; câu sau vẫn làm
    ANIMAL[:] = [cau(50, "numeric", "DAIHAN số lộn", 10, scaling=thang(0., 9.), open_upper_bound=True,
                     open_lower_bound=True), cau(51, "binary", "DAIHAN tốt", 20)]
    ma, ra = chay()
    assert ma == 0 and GOI_THU_TU == [2, 1, 51] and "HỎNG" in ra and "424242" not in ra, ra
    chay(), chay(), chay()
    assert so()["animal"]["hong"]["50"][0] == 3 and "6" not in so()
    d = so()
    d["animal"]["hong"]["50"][1] = luc(8)
    Path("so_tay.json").write_text(json.dumps(d))
    chay()
    assert so()["animal"]["hong"]["50"][0] == 4          # nghỉ đủ 7 ngày thì thử lại
    # Quá giờ thì cắt, lượt vẫn xanh
    ANIMAL[:] = [cau(60, "binary", "DAIHAN cham", 10)]
    cu = animal.asyncio.wait_for

    class A:                                             # rút ngắn đồng hồ riêng cho module animal
        def __getattr__(self, k):
            return getattr(__import__("asyncio"), k)

        @staticmethod
        def wait_for(viec, _):
            return cu(viec, 6)
    that, animal.asyncio = animal.asyncio, A()
    bat = time.monotonic()
    ma, ra = chay()
    animal.asyncio = that
    assert ma == 0 and GOI_THU_TU == [2, 1] and "TimeoutError" in ra and time.monotonic() - bat < 60, ra
    # Lượt đã kéo dài thì không bắt đầu giải phụ
    ANIMAL[:] = [cau(61, "binary", "DAIHAN khác", 10)]
    cu_bd, bot_dung.BAT_DAU = bot_dung.BAT_DAU, time.monotonic() - 17 * 60
    chay()
    assert GOI_THU_TU == [2, 1]
    bot_dung.BAT_DAU = cu_bd
    # Một giải sập không kéo giải kia. Thư viện thử lại lâu nên gọi thẳng, bỏ phần chờ
    goc = MetaculusClient.get_all_open_questions_from_tournament

    def sap(ma_giai):
        def ham(self, g, *a, **k):
            if g == ma_giai:
                raise RuntimeError("sập")
            return goc(self, g, *a, **k)
        MetaculusClient.get_all_open_questions_from_tournament = ham
    sap(animal.MA_GIAI)
    ma, ra = chay()
    assert ma == 0 and GOI_THU_TU == [2, 1] and "Animal Futures lỗi RuntimeError" in ra
    sap("minibench")
    ma, ra = chay()
    assert ma == 0 and GOI_THU_TU == [61], (GOI_THU_TU, ra)
    MetaculusClient.get_all_open_questions_from_tournament = goc
    # Không nộp thì không ghi sổ. Hết lượt gói thì không đụng giải phụ
    Path("so_tay.json").unlink()
    chay("--khong-nop")
    assert not NOP and not so()["animal"]["nop"]
    os.environ["CLAUDE_CODE_OAUTH_TOKEN"] = "het"
    ma, ra = chay()
    assert ma == 0 and not NOP and "Animal" not in ra
    assert logging.root.manager.disable == 0
    CAU[:], ANIMAL[:] = giu, []
    os.environ.pop("GITHUB_ACTIONS")
    Path("so_tay.json").unlink(missing_ok=True)


def main():
    s = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    g = f"http://127.0.0.1:{s.server_address[1]}"
    os.environ.update(METACULUS_API_BASE_URL=g + "/api", OPENROUTER_API_BASE=g + "/v1", METACULUS_TOKEN="gia",
                      OPENROUTER_API_KEY="gia", NO_PROXY="127.0.0.1", no_proxy="127.0.0.1")
    for k in ("ASKNEWS_API_KEY", "ASKNEWS_SECRET", "DOI_HINH", "CLAUDE_CODE_OAUTH_TOKEN", "NAO", "CLAUDE_MODEL"):
        os.environ.pop(k, None)
    import bot_dung, so_lieu
    from forecasting_tools import MetaculusClient
    MetaculusClient._sleep_between_requests = lambda self: None

    # 1. Phần tính số liệu: đường giá ngẫu nhiên có độ dao động biết trước, 80% số lần phải rơi trong P10-P90
    rng, trong = np.random.default_rng(0), 0
    # Lịch sử kết thúc vào thứ Sáu gần nhất
    cuoi = nay.date() - timedelta(days=(nay.weekday() - 4) % 7)
    ng = [d for d in (cuoi - timedelta(days=i) for i in range(1100, -1, -1)) if d.weekday() < 5]
    for _ in range(400):
        gia = 100 * np.exp(np.cumsum(rng.normal(0, .015, len(ng) + 10)))
        k = so_lieu.thong_ke(ng, gia[:len(ng)], ng[-1] + timedelta(days=14))
        assert k["buoc"] == 10
        trong += k["moc"][10] <= gia[len(ng) + 9] <= k["moc"][90]
    print("Tỉ lệ rơi trong khoảng 80%:", trong / 400)
    assert .72 < trong / 400 < .88
    assert so_lieu.thong_ke(ng, gia[:len(ng)], ng[-1]) is None

    so_lieu.lay_yahoo = lambda ma: (ng, gia[:len(ng)])
    so_lieu.cho_du_doan = lambda tu: "[Polymarket] ABC above 110 = 40%"
    Path("so_tay.json").unlink(missing_ok=True)

    # 2. Chạy trọn vòng
    assert bot_dung.main(["--giai", "minibench", "--tien", "9"]) == 0
    assert set(NOP) == {1, 2, 3, 4}, set(NOP)              # bỏ câu đã làm và câu hỏng
    assert set(CMT) == {1001, 1002, 1003, 1004} and all(c["is_private"] for c in CMT.values())
    assert abs(NOP[1]["probability_yes"] - .70) < 1e-6      # trung bình của 0.6, 0.7, 0.8
    mc = NOP[2]["probability_yes_per_category"]
    assert abs(sum(mc.values()) - 1) < 1e-6 and abs(mc["Đỏ"] - .7) < .01
    soat_cdf(NOP[3]["continuous_cdf"], 200, False, True)
    soat_cdf(NOP[4]["continuous_cdf"], 10, False, False)
    chinh = [(m, l) for m, l in GOI if "Will ABC close" in l and "Rules for this forecast" in l and "haiku" not in m]
    assert len({m for m, _ in chinh}) == 3 and len({re.search("- Work.*", l).group() for _, l in chinh}) == 3
    assert all("Mechanical baseline" in l and "Polymarket" in l and "105 USD" in l for _, l in chinh)
    assert json.loads(Path("so_tay.json").read_text()) == {"6": 1}

    # 3. Câu hỏng chỉ thử 3 lần
    for _ in range(4):
        bot_dung.main(["--giai", "minibench", "--so-cau", "1", "--tien", "9"])
    assert json.loads(Path("so_tay.json").read_text())["6"] == 3

    # 4. Trần tiền, chế độ không nộp, và hết tiền
    NOP.clear()
    bot_dung.main(["--giai", "minibench", "--tien", "0.4"])
    assert 1 <= len(NOP) <= 2, len(NOP)
    NOP.clear()
    bot_dung.main(["--giai", "minibench", "--khong-nop", "--tien", "9"])
    assert not NOP
    CHE_DO["het_tien"], truoc = True, Path("so_tay.json").read_text()
    bot_dung.main(["--giai", "minibench", "--tien", "9"])
    assert not NOP and Path("so_tay.json").read_text() == truoc
    # 5. Chạy bằng gói Claude, không có key OpenRouter
    import tempfile
    import nao_claude
    CHE_DO["het_tien"] = False
    gia_lap = Path(tempfile.mkdtemp()) / "claude_gia.py"
    gia_lap.write_text(CLAUDE_GIA.format(thu_muc=str(Path(__file__).parent)), encoding="utf-8")
    nao_claude.LENH[:] = [sys.executable, str(gia_lap)]
    del os.environ["OPENROUTER_API_KEY"]
    assert bot_dung.main(["--giai", "minibench"]) == 1       # không có não nào thì báo, không chạy
    os.environ.update(CLAUDE_CODE_OAUTH_TOKEN="gia")
    NOP.clear(), GOI.clear(), Path("so_tay.json").unlink()
    assert bot_dung.main(["--giai", "minibench"]) == 0
    assert set(NOP) == {1, 2, 3, 4} and not GOI              # không gọi OpenRouter lần nào
    assert abs(NOP[1]["probability_yes"] - .65) < 1e-6      # cùng bot với bản treo
    soat_cdf(NOP[3]["continuous_cdf"], 200, False, True)
    assert json.loads(Path("so_tay.json").read_text()) == {"6": 1}
    # Chế độ treo trên máy
    import treo
    treo.THU_MUC = Path(tempfile.mkdtemp())
    goc_cham, treo.cham_diem = treo.cham_diem, lambda: goc_cham(0)
    assert treo.gian([0, 0, 0, 0, 1, 2], .9) == sorted(set(treo.gian([0, 0, 0, 0, 1, 2], .9)))
    os.environ["CLAUDE_CODE_OAUTH_TOKEN"], truoc = "gia", nao_claude.NaoClaude.thanh_cong
    NOP.clear(), Path("so_tay.json").unlink()
    assert treo.main([], nghi=0.05, so_vong=1) == 0
    assert set(NOP) == {1, 2, 3, 4} and abs(NOP[1]["probability_yes"] - .65) < 1e-6
    assert abs(NOP[2]["probability_yes_per_category"]["Đỏ"] - .6) < 1e-6
    soat_cdf(NOP[3]["continuous_cdf"], 200, False, True)
    soat_cdf(NOP[4]["continuous_cdf"], 10, False, False)
    c4 = np.array(NOP[4]["continuous_cdf"])
    assert c4[1] > .5, c4                                    # phần lớn khả năng nằm ở số 0
    assert len((treo.THU_MUC / "du_doan.jsonl").read_text(encoding="utf-8").splitlines()) == 4
    bang = next((treo.THU_MUC / "bang_diem").iterdir()).read_text(encoding="utf-8-sig")
    assert "4 câu đã đoán, 1 câu có điểm" in bang and "12.5" in bang
    print("\nSố lần gọi Claude cho 5 câu:", nao_claude.NaoClaude.thanh_cong - truoc)
    assert nao_claude.NaoClaude.thanh_cong - truoc <= 11
    # Không có câu mới thì không được gọi Claude lần nào
    truoc, giu, CAU[:] = nao_claude.NaoClaude.thanh_cong, list(CAU), [c for c in CAU if c["id"] == 1005]
    treo.main([], nghi=0.05, so_vong=5)
    assert nao_claude.NaoClaude.thanh_cong == truoc
    CAU[:] = giu
    Path("so_tay.json").write_text('{"6": 1}')
    # Hết lượt: dừng ngay, không ghi oan cho câu hỏi, không nộp
    NOP.clear()
    os.environ["CLAUDE_CODE_OAUTH_TOKEN"] = "het"
    assert bot_dung.main(["--giai", "minibench"]) == 0
    assert not NOP and json.loads(Path("so_tay.json").read_text()) == {"6": 1}
    Path("so_tay.json").unlink()
    thu_animal(bot_dung)
    print("\nTẤT CẢ ĐỀU ĐẠT")


if __name__ == "__main__":
    main()
