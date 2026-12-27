"""Số liệu thật cho bot: lịch sử giá/chỉ số và giá trên các chợ dự đoán. Không cần key."""
from __future__ import annotations

import csv
import io
import json
import logging
import math
from datetime import date, datetime, timedelta, timezone

import numpy as np
import requests

log = logging.getLogger(__name__)
MOC = (10, 20, 40, 50, 60, 80, 90)


def _lay(url: str, **params):
    r = requests.get(url, params=params, timeout=20, headers={"User-Agent": "Mozilla/5.0 (forecast bot)"})
    r.raise_for_status()
    return r


def lay_yahoo(ma: str) -> tuple[list[date], np.ndarray]:
    import yfinance as yf

    df = yf.Ticker(ma).history(period="3y", auto_adjust=False)["Close"].dropna()
    return [d.date() for d in df.index], df.to_numpy(float)


def lay_fred(ma: str) -> tuple[list[date], np.ndarray]:
    dau = (datetime.now(timezone.utc) - timedelta(days=365 * 6)).date().isoformat()
    dong = list(csv.reader(io.StringIO(_lay("https://fred.stlouisfed.org/graph/fredgraph.csv", id=ma, cosd=dau).text)))
    cap = [(date.fromisoformat(d), float(v)) for d, v, *_ in dong[1:] if v not in ("", ".")]
    return [d for d, _ in cap], np.array([v for _, v in cap])


def thong_ke(ngay: list[date], gia: np.ndarray, han: date, nguong: float | None = None,
             theo_ti_le: bool = True) -> dict | None:
    """Từ hôm có số liệu cuối tới `han`, lịch sử thường nhảy bao nhiêu? Trả về các mốc phần trăm."""
    if len(gia) < 40:
        return None
    cach = float(np.median([(b - a).days for a, b in zip(ngay[-60:], ngay[-59:])])) or 1
    con = (han - ngay[-1]).days
    if con <= 0:
        return None
    # Số liệu theo ngày giao dịch: 5 phiên mỗi 7 ngày. Loại khác thì chia theo nhịp ra số liệu.
    co_cuoi_tuan = any(d.weekday() >= 5 for d in ngay[-30:])
    buoc = con if (cach == 1 and co_cuoi_tuan) else (
        int(np.busday_count(ngay[-1], han)) if cach == 1 else round(con / cach))
    buoc = max(1, buoc)
    g = gia[-750:]
    if len(g) < buoc * 4 + 20:      # quá ít đoạn lịch sử để nói gì
        return None
    ti_le = theo_ti_le and bool((g > 0).all())
    nhay = np.log(g[buoc:] / g[:-buoc]) if ti_le else g[buoc:] - g[:-buoc]
    # Nửa gần đây tính nặng gấp đôi vì độ dao động hay đổi theo thời kỳ
    nhay = np.concatenate([nhay, nhay[len(nhay) // 2:]])
    nhay = nhay - nhay.mean() * 0.5  # đà tăng cũ chỉ tin một nửa
    cuoi = float(gia[-1])
    toi = cuoi * np.exp(nhay) if ti_le else cuoi + nhay
    kq = {"cuoi": cuoi, "ngay_cuoi": ngay[-1].isoformat(), "buoc": buoc, "so_mau": len(g) - buoc,
          "moc": {p: float(np.percentile(toi, p)) for p in MOC}}
    if nguong is not None and math.isfinite(nguong):
        kq["nguong"], kq["tren_nguong"] = nguong, float((toi > nguong).mean())
    return kq


def viet_so_lieu(ten: str, ngay: list[date], gia: np.ndarray, tk: dict | None) -> str:
    gan = ", ".join(f"{d.isoformat()}: {v:.6g}" for d, v in list(zip(ngay, gia))[-10:])
    s = f"Historical data for {ten}. Latest observations: {gan}.\n"
    if tk:
        s += (f"Mechanical baseline: starting from {tk['cuoi']:.6g} on {tk['ngay_cuoi']} and applying the "
              f"historical {tk['buoc']}-observation moves ({tk['so_mau']} overlapping windows), the value on the "
              "resolution date has percentiles " + ", ".join(f"P{p}={v:.6g}" for p, v in tk["moc"].items()) + ".")
        if "tren_nguong" in tk:
            s += f" Share of simulated outcomes above {tk['nguong']:.6g}: {tk['tren_nguong']:.0%}."
        s += (" This baseline knows nothing about news or scheduled events, and it describes the value ON the"
              " resolution date, not whether a level is touched at any time before it.")
    return s


def lay_so_lieu(nguon: str, ma: str, han: date, nguong: float | None) -> str:
    ngay, gia = {"yahoo": lay_yahoo, "fred": lay_fred}[nguon](ma)
    if not len(gia):
        return ""
    # Lãi suất, tỉ lệ thất nghiệp... dao động theo điểm chứ không theo phần trăm
    ti_le = nguon == "yahoo" and not ma.upper().startswith(("^TNX", "^IRX", "^FVX", "^TYX", "^VIX"))
    return viet_so_lieu(f"{ma} ({nguon})", ngay, gia, thong_ke(ngay, gia, han, nguong, ti_le))


def _polymarket(tu: str) -> list[str]:
    ra = []
    dl = _lay("https://gamma-api.polymarket.com/public-search", q=tu, events_status="active", limit_per_type=6).json()
    for ev in dl.get("events") or []:
        con = []
        for m in ev.get("markets") or []:
            gia = m.get("outcomePrices")
            gia = json.loads(gia) if isinstance(gia, str) else gia
            kl = float(m.get("volumeNum") or m.get("volume") or 0)
            if gia and kl > 0 and not m.get("closed"):   # chưa ai giao dịch thì giá 50% là giả
                con.append((kl, m.get("groupItemTitle") or m.get("question"), float(gia[0]), m.get("endDate", "")[:10]))
        con.sort(key=lambda t: -t[0])
        if con:
            ra.append(f"[Polymarket] {ev.get('title')} :: " + "; ".join(
                f"{t} = {p:.0%} (volume ${k:,.0f}, ends {h})" for k, t, p, h in con[:6]))
    return ra


def _manifold(tu: str) -> list[str]:
    dl = _lay("https://api.manifold.markets/v0/search-markets", term=tu, filter="open", limit=8).json()
    return [f"[Manifold, play money] {m['question']} = {m['probability']:.0%} "
            f"({m.get('uniqueBettorCount', 0)} traders, closes "
            f"{datetime.fromtimestamp(min(m.get('closeTime') or 0, 4e12) / 1000, timezone.utc):%Y-%m-%d})"
            for m in dl if m.get("outcomeType") == "BINARY" and m.get("probability") is not None
            and m.get("uniqueBettorCount", 0) >= 5]


def cho_du_doan(cac_tu: list[str]) -> str:
    ra: list[str] = []
    for tu in cac_tu[:2]:
        for ham in (_polymarket, _manifold):
            try:
                ra += [x for x in ham(tu) if x not in ra]
            except Exception as e:
                log.warning("Bỏ qua %s: %s", ham.__name__, e)
    return "\n".join(ra[:12])
