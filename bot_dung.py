"""Bot dự đoán cho giải FutureEval / MiniBench của Metaculus.

Dựa trên metac-bot-template (MIT). Khác bản mẫu:
  1. Hỏi nhiều model khác hãng, mỗi model một góc nhìn, rồi lấy trung bình.
  2. Có số liệu thật (yfinance, FRED) kèm phân bố tính bằng máy, và giá ở Polymarket, Manifold.
  3. Chặn tiền mỗi lượt chạy, và không thử mãi một câu bị lỗi.
"""
from __future__ import annotations

import argparse
import asyncio
import contextvars
import json
import logging
import os
import re
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from main import SpringTemplateBot2027
from forecasting_tools import (
    AskNewsSearcher, BinaryQuestion, ForecastReport, GeneralLlm, MetaculusClient, MetaculusQuestion,
    NumericDistribution, Percentile,
)
from forecasting_tools.ai_models.resource_managers.monetary_cost_manager import MonetaryCostManager

import litellm
import nao_claude
import so_lieu
from nao_claude import NaoClaude

log = logging.getLogger("bot_dung")
BAT_DAU = time.monotonic()

MUA_GIAI = 33232          # Spring 2027, https://www.metaculus.com/tournament/spring-futureeval-2027/
GIAI = {"minibench": ["minibench"], "mua": [MUA_GIAI], "ca_hai": ["minibench", MUA_GIAI],
        "thu_nghiem": ["bot-testing-area"],
        "chi_minibench": ["minibench"]}      # tắt giải phụ Animal Futures

# Đô la cho một triệu token (vào, ra). Dùng để tự tính tiền. Giá xem ngày 26/12/2026.
# Haiku chưa xem được giá nên đặt cao cho chắc.
GIA = {"openrouter/anthropic/claude-sonnet-5.6": (2, 10), "openrouter/openai/gpt-6.1-sol": (2, 10),
       "openrouter/google/gemini-helium": (1.5, 7.5), "openrouter/google/gemini-helium:online": (1.5, 7.5),
       "openrouter/anthropic/claude-haiku-5.5": (2, 10)}
TIEN_TIM_WEB = 0.03       # phí tìm web cộng thêm cho mỗi câu, ước tính dư
DOI_HINH = ["openrouter/anthropic/claude-sonnet-5.6", "openrouter/openai/gpt-6.1-sol",
            "openrouter/google/gemini-helium"]
TRO_LY = "openrouter/anthropic/claude-haiku-5.5"
TIM_WEB = "openrouter/google/gemini-helium:online"

def dung_goi_claude() -> bool:
    """Có token của gói Claude thì dùng gói, không thì trả tiền qua OpenRouter."""
    return bool(os.getenv("CLAUDE_CODE_OAUTH_TOKEN")) or os.getenv("NAO", "").lower() == "claude"


GOC_NHIN = [
    "Work from the outside view first: name the reference class, state its base rate, then adjust for this case.",
    "Work from the inside view first: trace the concrete steps and dates that must happen before resolution, "
    "then check the result against how often such things happen on time.",
    "Work as a sceptic: list what the research may have missed, misdated or misread, and what would make the "
    "obvious answer wrong, then decide how much weight that deserves.",
]
LUAT = """
Rules for this forecast:
- {goc}
- Read the resolution criteria literally. The exact source, threshold, time zone and deadline decide the outcome, not the headline.
- An announced plan is not a completed event. Deadlines slip more often than they are beaten.
- Where a liquid prediction market asks the same thing with the same deadline, start from its price and move only for a stated reason. Ignore markets that ask something different.
- Where a mechanical baseline from historical data is given, start from it. Shift or widen it only for a specific known event.
- Scoring is a log score against other forecasters: confident and wrong costs far more than confident and right earns, but needless hedging on near-certain outcomes also loses points.
"""

_nguoi_choi: contextvars.ContextVar[int | None] = contextvars.ContextVar("nguoi_choi", default=None)


