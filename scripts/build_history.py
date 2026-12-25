#!/usr/bin/env python3
from __future__ import annotations
import argparse, os, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA_ROOT = Path(os.environ.get("DATA_ROOT") or os.environ.get("HOOSHBOOM_DATA_ROOT") or ROOT)
sys.path.insert(0, str(ROOT / "src"))

from divar_sadra.history import build_history
from divar_sadra.utils import setup_console

def main() -> int:
    setup_console()
    ap = argparse.ArgumentParser()
    ap.add_argument("--min-listings", type=int, default=10)
    ap.add_argument("--horizon", type=int, default=7)
    ap.add_argument("--daily-inflation", type=float, default=None)
    args = ap.parse_args()

    res = build_history(
        DATA_ROOT / "data" / "processed",
        DATA_ROOT / "reports" / "metrics",
        DATA_ROOT / "data" / "history",
        min_listings=args.min_listings,
        horizon_days=args.horizon,
        daily_inflation=args.daily_inflation,
    )
    days, master, latest = res["day_log"], res["master"], res["latest"]
    print(days.to_string(index=False))
    print(f"\nlistings_master: {len(master)} tokens | status counts: {master['status'].value_counts().to_dict()}")
    print(f"latest_snapshot: {len(latest)} active listings")
    print("Saved -> data/history/")
    return 0

if __name__ == "__main__":
    sys.exit(main())
