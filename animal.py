"""Giải phụ: Animal Futures (https://www.metaculus.com/tournament/33016/), câu hỏi kéo dài nhiều tháng.

Chỉ chạy sau khi MiniBench xong. Mỗi câu đoán ngay lần đầu thấy, sau đó làm lại theo lịch cố định, không xét
con số cũ là bao nhiêu. Tắt: thêm Variable GIAI = chi_minibench trên GitHub.
"""
from __future__ import annotations

import asyncio
import logging
import os
import time
from datetime import datetime, timedelta, timezone

from forecasting_tools import BinaryQuestion, ForecastReport, MultipleChoiceQuestion, NumericQuestion

from bot_dung import NaoClaude, SoTay
from treo import BotTreo

MA_GIAI = 33016
MOI_LUOT = 3                    # số câu tối đa mỗi lượt chạy
MOI_NGAY = 9                    # số câu tối đa trong 24 giờ, để dành hạn mức gói Claude
PHUT_TOI_DA = 15                # giải phụ được chạy tối đa bấy nhiêu phút mỗi lượt
CA_LUOT_TOI_DA = 20             # quá số phút này kể từ lúc mở bot thì nhường, để lượt MiniBench sau không trễ
LAM_LAI = timedelta(days=14)    # làm lại định kỳ
LAM_LAI_XA = timedelta(days=30)     # câu còn hơn 1 năm mới đóng
NGHI_KHI_HONG = timedelta(days=7)   # hỏng 3 lần thì nghỉ bấy nhiêu rồi mới thử lại
BIET_LAM = (BinaryQuestion, MultipleChoiceQuestion, NumericQuestion)    # câu đếm là một loại NumericQuestion

LUAT_DAI = """
Rules for this forecast:
- This is a long-dated question: the outcome is usually months or years away. {goc}
- Read the resolution criteria literally. The exact source, definition, threshold and deadline decide the outcome, not the headline.
- Say how much time is left, then turn the base rate into a rate per year and scale it to that time. For "will X happen by <date>", chance = 1 - (1 - yearly rate) ^ years left, adjusted for concrete steps already taken.
- Laws, permits, company pledges and new facilities usually slip. Count a step only when an official source confirms it.
- For a yearly statistic, use the published series: last values, usual yearly change, the size of past revisions and of past forecast errors. The spread must cover the whole time left, not one ordinary month.
- Check whether the resolving source publishes at all before the deadline, and what the question says happens if it does not.
- If part of the period has already passed, separate what is already known from what is still open.
- Scoring compares you with other forecasters on every day the forecast stands, and this one may stand for weeks. Avoid extreme numbers unless the outcome is nearly settled, but do not hedge what is already settled.
"""
TIM_DAI = ("\n\nSearch the web yourself before answering (at most 8 searches). Look for: the latest value or status from "
           "the source named in the resolution criteria; the history of the same series or of comparable cases, for a "
           "base rate; the calendar of official steps before the deadline; statements by the people or agencies who "
           "decide. Prefer primary sources over advocacy or press summaries, note the date of every fact, and remember "
           "that campaign groups tend to be optimistic about their own goals.\n"
           "Work through it from the outside view, then the inside view, then as a sceptic, and combine the three. "
           "Keep the written rationale under 350 words.\n")


class BotDai(BotTreo):
    luat, tim = LUAT_DAI, TIM_DAI


def _gio(x) -> datetime | None:
    try:
        return datetime.fromtimestamp(float(x), timezone.utc)
    except (TypeError, ValueError, OSError, OverflowError):
        return None


def lan_cuoi(q) -> tuple[datetime | None, datetime | None]:
    """(lúc nộp gần nhất, lúc dự đoán đó hết hiệu lực) theo Metaculus."""
    try:
        cu = q.api_json["question"]["my_forecasts"]
        moi = cu.get("latest") or max(cu["history"], key=lambda x: x["start_time"])
        return _gio(moi["start_time"]), _gio(moi.get("end_time"))
    except (KeyError, TypeError, ValueError, AttributeError):
        return None, None


