"""Luyện tập, không nộp gì lên Metaculus.

Phần 1 (không gọi AI): lấy giá thật, giả vờ đứng ở nhiều ngày trong quá khứ rồi xem khoảng đoán có trúng đúng tỉ lệ không.
Phần 2 (4 lần gọi Claude): làm lại 41 câu cũ mà KHÔNG cho tìm web, vì tìm web là thấy luôn đáp án.
"""
from __future__ import annotations

import asyncio
import json
import math
import os
import sys
from datetime import datetime
from pathlib import Path

os.environ["NAO"] = "claude"
import numpy as np

import so_lieu
from bot_dung import NaoClaude, doc_json
from treo import BAI_HOC

THU_MUC = Path(__file__).parent
NGUON = [("yahoo", m) for m in ("AAPL", "NVDA", "TSLA", "MSTR", "KO", "SPY", "^VIX", "BZ=F", "CL=F", "GC=F", "BTC-USD",
                                "ETH-USD", "DOGE-USD", "EURUSD=X", "KRW=X", "JPY=X", "NOVA", "PLUG", "RELIANCE.NS",
                                "^N225")] + [("fred", m) for m in ("DGS10", "DGS2", "T10Y2Y", "DEXUSEU")]
CHUNG = ("Each question below was asked on {ngay}. You cannot search. Forecast each one from what you know and from base "
         "rates. The score is a log score, so avoid extreme numbers without a reason.\n")


def luyen_so(lay=None) -> tuple[list[str], dict]:
    lay = lay or {"yahoo": so_lieu.lay_yahoo, "fred": so_lieu.lay_fred}
    ra, gop = [], {}
    for nguon, ma in NGUON:
        try:
            ngay, gia = lay[nguon](ma)
        except Exception as e:
            ra.append(f"{ma}: không lấy được ({type(e).__name__})")
            continue
        ti_le, dem = nguon == "yahoo" and not ma.startswith("^VIX"), {1: [], 5: [], 10: []}
        for h in dem:
            for i in range(max(260, len(gia) - 400), len(gia) - h, 7):
                k = so_lieu.thong_ke(ngay[:i], gia[:i], ngay[i - 1 + h], None, ti_le)
                if k:
                    that = gia[i - 1 + h]
                    dem[h].append((k["moc"][10] <= that <= k["moc"][90], k["moc"][40] <= that <= k["moc"][60]))
        for h, d in dem.items():
            gop.setdefault(h, []).extend(d)
        ra.append(f"{ma}: " + ", ".join(f"{h} phiên {np.mean([x[0] for x in d]):.0%}" for h, d in dem.items() if d))
    return ra, {h: (float(np.mean([x[0] for x in d])), float(np.mean([x[1] for x in d])), len(d))
                for h, d in gop.items() if d}


def diem(p, y):
    p = np.clip(np.array(p, float), .01, .99)
    y = np.array(y)
    return {"brier": float(np.mean((p - y) ** 2)), "log": float(np.mean(np.log2(np.where(y, p, 1 - p)) * 100 + 100))}


async def luyen_cau(model: str) -> dict:
    de = json.loads((THU_MUC / "de_cu.json").read_text(encoding="utf-8"))
    nao, ra = NaoClaude(model, cho=600), {}
    for ten, them in (("không có bài học", ""), ("có bài học", "Lessons from earlier rounds:\n" + BAI_HOC)):
        p = [math.nan] * len(de)
        for ngay in sorted({d["ngay"] for d in de}):
            stt = [i for i, d in enumerate(de) if d["ngay"] == ngay]
            tra = await nao.invoke(
                CHUNG.format(ngay=ngay) + them + "\n" + "\n".join(f"{i}. {de[i]['cau']}" for i in stt)
                + '\n\nThink briefly, then reply with one JSON object only: {"question number": probability of Yes '
                  "from 0 to 100, ...} with every question included.")
            d = doc_json(tra)
            for i in stt:
                p[i] = float(d[str(i)]) / 100
        ra[ten] = p
    y = [d["dap_an"] for d in de]
    nen = float(np.mean(y))
    return {"de": de, "p": ra, "bang": {"đoán đại 50% hết": diem([.5] * len(y), y),
                                        f"đoán đều {nen:.0%}": diem([nen] * len(y), y),
                                        **{k: diem(v, y) for k, v in ra.items()}}}


def main(model: str = "opus") -> Path:
    dong = [f"Luyện tập {datetime.now():%Y-%m-%d %H:%M}, Claude {model}", "",
            "PHẦN 1. Đoán con số bằng lịch sử giá. Khoảng 10-90 đúng chuẩn thì phải trúng 80%."]
    print("Phần 1: thử với giá thật, chờ khoảng một phút...")
    chi_tiet, gop = luyen_so()
    dong += chi_tiet + [f"Gộp lại, {h} phiên: khoảng 10-90 trúng {a:.1%} (chuẩn 80%), khoảng 40-60 trúng {b:.1%} "
                        f"(chuẩn 20%), {n} lần thử" for h, (a, b, n) in gop.items()]
    print("\n".join(dong[-3:]))
    dong += ["", "PHẦN 2. 41 câu có/không cũ, không cho tìm web. Brier càng thấp càng tốt, log càng cao càng tốt."]
    print("Phần 2: Claude làm lại đề cũ, chờ vài phút...")
    try:
        k = asyncio.run(luyen_cau(model))
        dong += [f"{t}: Brier {d['brier']:.3f}, log {d['log']:.1f}" for t, d in k["bang"].items()]
        print("\n".join(dong[-4:]))
        dong += ["", "đáp án | không bài học | có bài học | câu"]
        a, b = k["p"].values()
        dong += [f"{'CÓ' if d['dap_an'] else 'không'} | {x:.0%} | {z:.0%} | {d['cau']}"
                 for d, x, z in zip(k["de"], a, b)]
    except Exception as e:
        dong.append(f"Phần 2 hỏng: {e!r}")
        print(dong[-1])
    (THU_MUC / "ket_qua_luyen").mkdir(exist_ok=True)
    f = THU_MUC / "ket_qua_luyen" / f"{datetime.now():%Y-%m-%d_%H%M}.txt"
    f.write_text("\n".join(dong), encoding="utf-8")
    print(f"\nXong. Kết quả ở {f}")
    return f


if __name__ == "__main__":
    main(*sys.argv[1:2])