class BotDung(SpringTemplateBot2027):
    _max_concurrent_questions = 1
    luat = LUAT

    def __init__(self, *a, doi_hinh: list[str], **k):
        if dung_goi_claude():
            self.doi_hinh = [NaoClaude(m) for m in doi_hinh]
            self.tim_web, self.tro_ly = NaoClaude(doi_hinh[0], tim_web=True), NaoClaude("haiku", cho=120)
            self._structure_output_validation_samples = 1      # đỡ tốn hạn mức của gói
        else:
            self.doi_hinh = [GeneralLlm(model=m, timeout=300, allowed_tries=2) for m in doi_hinh]
            self.tim_web = GeneralLlm(model=TIM_WEB, timeout=180, allowed_tries=2)
            self.tro_ly = GeneralLlm(model=TRO_LY, timeout=90, allowed_tries=2)
        self._dem: Counter = Counter()
        super().__init__(*a, predictions_per_research_report=len(doi_hinh), research_reports_per_question=1,
                         use_research_summary_to_forecast=False, enable_summarize_research=False,
                         llms={"default": self.doi_hinh[0], "summarizer": self.tro_ly,
                               "researcher": self.tim_web, "parser": self.tro_ly}, **k)

    # ---- mỗi lần dự đoán dùng một model và một góc nhìn ----
    def get_llm(self, purpose="default", guarantee_type=None):
        i = _nguoi_choi.get()
        if purpose == "default" and i is not None and guarantee_type == "llm":
            return self.doi_hinh[i]
        return super().get_llm(purpose, guarantee_type)

    async def _make_prediction(self, question, research):
        khoa = question.id_of_question or question.page_url
        i = self._dem[khoa] % len(self.doi_hinh)
        self._dem[khoa] += 1
        _nguoi_choi.set(i)        # mỗi lần chạy là một task riêng nên không lẫn nhau
        kq = await super()._make_prediction(question, research + "\n" + self.luat.format(goc=GOC_NHIN[i % 3]))
        kq.reasoning = f"[{self.doi_hinh[i].model.split('/')[-1]}]\n{kq.reasoning}"
        return kq

    # ---- tìm hiểu ----
    async def run_research(self, question: MetaculusQuestion) -> str:
        viec = {"Web research": self._tim_web(question), "Hard data and markets": self._so_lieu(question)}
        if os.getenv("ASKNEWS_API_KEY") or os.getenv("ASKNEWS_SECRET"):
            viec["News"] = AskNewsSearcher().call_preconfigured_version(
                "asknews/news-summaries", question.question_text)
        kq = await asyncio.gather(*(asyncio.wait_for(v, 900 if dung_goi_claude() else 240) for v in viec.values()), return_exceptions=True)
        phan = []
        for ten, r in zip(viec, kq):
            if isinstance(r, BaseException):
                log.warning("%s hỏng: %r", ten, r)
            elif r:
                phan.append(f"## {ten}\n{r}")
        if NaoClaude.het_luot:
            raise nao_claude.HetLuot("Hết hạn mức gói Claude hoặc token sai")
        if not phan:
            raise RuntimeError("Không tìm được thông tin gì, bỏ câu này để lần sau thử lại")
        return "\n\n".join(phan)

    async def _tim_web(self, q: MetaculusQuestion) -> str:
        return await self.tim_web.invoke(
            f"""Today is {datetime.now(timezone.utc):%Y-%m-%d}. Search the web and brief a forecaster. Do not give a probability yourself.
Report: (1) the current value or status, with its date and source; (2) scheduled events before the resolution date;
(3) base rates or comparable past cases; (4) expert, market or official expectations; (5) what you could not find.
Give a date for every fact and say when sources disagree. At most 600 words.

Question: {q.question_text}
Resolves around: {q.scheduled_resolution_time}
Resolution criteria: {q.resolution_criteria}
Fine print: {q.fine_print}""")

    async def _so_lieu(self, q: MetaculusQuestion) -> str:
        tra = await self.tro_ly.invoke(
            f"""Reply with one JSON object only.
{{"markets": [one or two short search phrases of 2-4 words to find the same event on Polymarket],
 "source": "yahoo" | "fred" | null, "id": "exact Yahoo Finance ticker or FRED series id" | null,
 "threshold": number | null}}
Use a source only if the question resolves on that exact published series (stock, index, currency, commodity, crypto, rate, US statistic) and you are sure of the id. The threshold must be in the units of the series. Otherwise use null.

Question: {q.question_text}
Criteria: {(q.resolution_criteria or '')[:2000]}""")
        d = doc_json(tra)
        phan = []
        if d.get("source") in ("yahoo", "fred") and d.get("id"):
            han = (q.scheduled_resolution_time or q.close_time or datetime.now(timezone.utc)).date()
            ng = d.get("threshold")
            try:
                phan.append(await asyncio.to_thread(so_lieu.lay_so_lieu, d["source"], str(d["id"]), han,
                                                    float(ng) if isinstance(ng, (int, float)) else None))
            except Exception as e:
                log.warning("Không lấy được số liệu %s: %s", d["id"], e)
        phan.append(await asyncio.to_thread(so_lieu.cho_du_doan, [str(x) for x in d.get("markets") or []]))
        return "\n\n".join(p for p in phan if p)

    # ---- gộp kết quả: lấy trung bình thay vì trung vị ----
    async def _aggregate_predictions(self, predictions, question):
        if isinstance(question, BinaryQuestion):
            return float(np.clip(np.mean(predictions), 0.01, 0.99))
        if isinstance(predictions[0], NumericDistribution) and len(predictions) > 1:
            cdf = [p.get_cdf() for p in predictions]
            tb = np.mean([[x.percentile for x in c] for c in cdf], axis=0)
            return NumericDistribution.from_question(
                [Percentile(value=x.value, percentile=float(p)) for x, p in zip(cdf[0], tb)], question)
        return await super()._aggregate_predictions(predictions, question)


