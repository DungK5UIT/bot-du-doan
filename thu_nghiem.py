"""Chạy bot với Metaculus giả và AI giả, không tốn tiền, không cần mạng.  uv run python thu_nghiem.py"""
import json, os, re, sys, threading
from datetime import date, datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import numpy as np

nay = datetime.now(timezone.utc)
iso = lambda n: (nay + timedelta(days=n)).isoformat().replace("+00:00", "Z")
NOP, CMT, GOI, CHE_DO = {}, {}, [], {"het_tien": False}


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
        assert ":online" in model and "Mechanical baseline" in loi
        if "CAUHONG" in loi:
            return "chịu"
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
        self.tra({"results": CAU if off == 0 else []})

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
    print("\nTẤT CẢ ĐỀU ĐẠT")


if __name__ == "__main__":
    main()
