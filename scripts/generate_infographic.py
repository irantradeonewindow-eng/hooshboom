#!/usr/bin/env python3
r"""
Daily market infographic (PNG) + Telegram caption, generated from data/history/*.csv.

Everything (numbers AND wording of the conclusions) is computed from the data, so the same
script works every day. With >= 2 complete scrapes you get the full dynamics report
(trend, survival, flows, who sells fast); with 1 complete scrape you get a snapshot report.

Usage (PowerShell):
  py scripts\generate_infographic.py                    # target "sadra", newest complete day
  py scripts\generate_infographic.py --target shiraz
  py scripts\generate_infographic.py --window 21        # analyse the last 21 days
  py scripts\generate_infographic.py --date 2026-12-23  # as-of date

Output:
  outputs/infographics/market_<target>_<date>.png  (+ .txt caption, + _report.txt full text)
  outputs/infographics/latest_<target>.png / .txt / _report.txt / .json   <- read by send_telegram.py
Needs: pandas, numpy, playwright (+ `py -m playwright install chromium`).
"""

from __future__ import annotations

import argparse
import colorsys
import html
import json
import re
import shutil
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from divar_sadra.utils import setup_console  # noqa: E402

JALALI_MONTHS = ["فروردین", "اردیبهشت", "خرداد", "تیر", "مرداد", "شهریور",
                 "مهر", "آبان", "آذر", "دی", "بهمن", "اسفند"]
FONT = "'Vazirmatn','Tahoma','Noto Sans Arabic','Segoe UI','DejaVu Sans',sans-serif"