def doc_json(s: str) -> dict:
    m = re.search(r"\{.*\}", s or "", re.S)
    try:
        d = json.loads(m.group(0)) if m else {}
        return d if isinstance(d, dict) else {}
    except json.JSONDecodeError:
        return {}


class SoTay:
    """Nhớ câu nào hỏng mấy lần để khỏi đốt tiền thử mãi (GitHub Actions giữ file này giữa các lượt)."""

    def __init__(self, f: Path):
        self.f = f
        try:
            self.d = json.loads(f.read_text())
        except (OSError, json.JSONDecodeError):
            self.d = {}

    def duoc_thu(self, ma) -> bool:
        return self.d.get(str(ma), 0) < 3

    def hong(self, ma):
        self.d[str(ma)] = self.d.get(str(ma), 0) + 1
        self.ghi()

    def ghi(self):
        self.f.write_text(json.dumps(self.d))


async def chay(bot: BotDung, giai: list, toi_da_cau: int, toi_da_tien: float, so_tay: SoTay, lam_lai: bool,
               im_neu_trong: bool = False):
    cau, thay = [], set()
    for g in giai:
        try:
            for q in bot.metaculus_client.get_all_open_questions_from_tournament(g):
                if q.id_of_question not in thay and (lam_lai or not q.already_forecasted):
                    thay.add(q.id_of_question)
                    cau.append(q)
        except Exception as e:
            log.error("Không lấy được câu hỏi của giải %s: %s", g, e)
    cau = [q for q in cau if so_tay.duoc_thu(q.id_of_question)]
    cau.sort(key=lambda q: q.close_time or datetime.max.replace(tzinfo=timezone.utc))   # sắp đóng làm trước
    if im_neu_trong and not cau:
        return []
    print(f"\nCó {len(cau)} câu chưa làm, lượt này làm tối đa {toi_da_cau} câu"
          + ("" if dung_goi_claude() else f", tối đa {toi_da_tien:.2f} đô"))
    xong, tien = [], 0.0
    for q in cau[:toi_da_cau]:
        du_kien = 0 if dung_goi_claude() else (tien / len(xong) if xong else 0.3)
        if tien + du_kien > toi_da_tien:
            print("Sắp chạm mức tiền của lượt này, dừng.")
            break
        truoc = NaoClaude.thanh_cong
        with MonetaryCostManager() as dem:
            r = (await bot.forecast_questions([q], return_exceptions=True))[0]
        gia = 0.0 if dung_goi_claude() else dem.current_usage + TIEN_TIM_WEB
        tien += gia
        xong.append(r)
        if isinstance(r, ForecastReport):
            # Nhật ký chạy trên GitHub ai cũng xem được, nên không in dự đoán ra đó
            doan = "" if os.getenv("GITHUB_ACTIONS") else type(r).make_readable_prediction(r.prediction)[:160]
            print(f"OK    {gia:.3f}$  {q.page_url}  {doan}")
        elif NaoClaude.het_luot:
            print(f"Gói Claude hết lượt hoặc token sai, dừng, lượt sau làm tiếp. {str(r)[:300]}")
            break
        elif dem.current_usage == 0 and NaoClaude.thanh_cong == truoc:
            # Chưa gọi được model nào: hết tiền, sai key hoặc mất mạng, không phải lỗi của câu hỏi
            print(f"Không gọi được model nào, dừng. Kiểm tra token Claude hoặc key OpenRouter. {str(r)[:300]}")
            break
        else:
            so_tay.hong(q.id_of_question)
            print(f"HỎNG  {gia:.3f}$  {q.page_url}  {str(r)[:200]}")
    ok = sum(isinstance(r, ForecastReport) for r in xong)
    print(f"Xong {ok}/{len(xong)} câu, " + (f"gọi Claude {NaoClaude.thanh_cong} lần, tính vào gói"
                                           if dung_goi_claude() else f"tốn khoảng {tien:.2f} đô"))
    return xong