def den_luot(q, so: dict, nay: datetime) -> bool:
    """Luật cố định: chưa đoán thì đoán, đoán rồi thì đủ ngày mới làm lại. Không nhìn tới con số đã đoán."""
    if not isinstance(q, BIET_LAM) or (q.close_time and q.close_time <= nay):
        return False
    so_hong, luc_hong = so["hong"].get(str(q.id_of_question), (0, 0))
    if so_hong and so_hong % 3 == 0 and nay - _gio(luc_hong) < NGHI_KHI_HONG:
        return False
    luc, het = lan_cuoi(q)
    trong_so = _gio(so["nop"].get(str(q.id_of_question)))
    if trong_so and (luc is None or trong_so > luc):
        luc, het = trong_so, None
    if luc is None:
        return not q.already_forecasted     # đã đoán mà không rõ lúc nào thì để yên
    if het and het <= nay:
        return True                         # Metaculus đã gỡ vì quá hạn
    xa = q.close_time and q.close_time - nay > timedelta(days=365)
    return nay - luc >= (LAM_LAI_XA if xa else LAM_LAI)


async def chay_animal(bot, so_tay: SoTay, bat_dau: float, nop: bool) -> int:
    nay = datetime.now(timezone.utc)
    so = so_tay.d.setdefault("animal", {})
    for k in ("nop", "hong"):
        so.setdefault(k, {})
    so["goi"] = [t for t in so.get("goi", []) if nay - _gio(t) < timedelta(days=1)]
    tat_ca, thay, cau = bot.metaculus_client.get_all_open_questions_from_tournament(MA_GIAI), set(), []
    for q in tat_ca:
        if q.id_of_question not in thay and den_luot(q, so, nay):
            thay.add(q.id_of_question)
            cau.append(q)
    xa = datetime.max.replace(tzinfo=timezone.utc)
    cau.sort(key=lambda q: (bool(q.already_forecasted), q.close_time or xa))    # câu mới trước, sắp đóng trước
    la = sum(not isinstance(q, BIET_LAM) for q in tat_ca)
    lam = cau[:max(0, min(MOI_LUOT, MOI_NGAY - len(so["goi"])))]
    print(f"\nAnimal Futures: {len(tat_ca)} câu đang mở, {len(cau)} câu tới lượt, lượt này làm tối đa {len(lam)}"
          + (f", bỏ {la} câu dạng lạ" if la else ""))
    het_gio, ok = min(time.monotonic() + PHUT_TOI_DA * 60, bat_dau + CA_LUOT_TOI_DA * 60), 0
    for q in lam:
        con = het_gio - time.monotonic()
        if con < 240:
            print("Hết giờ dành cho giải phụ, lượt sau làm tiếp.")
            break
        truoc, ma = NaoClaude.thanh_cong, str(q.id_of_question)
        try:
            r = (await asyncio.wait_for(bot.forecast_questions([q], return_exceptions=True), con))[0]
        except Exception as e:
            r = e
        luc = datetime.now(timezone.utc).timestamp()
        if isinstance(r, ForecastReport):
            ok += 1
            so["goi"].append(luc)
            so["hong"].pop(ma, None)
            if nop:
                so["nop"][ma] = luc
            print(f"OK    {q.page_url}")
        elif NaoClaude.het_luot:
            print("Gói Claude hết lượt hoặc token sai, dừng, lượt sau làm tiếp.")
            break
        elif NaoClaude.thanh_cong == truoc and not isinstance(r, asyncio.TimeoutError):
            print("Không gọi được Claude, dừng, lượt sau làm tiếp.")
            break
        else:       # chỉ in loại lỗi, vì nội dung lỗi có thể chứa con số dự đoán
            so["goi"].append(luc)
            so["hong"][ma] = (so["hong"].get(ma, (0, 0))[0] + 1, luc)
            print(f"HỎNG  {q.page_url}  {type(r).__name__}")
        so_tay.ghi()
    print(f"Animal Futures: xong {ok} câu")
    return ok


def chay_them(bot, so_tay: SoTay, bat_dau: float, nop: bool):
    """Hỏng kiểu gì cũng chỉ báo một dòng, không làm hỏng lượt MiniBench."""
    if os.getenv("GITHUB_ACTIONS"):
        logging.disable(logging.CRITICAL)       # nhật ký của thư viện có thể in dự đoán, mà ai cũng xem được
    NaoClaude._cung_luc = None
    try:
        asyncio.run(chay_animal(bot, so_tay, bat_dau, nop))
    except Exception as e:
        print(f"Animal Futures lỗi {type(e).__name__}, bỏ qua, lượt sau thử lại.")
    finally:
        logging.disable(logging.NOTSET)
