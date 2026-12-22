#!/usr/bin/env python3
r"""
Merge all daily snapshots into data/history/*.csv (idempotent: safe to re-run any time).

Usage:
  py scripts\build_history.py
  py scripts\build_history.py --horizon 14 --daily-inflation 0.0007
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from divar_sadra.history import build_history
from divar_sadra.utils import setup_console


def main() -> int:
    setup_console()
    ap = argparse.ArgumentParser()
    ap.add_argument("--min-listings", type=int, default=10, help="days with fewer rows are 'failed'")
    ap.add_argument("--horizon", type=int, default=7, help="label: removed within N days")
    ap.add_argument("--daily-inflation", type=float, default=None,
                    help="fixed daily inflation (e.g. 0.0007 = 0.07%%/day) instead of the median index")
    args = ap.parse_args()

    res = build_history(
        ROOT / "data" / "processed",
        ROOT / "reports" / "metrics",
        ROOT / "data" / "history",
        min_listings=args.min_listings,
        horizon_days=args.horizon,
        daily_inflation=args.daily_inflation,
    )
    days, master, latest = res["day_log"], res["master"], res["latest"]
    print(days.to_string(index=False))
    print(f"\nlistings_master: {len(master)} tokens | status counts: "
          f"{master['status'].value_counts().to_dict()}")
    print(f"latest_snapshot: {len(latest)} active listings")
    print("Saved -> data/history/")
    return 0


if __name__ == "__main__":
    sys.exit(main())
