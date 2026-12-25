#!/usr/bin/env python3
"""
Generate a daily Markdown report.
Usage:
  python scripts/generate_report.py --latest
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from divar_sadra.utils import ensure_dirs, setup_console


def fmt_price(n: int | None) -> str:
    if n is None:
        return "—"
    return f"{n:,} تومان"


def main():
    setup_console()
    parser = argparse.ArgumentParser()
    parser.add_argument("--latest", action="store_true")
    parser.add_argument("--date")
    args = parser.parse_args()

    data_root = Path(os.environ.get("DATA_ROOT") or os.environ.get("HOOSHBOOM_DATA_ROOT") or ROOT); metrics_dir = data_root / "reports" / "metrics"
    reports_dir = data_root / "outputs" / "reports"
    figures_dir = data_root / "outputs" / "figures"
    ensure_dirs(reports_dir)

    files = sorted(metrics_dir.glob("summary_*.json"))
    if not files:
        print("No summary files found. Run process_data.py first.")
        sys.exit(1)

    if args.date:
        summary_path = metrics_dir / f"summary_{args.date}.json"
    else:
        summary_path = files[-1]

    with summary_path.open(encoding="utf-8") as f:
        s = json.load(f)

    date = s.get("date", summary_path.stem.replace("summary_", ""))

    md = f"""# گزارش بازار آپارتمان صدرا – {date}

## خلاصه آماری

| شاخص | مقدار |
|------|--------|
| تعداد کل آگهی‌ها | **{s['total_listings']}** |
| آگهی با قیمت معتبر | **{s['valid_price_count']}** |
| حداقل قیمت | {fmt_price(s.get('min_price'))} |
| حداکثر قیمت | {fmt_price(s.get('max_price'))} |
| میانگین قیمت | **{fmt_price(s.get('mean_price'))}** |
| میانه قیمت | **{fmt_price(s.get('median_price'))}** |
| تعداد نردبان‌شده | {s['ladder_count']} ({s['ladder_percent']}٪) |

## توزیع محله

| محله | تعداد |
|------|-------|
"""
    for dist, cnt in s.get("by_district", {}).items():
        md += f"| {dist} | {cnt} |\n"

    md += f"""
## نمودارها

- [توزیع قیمت](../figures/price_hist_{date}.png)
- [سهم محله‌ها](../figures/district_pie_{date}.png)
- [نردبان vs عادی](../figures/ladder_{date}.png)
- [مقایسه قیمت فازها](../figures/price_by_district_{date}.png)

---
*تولید خودکار توسط divar-sadra-apartment-tracker*
"""

    out_path = reports_dir / f"report_{date}.md"
    out_path.write_text(md, encoding="utf-8")
    print(f"Report saved → {out_path}")
    print(md)


if __name__ == "__main__":
    main()

