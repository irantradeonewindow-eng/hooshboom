r"""
Daily pipeline:
  1. (optional) --scrape      live scrape -> data/raw/capture_<date>.json
  2. process_data             clean + ML features
  3. build_history            merge into the historical panel / master tables
  4. generate_charts + generate_report
"""
import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA_ROOT = Path(
    os.environ.get(
        "HOOSHBOOM_DATA_ROOT",
        "/tmp/hooshboom" if os.environ.get("AWS_LAMBDA_FUNCTION_NAME") else str(ROOT),
    )
)
sys.path.insert(0, str(ROOT / "src"))

from divar_sadra.utils import date_from_iso, setup_console, today_str


def run(cmd: list[str], check: bool = True) -> int:
    print(f"\n>>> {' '.join(cmd)}", flush=True)
    env = os.environ.copy()
    env["HOOSHBOOM_DATA_ROOT"] = str(DATA_ROOT)
    rc = subprocess.run(cmd, cwd=ROOT, env=env).returncode
    if rc != 0 and check:
        sys.exit(rc)
    return rc


def main() -> None:
    setup_console()
    ap = argparse.ArgumentParser()
    ap.add_argument("--scrape", action="store_true")
    ap.add_argument("--cdp", help="attach to a running Chrome, e.g. http://localhost:9222")
    ap.add_argument("--max-scrolls", type=int, default=40)
    ap.add_argument("--from-capture", help="Copy a capture JSON into data/raw/ then process")
    ap.add_argument("--latest", action="store_true", help="Process newest capture already in data/raw/")
    ap.add_argument("--skip-charts", action="store_true")
    ap.add_argument("--skip-report", action="store_true")
    args = ap.parse_args()

    raw_dir = DATA_ROOT / "data" / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    py = sys.executable

    if args.scrape:
        rc = run(
            [py, "scripts/scrape_divar.py", "--max-scrolls", str(args.max_scrolls)]
            + (["--cdp", args.cdp] if args.cdp else []),
            check=False,
        )
        if rc == 2:
            print("Scrape produced no usable data - pipeline stopped, nothing was overwritten.")
            sys.exit(2)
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
        return

    run([py, "scripts/build_history.py"])
    if not args.skip_charts:
        run([py, "scripts/generate_charts.py"])
    if not args.skip_report:
        run([py, "scripts/generate_report.py"])


if __name__ == "__main__":
    main()