def kiem_tra() -> int:
    """Thử từng nguồn, không tốn tiền, không nộp gì."""
    from datetime import timedelta
    import requests
    han = datetime.now(timezone.utc).date() + timedelta(days=14)

    def openrouter():
        k = requests.get("https://openrouter.ai/api/v1/key", timeout=20,
                         headers={"Authorization": f"Bearer {os.environ['OPENROUTER_API_KEY']}"})
        k.raise_for_status()
        d = k.json()["data"]
        return f"đã dùng {d.get('usage')} đô, hạn mức {d.get('limit')}, còn {d.get('limit_remaining')}"

    def claude():
        return "trả lời " + asyncio.run(NaoClaude("haiku", cho=120).invoke("Reply with the single word OK."))[:40]

    def giai(g):
        n = len(MetaculusClient().get_all_open_questions_from_tournament(g))
        return f"{n} câu đang mở"

    hong = 0
    for ten, bat_buoc, ham in [
        ("Metaculus, MiniBench", True, lambda: giai("minibench")),
        ("Metaculus, mùa Xuân 2027", True, lambda: giai(MUA_GIAI)),
        ("Metaculus, Animal Futures", False, lambda: giai(33016)),
        ("Gói Claude", True, claude) if dung_goi_claude() else ("OpenRouter", True, openrouter),
        ("Yahoo", False, lambda: so_lieu.lay_so_lieu("yahoo", "AAPL", han, None)[:110]),
        ("FRED", False, lambda: so_lieu.lay_so_lieu("fred", "DGS10", han, None)[:110]),
        ("Polymarket", False, lambda: so_lieu._polymarket("Fed")[0][:110]),
        ("Manifold", False, lambda: so_lieu._manifold("Fed")[0][:110]),
    ]:
        try:
            print(f"ĐƯỢC   {ten}: {ham()}")
        except Exception as e:
            hong += bat_buoc
            print(f"{'HỎNG ' if bat_buoc else 'BỎ QUA'} {ten}: {type(e).__name__} {str(e)[:150]}")
    return 1 if hong else 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--giai", choices=GIAI, default="minibench")
    p.add_argument("--khong-nop", action="store_true", help="chỉ in ra, không gửi lên Metaculus")
    p.add_argument("--so-cau", type=int, default=int(os.getenv("SO_CAU") or 12))
    p.add_argument("--tien", type=float, default=float(os.getenv("TIEN_MOI_LUOT") or 3))
    p.add_argument("--kiem-tra", action="store_true", help="thử key và các nguồn số liệu, không tốn tiền")
    a = p.parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    if not os.getenv("METACULUS_TOKEN"):
        print("Chưa có METACULUS_TOKEN.")
        return 1
    if not dung_goi_claude() and not os.getenv("OPENROUTER_API_KEY"):
        print("Bot cần CLAUDE_CODE_OAUTH_TOKEN (dùng gói Claude) hoặc OPENROUTER_API_KEY (trả theo lần gọi).")
        return 1
    NaoClaude.het_luot = False
    if a.kiem_tra:
        return kiem_tra()
    litellm.register_model({m: {"input_cost_per_token": v / 1e6, "output_cost_per_token": r / 1e6,
                                "litellm_provider": "openrouter", "mode": "chat"} for m, (v, r) in GIA.items()})
    chung = dict(publish_reports_to_metaculus=not a.khong_nop, folder_to_save_reports_to=None,
                 skip_previously_forecasted_questions=False, extra_metadata_in_explanation=True,
                 metaculus_client=MetaculusClient())
    if dung_goi_claude():       # cùng một bot với bản treo trên máy, mỗi câu 2 lần gọi Claude
        from treo import BotTreo
        bot = BotTreo(model=os.getenv("CLAUDE_MODEL") or "opus", required_successful_predictions=1.0, **chung)
    else:
        doi = [m.strip() for m in (os.getenv("DOI_HINH") or "").split(",") if m.strip()] or DOI_HINH
        bot = BotDung(doi_hinh=doi, required_successful_predictions=0.5, **chung)
    so_tay, loi, kq = SoTay(Path("so_tay.json")), None, []
    try:
        kq = asyncio.run(chay(bot, GIAI[a.giai], a.so_cau, a.tien, so_tay, a.giai == "thu_nghiem"))
    except Exception as e:
        loi = e
    ma = 1 if kq and not any(isinstance(r, ForecastReport) for r in kq) else 0
    if NaoClaude.het_luot and any("limit" in str(r).lower() for r in kq):
        ma = 0          # hết lượt của gói thì lượt sau làm tiếp, khỏi báo lỗi qua mail mỗi 20 phút
    # Giải phụ: chỉ khi giải chính đã hết câu chờ, gói còn lượt, và dùng gói Claude (không tốn tiền thật).
    # Giải phụ ra sao cũng không đổi kết quả của lượt.
    if (a.giai not in ("thu_nghiem", "chi_minibench") and dung_goi_claude() and not NaoClaude.het_luot
            and len(kq) < a.so_cau):
        try:
            import animal
            animal.chay_them(animal.BotDai(model=os.getenv("CLAUDE_MODEL") or "opus",
                                           required_successful_predictions=1.0, **chung),
                             so_tay, BAT_DAU, not a.khong_nop)
        except Exception as e:
            print(f"Animal Futures không chạy được: {type(e).__name__}")
    if loi:
        raise loi
    return ma


if __name__ == "__main__":
    sys.exit(main())