# ----------------------------------------------------------------------------- helpers
def g2j(gy: int, gm: int, gd: int) -> tuple[int, int, int]:
    g_d_m = [0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334]
    if gy > 1600:
        jy, gy = 979, gy - 1600
    else:
        jy, gy = 0, gy - 621
    gy2 = gy + 1 if gm > 2 else gy
    days = 365 * gy + (gy2 + 3) // 4 - (gy2 + 99) // 100 + (gy2 + 399) // 400 - 80 + gd + g_d_m[gm - 1]
    jy += 33 * (days // 12053)
    days %= 12053
    jy += 4 * (days // 1461)
    days %= 1461
    if days > 365:
        jy += (days - 1) // 365
        days = (days - 1) % 365
    if days < 186:
        return jy, 1 + days // 31, 1 + days % 31
    return jy, 7 + (days - 186) // 30, 1 + (days - 186) % 30


def jalali_str(ts: pd.Timestamp) -> str:
    jy, jm, jd = g2j(ts.year, ts.month, ts.day)
    return f"{jd} {JALALI_MONTHS[jm - 1]} {jy}"


def color(v: float, lo: float, hi: float) -> str:
    t = min(max((v - lo) / (hi - lo + 1e-9), 0), 1)
    r, g, b = colorsys.hsv_to_rgb((1 - t) * 0.30, 0.6, 0.82)
    return "#%02x%02x%02x" % (int(r * 255), int(g * 255), int(b * 255))


def sgn(v: float, nd: int = 1) -> str:
    return f'<bdi dir="ltr">{v:+.{nd}f}%</bdi>'


def nice_round(v: float, step: float = 0.5) -> float:
    return round(v / step) * step


# ----------------------------------------------------------------------------- data
def load(history_dir: Path, target: str):
    obs_path = history_dir / "observations.csv"
    if not obs_path.exists():
        raise SystemExit(f"Not found: {obs_path}  (run scripts/build_history.py first)")
    o = pd.read_csv(obs_path, parse_dates=["date"])
    if "target" in o.columns:
        o = o[o["target"] == target]
    for c in ("price", "price_per_sqm_million", "area_sqm", "ppsqm_rel"):
        if c not in o.columns:
            o[c] = np.nan
    if "is_non_apartment_ad" in o.columns:
        o = o[o["is_non_apartment_ad"].fillna(0) == 0]
    o = o.copy()
    o["nb"] = (o.get("neighborhood_or_complex", pd.Series(index=o.index, dtype=object))
               .fillna("").astype(str).str.split(",").str[0].str.strip().replace("", np.nan))
    if "district" not in o.columns:
        o["district"] = np.nan
    cnt = o.groupby("date")["token"].nunique()

    status = None
    dl_path = history_dir / "day_log.csv"
    if dl_path.exists():
        dl = pd.read_csv(dl_path, parse_dates=["date"])
        if "target" in dl.columns:
            dl = dl[dl["target"] == target]
        status = dict(zip(dl["date"], dl["status"]))
    if status:
        complete = sorted(d for d in cnt.index if status.get(d) == "complete")
    else:  # heuristic when day_log is missing
        ref = cnt.quantile(0.75)
        complete = sorted(d for d in cnt.index if cnt[d] >= 0.6 * ref)
    return o, cnt, complete


def segments(b: pd.DataFrame, col, minn: int):
    r = b.groupby(col, observed=True)["gone"].agg(["mean", "size"])
    return [(k, float(v["mean"]) * 100, int(v["size"])) for k, v in r.iterrows() if v["size"] >= minn]


# ----------------------------------------------------------------------------- svg
def svg_lines(series, xs, ymin, ymax, colors, w=560, h=262):
    l, r, bt, t = 46, 16, 40, 14
    X = lambda v: l + v / max(max(xs), 1) * (w - l - r)
    Y = lambda v: t + (ymax - v) / (ymax - ymin) * (h - t - bt)
    s = f'<svg viewBox="0 0 {w} {h}" width="100%" style="direction:ltr">'
    for k in range(5):
        v = ymin + (ymax - ymin) * k / 4
        s += (f'<line x1="{l}" x2="{w - r}" y1="{Y(v):.1f}" y2="{Y(v):.1f}" stroke="#e5ebf1"/>'
              f'<text x="{l - 6}" y="{Y(v) + 4:.1f}" font-size="11" fill="#7a8794" text-anchor="end">{v:.1f}</text>')
    for xv in xs:
        s += f'<text x="{X(xv):.1f}" y="{h - 20}" font-size="11" fill="#7a8794" text-anchor="middle">{xv}</text>'
    s += f'<text x="{(l + w - r) / 2}" y="{h - 3}" font-size="11" fill="#7a8794" text-anchor="middle">days since start</text>'
    for ys, c in zip(series, colors):
        pts = " ".join(f"{X(a):.1f},{Y(v):.1f}" for a, v in zip(xs, ys))
        s += f'<polyline fill="none" stroke="{c}" stroke-width="3" points="{pts}"/>'
        for a, v in zip(xs, ys):
            s += f'<circle cx="{X(a):.1f}" cy="{Y(v):.1f}" r="3.5" fill="{c}"/>'
        s += (f'<text x="{X(xs[-1]) - 4:.1f}" y="{Y(ys[-1]) - 9:.1f}" font-size="12" font-weight="700" '
              f'fill="{c}" text-anchor="end">{ys[-1]:.1f}</text>')
    return s + "</svg>"


def svg_flows(flows, w=560, h=230):
    mx = max(max(f[1], f[2]) for f in flows) * 1.15 or 1
    bw = (w - 60) / len(flows)
    fs = 10.5 if len(flows) <= 8 else 8.5
    s = f'<svg viewBox="0 0 {w} {h}" width="100%" style="direction:ltr">'
    for k in range(5):
        v = mx * k / 4
        y = h - 34 - (v / mx) * (h - 60)
        s += (f'<line x1="44" x2="{w}" y1="{y:.1f}" y2="{y:.1f}" stroke="#e5ebf1"/>'
              f'<text x="38" y="{y + 4:.1f}" font-size="11" fill="#7a8794" text-anchor="end">{v:.0f}</text>')
    for i, (lab, nw, gn, _dd) in enumerate(flows):
        x0 = 48 + i * bw
        for j, (v, c) in enumerate(((nw, "#2d7fb8"), (gn, "#e08a1e"))):
            bh = v / mx * (h - 60)
            bx = x0 + 4 + j * (bw / 2 - 4)
            bww = bw / 2 - 6
            s += (f'<rect x="{bx:.1f}" y="{h - 34 - bh:.1f}" width="{bww:.1f}" height="{bh:.1f}" rx="3" fill="{c}"/>'
                  f'<text x="{bx + bww / 2:.1f}" y="{h - 38 - bh:.1f}" font-size="{fs}" text-anchor="middle" fill="#445">{v:.0f}</text>')
        s += f'<text x="{x0 + bw / 2:.1f}" y="{h - 16}" font-size="{fs + 0.5}" text-anchor="middle" fill="#7a8794">{lab}</text>'
    return s + "</svg>"


def svg_hist(prices_b: np.ndarray, w=560, h=200):
    hi = np.nanpercentile(prices_b, 98)
    step = max(0.5, nice_round(hi / 18, 0.5))
    edges = np.arange(0, hi + step, step)
    counts, edges = np.histogram(prices_b, bins=edges)
    mx = counts.max() or 1
    bars = ""
    for i, c in enumerate(counts):
        bars += (f'<div class="hc"><div class="hbar" style="height:{c / mx * 100:.0f}%"></div>'
                 f'<div class="hl">{edges[i]:g}</div></div>')
    return f'<div class="hist">{bars}</div>'


def bars_html(rows, hi_scale):
    out = ""
    for k, v, n in rows:
        out += (f'<div class="brow"><div class="bl">{html.escape(str(k))}</div><div class="bt">'
                f'<div class="bf" style="width:{min(v / hi_scale, 1) * 100:.1f}%;background:{color(v, 0.2 * hi_scale, 0.9 * hi_scale)}"></div>'
                f'</div><div class="bv">{v:.0f}%</div><div class="bn">n={n}</div></div>')
    return out


CSS = f"""
*{{box-sizing:border-box}} body{{margin:0;background:#eef2f6;font-family:{FONT};color:#1d2b3a;width:1400px}}
.wrap{{padding:34px 40px}} h1{{margin:0;font-size:38px;color:#0f3b5f}} .sub{{color:#5b6b7b;margin-top:8px;font-size:16px;line-height:1.7}}
.kpis{{display:grid;grid-template-columns:repeat(6,1fr);gap:12px;margin:20px 0}} .k{{background:#fff;border-radius:14px;padding:14px 16px;box-shadow:0 1px 4px #0001}}
.k .v{{font-size:30px;font-weight:700;color:#0f5f8f}} .k .t{{font-size:13.5px;color:#46586a;margin-top:2px}} .k .u{{font-size:12px;color:#8a97a5;margin-top:2px;line-height:1.5}}
.grid{{display:grid;grid-template-columns:1fr 1fr;gap:16px}} .card{{background:#fff;border-radius:14px;padding:18px 22px;box-shadow:0 1px 4px #0001}} .full{{grid-column:1/3}}
h2{{margin:0 0 4px;font-size:20px;color:#0f3b5f}} .sub2{{font-size:12.5px;color:#6a7886;margin-bottom:10px;line-height:1.7}}
table{{width:100%;border-collapse:collapse;font-size:14.5px}} th{{color:#5b6b7b;font-weight:600;text-align:center;padding:6px 4px;border-bottom:2px solid #dde5ee;font-size:12.5px}}
td{{text-align:center;padding:5px 4px;border-bottom:1px solid #eef2f6}} td.nm{{text-align:right;font-weight:600}}
.brow{{display:grid;grid-template-columns:170px 1fr 42px 54px;align-items:center;gap:8px;margin:5px 0;font-size:14px}} .bt{{background:#eef2f6;border-radius:6px;height:18px}} .bf{{height:18px;border-radius:6px}} .bv{{font-weight:700;text-align:center}} .bn{{color:#8a97a5;font-size:11.5px}} .bl{{font-weight:600}}
.grp{{font-size:12.5px;color:#0f5f8f;font-weight:700;margin:10px 0 2px;border-bottom:1px dashed #cfe0ee}} .leg span{{display:inline-block;margin-left:14px;font-size:12.5px}} .dot{{display:inline-block;width:10px;height:10px;border-radius:50%;margin-left:5px}}
.hist{{display:flex;align-items:flex-end;height:170px;gap:3px;direction:ltr;margin-top:6px}} .hc{{flex:1;display:flex;flex-direction:column;justify-content:flex-end;align-items:center;height:100%}}
.hbar{{width:100%;background:#4a90c2;border-radius:4px 4px 0 0}} .hl{{font-size:10.5px;color:#667;margin-top:4px}}
.take{{display:grid;grid-template-columns:repeat(3,1fr);gap:12px}} .tk{{border-radius:12px;padding:13px 15px;font-size:14px;line-height:1.75}} .tk b{{display:block;font-size:15.5px;margin-bottom:3px}}
.t0{{background:#e6f4ea}} .t1{{background:#e8f0fb}} .t2{{background:#fff4e0}} .t3{{background:#f3e9fb}} .t4{{background:#fde8e8}} .t5{{background:#e6f6f6}}
.foot{{margin-top:14px;font-size:12px;color:#6a7886;line-height:1.85}} .chan{{text-align:left;direction:ltr;font-size:13px;color:#0f5f8f;font-weight:700;margin-top:6px}}
"""


# ----------------------------------------------------------------------------- build
def build(o, cnt, complete, as_of, window, target, title_city, channel):
    last = as_of
    cw = [d for d in complete if last - pd.Timedelta(days=window - 1) <= d <= last]
    if not cw:
        raise SystemExit("No complete scrape in the requested window.")
    base = cw[0]
    all_days = sorted(d for d in cnt.index if base <= d <= last)
    sets = {d: set(o.loc[o.date == d, "token"]) for d in all_days}
    L = o[o.date == last]
    has_hist = len(cw) >= 2 and (last - base).days >= 3

    n_now = len(sets[last])
    K = dict(n=n_now, med=L.price.median() / 1e9, pp=L.price_per_sqm_million.median(),
             ladder=L.is_ladder.mean() * 100 if "is_ladder" in L else float("nan"))

    kpis = [(f"{K['n']:,}", f"آگهی فعال ({last:%m-%d})", "")]
    kpis.append((f"{K['med']:.1f}", "میانه‌ی قیمت (میلیارد)", ""))
    kpis.append((f"{K['pp']:.0f}", "میانه‌ی قیمت هر متر (میلیون)", f"از {int(L.price_per_sqm_million.notna().sum()):,} آگهی دارای متراژ"))
    kpis.append((f"{K['ladder']:.0f}٪", "آگهی نردبان‌شده", "فروشنده برای دیده‌شدن هزینه کرده"))

    cards, takeaways, caption = [], [], []
    seg_info = {}

    if has_hist:
        # ---- trend
        m = o[o.date.isin(cw)].groupby("date").agg(p=("price", "median"), pp=("price_per_sqm_million", "median"))
        xs = [(d - base).days for d in m.index]
        idx_p = (m.p / m.p.iloc[0] * 100).tolist()
        idx_pp = (m.pp / m.pp.iloc[0] * 100).tolist()
        pp_ = o[o.date.isin(cw)].sort_values(["token", "date"]).copy()
        pp_["prev"] = pp_.groupby("token").price.shift()
        q = pp_[pp_.prev.notna() & pp_.price.notna()].copy()
        q["ch"] = q.price / q.prev - 1
        step = q.groupby("date").ch.mean()
        chain = [100.0]
        for d in cw[1:]:
            chain.append(chain[-1] * (1 + float(step.get(d, 0))))
        d_med, d_pp, drift = idx_p[-1] - 100, idx_pp[-1] - 100, chain[-1] - 100
        span_days = (last - base).days
        monthly = drift / span_days * 30 if span_days else 0.0

        # ---- survival & flows
        coh = sets[base]
        N = len(coh)
        surv = []
        for d in cw:
            later = set().union(*[sets[x] for x in all_days if x >= d])
            surv.append(((d - base).days, len(coh & later) / N * 100))
        flows = []
        for a, c in zip(cw, cw[1:]):
            dd = (c - a).days
            flows.append((f"{a:%d}→{c:%d}", len(sets[c] - sets[a]) / dd, len(sets[a] - sets[c]) / dd, dd))
        flows = flows[-10:]
        avg_new, avg_gone = np.mean([f[1] for f in flows]), np.mean([f[2] for f in flows])
        turn = (avg_new + avg_gone) / 2 / max(np.mean([cnt[d] for d in cw]), 1) * 100

        prev_cw = [d for d in cw if d < last]
        end_set = sets[last] | (sets[prev_cw[-1]] if prev_cw else set())
        gone = coh - end_set
        b = o[o.date == base].drop_duplicates("token").set_index("token")
        b["gone"] = b.index.isin(gone).astype(int)
        b["pr"] = b.price / 1e9
        overall_gone = b.gone.mean() * 100

        cohp = o[o.token.isin(coh) & o.date.isin(all_days)].sort_values("date").groupby("token").agg(
            f=("price", "first"), l=("price", "last"))
        cohp["ch"] = cohp.l / cohp.f - 1
        chv = cohp.ch.dropna()
        chg_share = (chv.abs() > 0.001).mean() * 100
        ups, dns = (chv > 0.001).sum(), (chv < -0.001).sum()
        med_up = chv[chv > 0.001].median() * 100 if ups else float("nan")
        med_dn = chv[chv < -0.001].median() * 100 if dns else float("nan")
        up_share = ups / max(ups + dns, 1) * 100

        kpis = [kpis[0], (f"{K['med']:.1f}", "میانه‌ی قیمت (میلیارد)", f"{sgn(d_med)} نسبت به {base:%m-%d}"),
                (f"{K['pp']:.0f}", "میانه‌ی قیمت هر متر (میلیون)", f"{sgn(d_pp)} نسبت به {base:%m-%d}"),
                (sgn(drift), "تغییر قیمت «همان آگهی‌ها»", f"میانگین در {span_days} روز (روند واقعی قیمت درخواستی)"),
                (f"{surv[-1][1]:.0f}٪", f"آگهی‌های {base:%m-%d} که هنوز هستند", f"روزانه حدود {turn:.1f}٪ جابه‌جایی"),
                (f"{chg_share:.0f}٪", "آگهی‌هایی که قیمتشان را عوض کردند", f"{up_share:.0f}٪ تغییرها افزایش بوده")]

        lo = np.floor(min(min(idx_p), min(idx_pp), min(chain)) * 2 - 0.5) / 2
        hi = np.ceil(max(max(idx_p), max(idx_pp), max(chain)) * 2 + 0.5) / 2
        cards.append(f'''<div class="card"><h2>روند قیمت: بازار در برابر همان آگهی‌ها</h2><div class="sub2">شاخص ({base:%m-%d} = 100). اگر میانه‌ی بازار بیشتر از «همان آگهی‌ها» بالا برود، بخشی از آن اثر ترکیب است (آگهی‌های ارزان‌تر سریع‌تر حذف می‌شوند)، نه افزایش واقعی قیمت.</div>
{svg_lines([idx_pp, idx_p, chain], xs, lo, hi, ('#2d7fb8', '#e08a1e', '#1f9d6b'))}
<div class="leg"><span><i class="dot" style="background:#2d7fb8"></i>میانه‌ی قیمت هر متر</span><span><i class="dot" style="background:#e08a1e"></i>میانه‌ی قیمت</span><span><i class="dot" style="background:#1f9d6b"></i>تغییر قیمت همان آگهی‌ها</span></div></div>''')
        slo = max(0, np.floor((min(v for _, v in surv) - 3) / 5) * 5)
        cards.append(f'''<div class="card"><h2>ماندگاری آگهی‌ها</h2><div class="sub2">از آگهی‌های موجود در {base:%m-%d} چند درصد هنوز در لیستند؟ (آگهی‌ای که دوباره پیدا شود «حذف‌شده» حساب نمی‌شود)</div>
{svg_lines([[v for _, v in surv]], [a for a, _ in surv], slo, 100, ('#2d7fb8',))}
<div class="sub2" style="margin-top:6px">حذف از لیست = فروش، اجاره رفتن، انصراف یا پایان اعتبار آگهی؛ دیوار علت را نمی‌گوید.</div></div>''')
        cards.append(f'''<div class="card"><h2>آگهی تازه در برابر حذف‌شده (در روز)</h2><div class="sub2">تعداد آگهی جدید و حذف‌شده در هر بازه، تقسیم بر تعداد روزهای آن بازه.</div>{svg_flows(flows)}
<div class="leg"><span><i class="dot" style="background:#2d7fb8"></i>آگهی تازه</span><span><i class="dot" style="background:#e08a1e"></i>حذف‌شده</span></div></div>''')
        cards.append(f'''<div class="card"><h2>رفتار فروشنده‌ها در قیمت‌گذاری</h2><div class="sub2">از {base:%m-%d} تا {last:%m-%d}، فقط روی آگهی‌هایی که دوباره دیده شده‌اند.</div>
<table><tr><th>شاخص</th><th>مقدار</th></tr>
<tr><td class="nm">آگهی‌هایی که قیمت را عوض کردند</td><td><b>{chg_share:.0f}٪</b></td></tr>
<tr><td class="nm">سهم افزایش از کل تغییرها</td><td><b>{up_share:.0f}٪</b></td></tr>
<tr><td class="nm">میانه‌ی افزایش قیمت</td><td><b>{sgn(med_up) if ups else '—'}</b></td></tr>
<tr><td class="nm">میانه‌ی کاهش قیمت</td><td><b>{sgn(med_dn) if dns else '—'}</b></td></tr>
<tr><td class="nm">آگهی‌های نردبان‌شده امروز</td><td><b>{K['ladder']:.0f}٪</b></td></tr></table></div>''')

        # ---- who leaves fast
        minn = max(30, int(0.015 * N))
        edges = [0] + [max(0.5, nice_round(b.pr.quantile(p), 0.5)) for p in (0.25, 0.5, 0.75)] + [1e9]
        edges = sorted(set(edges))
        labels = []
        for i in range(len(edges) - 1):
            labels.append(f"زیر {edges[1]:g} میلیارد" if i == 0 else (f"بالای {edges[i]:g}" if i == len(edges) - 2 else f"{edges[i]:g} تا {edges[i + 1]:g}"))
        seg_price = segments(b.assign(band=pd.cut(b.pr, edges, labels=labels, include_lowest=True)), "band", minn)
        seg_phase = segments(b, "district", minn)
        seg_lad = [("نردبان‌شده" if k == 1 else "بدون نردبان", v, n) for k, v, n in segments(b, "is_ladder", minn)]
        rel = b.ppsqm_rel.dropna()
        seg_rel = []
        if len(rel) >= 4 * minn:
            b["rel"] = pd.qcut(b.ppsqm_rel, 4, labels=["ارزان‌ترین چارک (نسبت به بازار)", "چارک 2", "چارک 3", "گران‌ترین چارک"])
            seg_rel = segments(b, "rel", minn)
        seg_nb = sorted(segments(b, "nb", max(minn, 60)), key=lambda t: -t[1])
        top_scale = max([v for s in (seg_price, seg_phase, seg_lad, seg_rel, seg_nb) for _, v, _ in s] + [10]) * 1.1

        def grp(title, rows):
            return f'<div class="grp">{title}</div>{bars_html(rows, top_scale)}' if rows else ""
        cards.append(f'''<div class="card full"><h2>کدام آگهی‌ها زودتر از لیست می‌روند؟ (درصد آگهی‌های {base:%m-%d} که تا {last:%m-%d} حذف شدند)</h2><div class="sub2">مقدار بالاتر = گردش سریع‌تر (قرمز)، پایین‌تر = ماندگارتر (سبز). میانگین کل: {overall_gone:.0f}٪. n = تعداد آگهی گروه.</div>
<div style="display:grid;grid-template-columns:1fr 1fr;gap:26px"><div>{grp('بر اساس قیمت', seg_price)}{grp('بر اساس فاز', seg_phase)}{grp('نردبان', seg_lad)}</div>
<div>{grp('قیمت هر متر نسبت به بازار همان روز', seg_rel)}{grp('بلوار / مجتمع', seg_nb)}</div></div>
<div class="sub2" style="margin-top:8px">آگهی‌های نردبان‌شده کمتر حذف می‌شوند؛ این بیشتر نشانه‌ی جدی‌تر بودن فروشنده است، نه سریع‌تر فروخته شدن.</div></div>''')

        # ---- dynamic takeaways
        net = (avg_new - avg_gone) / max(np.mean([cnt[d] for d in cw]), 1) * 100
        if abs(net) < 0.5:
            tk = ("بازار در تعادل است", f"حدود {avg_new:.0f} آگهی تازه و {avg_gone:.0f} حذف‌شده در روز؛ تعداد کل آگهی‌ها تقریباً ثابت مانده.")
        elif net > 0:
            tk = ("عرضه در حال افزایش است", f"روزانه حدود {avg_new:.0f} آگهی تازه در برابر {avg_gone:.0f} حذف‌شده؛ تعداد آگهی‌ها رو به رشد است.")
        else:
            tk = ("عرضه در حال کم شدن است", f"روزانه حدود {avg_gone:.0f} آگهی حذف در برابر {avg_new:.0f} آگهی تازه؛ لیست کوچک‌تر می‌شود.")
        takeaways.append(tk)
        takeaways.append(("روند قیمت درخواستی", f"همان آگهی‌ها در {span_days} روز {sgn(drift)} تغییر کرده‌اند (حدود {sgn(monthly)} در ماه)، در حالی که میانه‌ی بازار {sgn(d_med)} شده؛ تفاوت این دو بیشتر اثر ترکیب آگهی‌هاست."))
        if len(seg_price) >= 2:
            a_, z_ = seg_price[0], seg_price[-1]
            word = "زودتر" if a_[1] > z_[1] else "دیرتر"
            takeaways.append(("قیمت و سرعت گردش", f"{a_[1]:.0f}٪ آگهی‌های «{a_[0]}» حذف شدند در برابر {z_[1]:.0f}٪ برای «{z_[0]}»؛ آگهی‌های ارزان‌تر {word} از لیست می‌روند."))
        nbf = [t for t in seg_nb if t[2] >= max(minn, 80)]
        if len(nbf) >= 2:
            sl, fa = min(nbf, key=lambda t: t[1]), max(nbf, key=lambda t: t[1])
            takeaways.append(("کندترین و سریع‌ترین گردش", f"«{sl[0]}» با {sl[1]:.0f}٪ حذف کندترین و «{fa[0]}» با {fa[1]:.0f}٪ سریع‌ترین گردش را دارد (از میان محله‌های دارای آگهی کافی)."))
        if len(seg_phase) >= 2:
            sp = sorted(seg_phase, key=lambda t: t[1])
            takeaways.append(("مقایسه‌ی فازها", f"{sp[-1][0]}: {sp[-1][1]:.0f}٪ حذف، {sp[0][0]}: {sp[0][1]:.0f}٪ حذف؛ گردش بالاتر می‌تواند نشانه‌ی تقاضای بیشتر باشد (حذف همیشه به معنی فروش نیست)."))
        if len(seg_rel) == 4:
            takeaways.append(("قیمت نسبت به بازار", f"گران‌ترین چارک (نسبت به بازار) {seg_rel[-1][1]:.0f}٪ حذف شد و ارزان‌ترین چارک {seg_rel[0][1]:.0f}٪."))
        caption = [f"📊 تحلیل بازار آپارتمان {title_city} — {jalali_str(last)}",
                   f"• آگهی فعال: {K['n']:,} | میانه‌ی قیمت: {K['med']:.1f} میلیارد | هر متر: {K['pp']:.0f} میلیون",
                   f"• تغییر قیمت همان آگهی‌ها در {span_days} روز: {drift:+.1f}٪",
                   f"• {surv[-1][1]:.0f}٪ آگهی‌های {base:%m-%d} هنوز در لیستند",
                   f"• {tk[0]}"]
    else:
        # snapshot mode (not enough history yet)
        prices = (L.price.dropna() / 1e9).values
        cards.append(f'<div class="card"><h2>توزیع قیمت (میلیارد تومان)</h2>{svg_hist(prices)}</div>')
        edges = [0] + [max(0.5, nice_round(np.nanpercentile(prices, p), 0.5)) for p in (25, 50, 75)] + [1e9]
        rows = ""
        for i in range(len(edges) - 1):
            s = L[(L.price / 1e9 >= edges[i]) & (L.price / 1e9 < edges[i + 1])]
            lab = f"زیر {edges[1]:g}" if i == 0 else (f"بالای {edges[i]:g}" if i == len(edges) - 2 else f"{edges[i]:g} تا {edges[i + 1]:g}")
            rows += f'<tr><td class="nm">{lab}</td><td>{len(s) / max(L.price.notna().sum(), 1) * 100:.0f}٪</td><td>{s.area_sqm.median():.0f}</td><td>{s.price_per_sqm_million.median():.0f}</td></tr>'
        cards.append(f'<div class="card"><h2>بودجه‌ها</h2><table><tr><th>بودجه (میلیارد)</th><th>سهم آگهی‌ها</th><th>متراژ</th><th>قیمت هر متر</th></tr>{rows}</table></div>')
        takeaways.append(("داده‌ی روند هنوز کافی نیست", "برای نمودار روند، ماندگاری و سرعت گردش حداقل ۲ اسکرپ کامل با چند روز فاصله لازم است. با ادامه‌ی داده‌گیری این بخش‌ها خودکار اضافه می‌شوند."))
        caption = [f"📊 تحلیل بازار آپارتمان {title_city} — {jalali_str(last)}",
                   f"• آگهی فعال: {K['n']:,} | میانه‌ی قیمت: {K['med']:.1f} میلیارد | هر متر: {K['pp']:.0f} میلیون"]
        base = last

    # ---- neighborhood table (always)
    g = L.groupby("nb").agg(n=("token", "size"), med=("price", "median"), pp=("price_per_sqm_million", "median"),
                            npp=("price_per_sqm_million", "count"), area=("area_sqm", "median"))
    g = g[g.n >= max(25, int(0.006 * len(L)))]
    if has_hist:
        g = g.join(b.groupby("nb").gone.mean().rename("gone"))
    g = g.sort_values("n", ascending=False).head(16).sort_values("med")
    rows = ""
    for nb, r in g.iterrows():
        gone_td = ""
        if has_hist:
            gone_td = (f'<td><b style="color:{color(r.gone * 100, 8, 36)}">{r.gone * 100:.0f}%</b></td>'
                       if pd.notna(r.get("gone")) else "<td>—</td>")
        rows += (f'<tr><td class="nm">{html.escape(nb)}</td><td>{int(r.n)}</td><td>{r.med / 1e9:.1f}</td>'
                 f'<td>{(f"{r.pp:.0f}" if r.npp >= 10 else "—")}</td><td>{r.area:.0f}</td>{gone_td}</tr>')
    gone_th = f"<th>حذف‌شده تا {last:%m-%d}</th>" if has_hist else ""
    nb_cov = o[o.date == last].nb.notna().mean() * 100
    cards.append(f'''<div class="card full"><h2>نقشه‌ی محله‌ها: قیمت امروز{' + سرعت گردش' if has_hist else ''}</h2><div class="sub2">محله‌ها/بلوارهایی که در عنوان آگهی نامشان آمده (حدود {nb_cov:.0f}٪ آگهی‌ها). قیمت هر متر فقط با حداقل 10 آگهی دارای متراژ.</div>
<table><tr><th>محله / بلوار</th><th>آگهی</th><th>میانه‌ی قیمت (میلیارد)</th><th>قیمت هر متر (میلیون)</th><th>متراژ</th>{gone_th}</tr>{rows}</table></div>''')

    kp = "".join(f'<div class="k"><div class="v">{v}</div><div class="t">{t}</div><div class="u">{u}</div></div>' for v, t, u in kpis)
    tk_html = "".join(f'<div class="tk t{i % 6}"><b>{html.escape(t)}</b>{d}</div>' for i, (t, d) in enumerate(takeaways))
    period = (f"تحلیل {(last - base).days + 1} روزه‌ی آگهی‌های فروش دیوار · {base:%Y-%m-%d} تا {last:%Y-%m-%d} · {len(cw)} اسکرپ کامل" if has_hist
              else f"آگهی‌های فروش دیوار · {last:%Y-%m-%d} · {len(cw)} اسکرپ کامل")
    strip = lambda t: re.sub(r"<[^>]+>", "", str(t))
    rep = [caption[0], period, "", "🔢 شاخص‌ها"]
    for v, t, u in kpis:
        rep.append(f"• {strip(t)}: {strip(v)}" + (f" ({strip(u)})" if u else ""))
    rep += ["", "💡 نتیجه‌گیری‌ها"]
    for i, (t, d) in enumerate(takeaways, 1):
        rep.append(f"{i}) {strip(t)}: {strip(d)}")
    rep += ["", "⚠️ این تحلیل آماری آگهی‌هاست، نه توصیه‌ی مالی؛ «حذف از لیست» به معنی فروش نیست."]
    if channel:
        rep.append(channel)
    report_text = "\n".join(rep)
    skipped = [d for d in cnt.index if base <= d <= last and d not in complete]
    skip_txt = ("<br>روزهای با اسکرپ ناقص ({}) از محاسبه‌ی روند و حذف‌شدن کنار گذاشته شده‌اند.".format("، ".join(f"{d:%m-%d}" for d in skipped))) if skipped else ""
    ch = f'<div class="chan">{html.escape(channel)}</div>' if channel else ""
    doc = f'''<!doctype html><html lang="fa" dir="rtl"><head><meta charset="utf-8"><style>{CSS}</style></head><body><div class="wrap">
<h1>تصویر جامع بازار آپارتمان {html.escape(title_city)}</h1>
<div class="sub">{period} · {jalali_str(last)}{skip_txt}</div>
<div class="kpis">{kp}</div>
<div class="grid">{"".join(cards)}
<div class="card full"><h2>نتیجه‌گیری‌ها</h2><div class="take">{tk_html}</div></div></div>
<div class="foot">⚠ این تحلیل آماری آگهی‌هاست، نه توصیه‌ی مالی یا قیمت‌گذاری رسمی. «حذف از لیست» به معنی فروش نیست. قیمت‌ها «قیمت درخواستی» فروشنده‌اند. قیمت هر متر فقط برای آگهی‌هایی که متراژ را در عنوان نوشته‌اند و محله فقط برای آگهی‌هایی که نام آن را آورده‌اند محاسبه می‌شود. آگهی‌های «پکیج» و «امتیاز» حذف شده‌اند.{ch}</div>
</div></body></html>'''
    return doc, "\n".join(caption), report_text, last


def render_png(html_doc: str, out_png: Path) -> None:
    from playwright.sync_api import sync_playwright
    tmp_html = out_png.with_suffix(".html")
    tmp_html.write_text(html_doc, encoding="utf-8")
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page(viewport={"width": 1400, "height": 900}, device_scale_factor=1.5)
            page.goto(tmp_html.resolve().as_uri())
            page.wait_for_timeout(400)
            page.screenshot(path=str(out_png), full_page=True)
            browser.close()
    finally:
        tmp_html.unlink(missing_ok=True)


def main() -> int:
    setup_console()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--target", default="sadra")
    ap.add_argument("--city-title", help="Persian name shown in the title (default: target)")
    ap.add_argument("--date", help="as-of date YYYY-MM-DD (default: newest complete day)")
    ap.add_argument("--window", type=int, default=14, help="days of history to analyse")
    ap.add_argument("--channel", default="", help="e.g. @your_channel, printed in the footer")
    ap.add_argument("--history-dir", default=str(ROOT / "data" / "history"))
    ap.add_argument("--out-dir", default=str(ROOT / "outputs" / "infographics"))
    args = ap.parse_args()

    o, cnt, complete = load(Path(args.history_dir), args.target)
    if not complete:
        print("No complete scrape found yet; infographic skipped.")
        return 0
    as_of = pd.Timestamp(args.date) if args.date else complete[-1]
    if as_of not in cnt.index:
        print(f"No data for {as_of:%Y-%m-%d}")
        return 1
    complete = [d for d in complete if d <= as_of]
    city = args.city_title or {"sadra": "صدرا", "shiraz": "شیراز"}.get(args.target, args.target)
    doc, caption, report_text, last = build(o, cnt, complete, as_of, args.window, args.target, city, args.channel)

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    png = out_dir / f"market_{args.target}_{last:%Y-%m-%d}.png"
    render_png(doc, png)
    (out_dir / f"market_{args.target}_{last:%Y-%m-%d}.txt").write_text(caption, encoding="utf-8")
    (out_dir / f"market_{args.target}_{last:%Y-%m-%d}_report.txt").write_text(report_text, encoding="utf-8")
    shutil.copyfile(png, out_dir / f"latest_{args.target}.png")
    (out_dir / f"latest_{args.target}.txt").write_text(caption, encoding="utf-8")
    (out_dir / f"latest_{args.target}_report.txt").write_text(report_text, encoding="utf-8")
    (out_dir / f"latest_{args.target}.json").write_text(
        json.dumps({"date": f"{last:%Y-%m-%d}", "target": args.target}), encoding="utf-8")
    print(f"Saved -> {png}")
    print(caption)
    return 0


if __name__ == "__main__":
    sys.exit(main())
