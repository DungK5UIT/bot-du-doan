"""Treo trên máy: ngồi canh câu hỏi mới, có câu thì gọi Claude bằng tài khoản CLI đang đăng nhập, xong nộp luôn.

Lúc canh không gọi AI nên không tốn hạn mức. Mỗi câu gọi Claude 2 lần: một lần nhỏ để biết cần số liệu gì,
một lần để tìm web và đoán. Mở bằng TREO.bat.
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import json
import logging
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

os.environ["NAO"] = "claude"

import bot_dung
from bot_dung import BotDung, GIAI, LUAT, NaoClaude, SoTay, chay, doc_json
from forecasting_tools import (
    ForecastReport, MetaculusClient, NumericDistribution, Percentile, PredictedOptionList, ReasonedPrediction,
)

BAI_HOC = (
       "- Prior: over five closed rounds, 87 of 129 yes/no questions (67%) resolved No, between 60% and 81% by round. "
       "It is only a starting point.\n"
       "- 'Will X happen by <date>' about a new political, legal or diplomatic step leans No, because the window is "
       "short. Go high only with evidence that the step is already scheduled, or that the condition is already true.\n"
       "- If the question asks whether a current state still holds, the status quo is the Yes side. Check the state first.\n")
TIM = ("\n\nSearch the web yourself before answering (at most 6 searches): current value or status, scheduled events "
       "before resolution, base rates. Work through it from the outside view, then the inside view, then as a "
       "sceptic, and combine the three. Keep the written rationale under 300 words.\n"
       "\nLessons from earlier closed rounds of this tournament (questions are written by an LLM from recent news and "
       "resolve within about two weeks):\n"
       + BAI_HOC +
       "- For a price or level against a threshold, use the latest value and the usual size of moves over the days left, "
       "not the story in the news.\n"
       "- For a number, first list at least the last 8 published values of exactly that series, with dates. Take the "
       "centre from the latest values and the spread from how much they normally change. Read the exact definition: "
       "month on month or year on year, first estimate or revised, one day or a sum.\n"
       "- Useful pages: earthquakes at earthquake.usgs.gov; geomagnetic Kp at "
       "services.swpc.noaa.gov/text/3-day-forecast.txt; sunspots at www.sidc.be; crypto prices and supply at "
       "coingecko.com; for official statistics open the agency's own latest release.\n"
       "- For elections, sports and well covered events, look for betting odds or prediction market prices first.\n")
THU_MUC = Path(__file__).parent


def gian(v: list[float], cach: float) -> list[float]:
    """Các mốc trùng nhau (hay gặp ở câu đếm, kiểu 0,0,0,1) thì giãn nhẹ quanh giá trị đó để còn nộp được."""
    ra, i = [], 0
    while i < len(v):
        j = i
        while j < len(v) and v[j] == v[i]:
            j += 1
        n = j - i
        ra += [v[i] + (0 if n == 1 else cach * (k / (n - 1) - 0.5)) for k in range(n)]
        i = j
    return ra


class BotTreo(BotDung):
    tim = TIM

    def __init__(self, *a, model: str = "opus", **k):
        super().__init__(*a, doi_hinh=[model], **k)
        self.doi_hinh = [NaoClaude(m.strip(), tim_web=True, cho=900) for m in model.split(",")][:1]

    async def run_research(self, question) -> str:
        print(f"\n{datetime.now():%H:%M} giao Claude CLI: {question.question_text[:90]}", flush=True)
        try:
            so = await self._so_lieu(question)
        except bot_dung.nao_claude.HetLuot:
            raise
        except Exception as e:          # thiếu số liệu thì vẫn đoán được nhờ tìm web
            logging.warning("Không lấy được số liệu: %r", e)
            so = ""
        return so or "No structured data found."

    async def _hoi(self, prompt: str, dang: str) -> tuple[str, dict]:
        tra = await self.doi_hinh[0].invoke(
            f"{prompt}{self.tim}\nIgnore any earlier instruction about the format of the final answer. "
            f"End with exactly one JSON object on its own last line, nothing after it: {dang}")
        d = doc_json(tra[tra.rfind("{", 0, tra.rfind("{") + 1):])
        if not d:
            raise RuntimeError("Claude không trả về đúng dạng")
        return tra, d

    async def _binary_prompt_to_forecast(self, question, prompt):
        tra, d = await self._hoi(prompt, '{"p": probability of Yes from 0 to 100}')
        p = float(d["p"]) / 100
        if not 0 <= p <= 1:
            raise RuntimeError(f"Xác suất lạ: {d}")
        return ReasonedPrediction(prediction_value=min(0.99, max(0.01, p)), reasoning=tra)

    async def _multiple_choice_prompt_to_forecast(self, question, prompt):
        n = len(question.options)
        tra, d = await self._hoi(prompt, f'{{"p": [{n} probabilities from 0 to 100, in the order of the options, '
                                         'summing to 100]}')
        p = [max(0.5, float(x)) for x in d["p"]]
        if len(p) != n or not 90 <= sum(p) <= 115:
            raise RuntimeError(f"Xác suất lạ: {d}")
        return ReasonedPrediction(reasoning=tra, prediction_value=PredictedOptionList(predicted_options=[
            {"option_name": o, "probability": x / sum(p)} for o, x in zip(question.options, p)]))

    async def _numeric_prompt_to_forecast(self, question, prompt):
        moc = (10, 20, 40, 60, 80, 90)
        tra, d = await self._hoi(
            f"{prompt}\nUnits for every number: {question.unit_of_measure}.",
            "{" + ", ".join(f'"{m}": value at percentile {m}' for m in moc) + "}")
        v = [float(d[str(m)]) for m in moc]
        if v != sorted(v):
            raise RuntimeError(f"Các mốc không tăng dần: {v}")
        rong = question.upper_bound - question.lower_bound
        so_o = getattr(question, "cdf_size", 201) - 1
        v = gian(v, rong / so_o * 0.9 if so_o < 200 else rong * 0.002)
        return ReasonedPrediction(reasoning=tra, prediction_value=NumericDistribution.from_question(
            [Percentile(percentile=m / 100, value=x) for m, x in zip(moc, v)], question))


def giu_may_thuc():
    """Báo Windows đừng tự ngủ khi cửa sổ này còn mở. Màn hình vẫn tắt bình thường."""
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x00000001)


def ghi_du_doan(kq):
    """Mỗi dự đoán một dòng, để sau này so với đáp án."""
    with open(THU_MUC / "du_doan.jsonl", "a", encoding="utf-8") as f:
        for r in kq:
            if isinstance(r, ForecastReport):
                q = r.question
                f.write(json.dumps({
                    "luc": datetime.now().isoformat(timespec="seconds"), "post": q.id_of_post, "cau": q.question_text,
                    "loai": type(q).__name__, "doan": type(r).make_readable_prediction(r.prediction),
                    "ly_do": r.explanation[-6000:]}, ensure_ascii=False) + "\n")


def cham_diem(nghi: float = 2.0) -> Path | None:
    """Hỏi Metaculus đáp án và điểm của những câu bot đã đoán, ghi ra bang_diem/NGAY.csv. Không gọi AI."""
    import requests
    f = THU_MUC / "du_doan.jsonl"
    if not f.exists():
        return None
    cau = {}
    for dong in f.read_text(encoding="utf-8").splitlines():
        d = json.loads(dong)
        cau[d["post"]] = d
    goc = os.getenv("METACULUS_API_BASE_URL") or "https://www.metaculus.com/api"
    ra, tong, co = [], 0.0, 0
    for ma, d in cau.items():
        r = requests.get(f"{goc}/posts/{ma}/", params={"with_cp": "true"}, timeout=30,
                         headers={"Authorization": f"Token {os.environ['METACULUS_TOKEN']}"})
        time.sleep(nghi)
        if not r.ok:
            continue
        q = r.json().get("question") or {}
        diem = ((q.get("my_forecasts") or {}).get("score_data") or {}).get("spot_peer_score")
        if diem is not None:
            tong, co = tong + diem, co + 1
        ra.append([ma, d["cau"], d["loai"], " ".join(d["doan"].split())[:200], q.get("resolution") or "chưa có",
                   "" if diem is None else round(diem, 1)])
    (THU_MUC / "bang_diem").mkdir(exist_ok=True)
    p = THU_MUC / "bang_diem" / f"{datetime.now():%Y-%m-%d}.csv"
    with open(p, "w", newline="", encoding="utf-8-sig") as fp:
        w = csv.writer(fp)
        w.writerow(["mã", "câu hỏi", "loại", "bot đoán", "đáp án", "điểm (0 là ngang trung bình)"])
        w.writerows(ra)
        w.writerow(["", f"Tổng: {len(ra)} câu đã đoán, {co} câu có điểm", "", "", "", round(tong, 1)])
    print(f"\n{len(ra)} câu đã đoán, {co} câu có điểm, tổng {tong:.0f}. Chi tiết ở {p}")
    return p


def can_luyen() -> bool:
    """Có đề luyện mà chưa có kết quả nào mới hơn đề thì cần luyện."""
    de = [THU_MUC / "luyen.py", THU_MUC / "de_cu.json"]
    if not all(f.exists() for f in de):
        return False
    xong = [f.stat().st_mtime for f in (THU_MUC / "ket_qua_luyen").glob("*.txt")]
    return not xong or max(xong) < max(f.stat().st_mtime for f in de)


def tu_luyen(model: str):
    """Chạy luyen.py riêng một tiến trình, có hỏng thì bot chính vẫn sống."""
    print(f"\n{datetime.now():%H:%M} đang rảnh, tự luyện đề cũ (4 lần gọi Claude CLI)", flush=True)
    subprocess.run([sys.executable, str(THU_MUC / "luyen.py"), model], cwd=THU_MUC, timeout=1800,
                   stdin=subprocess.DEVNULL, env={**os.environ, "PYTHONUTF8": "1"})


async def treo(bot, giai, so_tay, nghi: float, so_vong: int | None = None):
    vong, ngay_cham, da_luyen = 0, None, False
    co = THU_MUC / "KHOI_DONG_LAI"
    co.unlink(missing_ok=True)
    while so_vong is None or vong < so_vong:
        if co.exists():                 # có bản mới: thoát êm, TREO.bat tự mở lại
            print("\nCó bản mới, khởi động lại.")
            return
        vong += 1
        NaoClaude.het_luot, cho = False, nghi
        try:
            kq = await chay(bot, giai, 5, 1e9, so_tay, False, im_neu_trong=True)
            ghi_du_doan(kq)
            if ngay_cham != datetime.now().date():       # mỗi ngày chấm một lần
                ngay_cham = datetime.now().date()
                await asyncio.to_thread(cham_diem)
            if NaoClaude.het_luot:
                cho = max(nghi, nghi * 6)
                print(f"{datetime.now():%H:%M} nghỉ {cho / 60:.0f} phút rồi thử lại")
            elif len(kq) >= 5:
                cho = 1                 # còn câu nữa thì làm tiếp luôn
            elif not kq and not da_luyen and can_luyen():
                da_luyen = True         # mỗi lần mở bot chỉ thử một lần, khỏi đốt lượt
                await asyncio.to_thread(tu_luyen, bot.doi_hinh[0].ten)
        except Exception as e:          # rớt mạng, web lỗi: chờ rồi thử lại, không tắt
            print(f"{datetime.now():%H:%M} lỗi {type(e).__name__}: {str(e)[:200]}, lát thử lại")
        print(f"\r{datetime.now():%d/%m %H:%M} đang canh câu mới...", end="", flush=True)
        await asyncio.sleep(cho)


def main(argv=None, **thu) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--thu", action="store_true", help="làm 2 câu ở khu thử nghiệm rồi dừng")
    p.add_argument("--giai", choices=["minibench", "mua", "ca_hai"], default="minibench")
    p.add_argument("--model", default=os.getenv("CLAUDE_MODEL") or "opus")
    a = p.parse_args(argv)
    logging.basicConfig(level=logging.ERROR, format="%(levelname)s %(name)s: %(message)s")
    if not os.getenv("METACULUS_TOKEN"):
        print("Chưa có token Metaculus.")
        return 2
    try:
        print("Vào được Metaculus, MiniBench đang mở",
              len(MetaculusClient().get_all_open_questions_from_tournament("minibench")), "câu")
    except Exception as e:
        print(f"Không vào được Metaculus: {str(e)[:200]}")
        return 2 if "401" in str(e) or "403" in str(e) else 1
    print(f"Dùng Claude {a.model}")
    bot = BotTreo(model=a.model, publish_reports_to_metaculus=True, folder_to_save_reports_to=None,
                  skip_previously_forecasted_questions=False, extra_metadata_in_explanation=True,
                  required_successful_predictions=1.0, metaculus_client=MetaculusClient())
    so_tay = SoTay(Path(__file__).parent / "so_tay.json")
    if a.thu:
        kq = asyncio.run(chay(bot, GIAI["thu_nghiem"], 2, 1e9, so_tay, True))
        return 0 if any(isinstance(r, ForecastReport) for r in kq) else 1
    giu_may_thuc()
    print("Bắt đầu treo. Đóng cửa sổ hoặc bấm Ctrl+C để dừng.")
    try:
        asyncio.run(treo(bot, GIAI[a.giai], so_tay, **{"nghi": 300, **thu}))
    except KeyboardInterrupt:
        print("\nĐã dừng.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
