#!/usr/bin/env python3
r"""
Daily pipeline:
  1. (optional) --scrape      live scrape -> data/raw/capture_<date>.json
  2. process_data             clean + ML features
  3. build_history            merge into the historical panel / master tables
  4. generate_charts + generate_report

Usage (PowerShell 5.1):
  py scripts\run_daily.py --scrape
  py scripts\run_daily.py --latest
  py scripts\run_daily.py --from-capture path\to\capture.json
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from divar_sadra.utils import date_from_iso, setup_console, today_str


def run(cmd: list[str], check: bool = True) -> int:
    print(f"\n>>> {' '.join(cmd)}", flush=True)
    rc = subprocess.run(cmd, cwd=ROOT).returncode
    if rc != 0 and check:
        sys.exit(rc)
    return rc


def main() -> None:
    setup_console()
    ap = argparse.ArgumentParser()
    ap.add_argument("--scrape", action="store_true", help="run the live scraper first")
    ap.add_argument("--targets-file", default="config/targets.json")
    ap.add_argument("--cdp", help="attach to a running Chrome, e.g. http://localhost:9222")
    ap.add_argument("--max-scrolls", type=int, default=40)
    ap.add_argument("--from-capture", help="Copy a capture JSON into data/raw/ then process")
    ap.add_argument("--latest", action="store_true", help="Process newest capture already in data/raw/")
    ap.add_argument("--skip-charts", action="store_true")
    ap.add_argument("--skip-report", action="store_true")
    ap.add_argument("--skip-history", action="store_true")
    args = ap.parse_args()

    raw_dir = ROOT / "data" / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    py = sys.executable

    if args.scrape:
        rc = run([py, "scripts/scrape_list.py", "--targets-file", args.targets_file,
                  "--max-scrolls", str(args.max_scrolls)]
                 + (["--cdp", args.cdp] if args.cdp else []), check=False)
        if rc == 2:
            print("Scrape produced no usable data - pipeline stopped, nothing was overwritten.")
            sys.exit(2)
        # rc == 3: kept the better existing capture, still fine to (re)process it
        run([py, "scripts/process_data.py", "--latest"])
    elif args.from_capture:
        src = Path(args.from_capture)
        if not src.exists():
            print(f"File not found: {src}")
            sys.exit(1)
        dest_name = src.name if src.name.startswith("capture_") else f"capture_{today_str()}.json"
        dest = raw_dir / dest_name
        if src.resolve() != dest.resolve():
            shutil.copy(src, dest)
        print(f"Using {dest}")
        run([py, "scripts/process_data.py", str(dest)])
    elif args.latest:
        run([py, "scripts/process_data.py", "--latest"])
    else:
        print("Use --scrape, --from-capture <file> or --latest")
        sys.exit(1)

    if not args.skip_history:
        run([py, "scripts/build_history.py"])
    if not args.skip_charts:
        run([py, "scripts/generate_charts.py", "--latest"])
    if not args.skip_report:
        run([py, "scripts/generate_report.py", "--latest"])

    if not getattr(args, "skip_report", False):
        _notify_latest_report()
    print("\nDaily pipeline finished.")


# --- Hooshboom Telegram Notification ---
def _notify_latest_report() -> None:
    import os
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    reports_dir = root / "outputs" / "reports"
    reports = sorted(reports_dir.glob("report_*.md"))
    if not reports:
        print("No report_*.md found in outputs/reports; skipping Telegram notify.")
        return

    latest = reports[-1]
    content = latest.read_text(encoding="utf-8").strip()
    if not content:
        print(f"Report {latest.name} is empty; skipping Telegram notify.")
        return

    if not os.getenv("TELEGRAM_BOT_TOKEN") or not os.getenv("TELEGRAM_CHANNEL_ID"):
        print("TELEGRAM_BOT_TOKEN or TELEGRAM_CHANNEL_ID not set; skipping Telegram notify.")
        return

    sys.path.insert(0, str(root / "src"))
    from divar_sadra.notifier import send_telegram_report

    send_telegram_report(f"📊 {latest.stem}\n\n{content}")
    print(f"Sent Telegram report: {latest.name}")


if __name__ == "__main__":
    main()
