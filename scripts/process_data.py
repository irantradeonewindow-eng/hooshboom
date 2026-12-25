#!/usr/bin/env python3
r"""
Process a raw capture JSON -> clean listings + ML features CSV + summary.
Never writes anything when the capture has 0 listings (exit code 2).

Usage:
  py scripts\process_data.py data\raw\capture_YYYY-MM-DD.json
  py scripts\process_data.py --latest
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from divar_sadra.analyzer import compute_summary
from divar_sadra.features import enrich_listings
from divar_sadra.parser import extract_all_from_capture, load_capture
from divar_sadra.utils import date_from_iso, ensure_dirs, setup_console

BASE_FIELDS = [
    "token", "target", "scraped_date", "url", "title", "price", "price_text",
    "district", "city", "is_ladder", "bottom", "sort_date", "image_count", "image_url",
]

ML_FIELDS = BASE_FIELDS + [
    "phase", "neighborhood_or_complex", "area_sqm", "terrace_sqm",
    "bedrooms", "floor", "construction_status", "price_per_sqm_million",
    "is_newly_built", "is_renovated", "is_shakhsi_saz", "is_maskan_mehr",
    "is_villaei", "has_sanad", "is_luxury", "is_takmil", "is_kham",
    "is_kam_vahed", "has_view", "is_southern", "is_furnished",
    "has_terrace", "is_non_apartment_ad", "area_missing", "bedrooms_missing",
]


def atomic_write(path: Path, text: str, encoding: str = "utf-8") -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding=encoding)
    os.replace(tmp, path)


def write_csv(path: Path, fields: list[str], rows: list[dict]) -> None:
    tmp = path.with_suffix(".csv.tmp")
    with tmp.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    os.replace(tmp, path)


def main() -> int:
    setup_console()
    ap = argparse.ArgumentParser()
    ap.add_argument("input", nargs="?", help="Path to raw capture JSON")
    ap.add_argument("--latest", action="store_true", help="Use newest capture_*.json in data/raw/")
    ap.add_argument("--date", help="Force output date (YYYY-MM-DD)")
    args = ap.parse_args()

    data_root = Path(os.environ.get("DATA_ROOT") or os.environ.get("HOOSHBOOM_DATA_ROOT") or ROOT); raw_dir = data_root / "data" / "raw"
    processed_dir = data_root / "data" / "processed"
    metrics_dir = data_root / "reports" / "metrics"
    ensure_dirs(processed_dir, metrics_dir)

    if args.input:
        input_path = Path(args.input)
    elif args.latest:
        # Only dated captures: a hand-made file such as divar_sadra_capture.json must not win.
        files = sorted(raw_dir.glob("capture_????-??-??.json"))
        if not files:
            print("No capture_YYYY-MM-DD.json files in data/raw/")
            return 1
        input_path = files[-1]
    else:
        print("Provide a file or use --latest")
        return 1

    print(f"Loading: {input_path}")
    capture = load_capture(input_path)
    date = args.date or date_from_iso(capture.get("collected_at"))

    listings = enrich_listings(extract_all_from_capture(capture))
    if not listings:
        print(f"ABORTED: {input_path.name} contains 0 listings. Nothing was written.")
        return 2
    for item in listings:
        item["scraped_date"] = date
    print(f"Extracted and enriched {len(listings)} unique listings (date {date})")

    clean_path = processed_dir / f"listings_{date}.json"
    atomic_write(clean_path, json.dumps(listings, ensure_ascii=False, indent=2))
    print(f"Saved -> {clean_path}")

    csv_path = processed_dir / f"listings_{date}.csv"
    write_csv(csv_path, BASE_FIELDS, listings)
    print(f"Saved -> {csv_path}")

    ml_csv_path = processed_dir / f"ml_features_{date}.csv"
    write_csv(ml_csv_path, ML_FIELDS, listings)
    print(f"Saved -> {ml_csv_path}")

    summary = compute_summary(listings)
    summary["date"] = date
    summary["source_file"] = input_path.name
    # complete=None for old captures without metadata (history builder then uses a heuristic)
    meta = capture.get("meta") or {}
    tmeta = meta.get("targets") or {}
    summary["complete"] = meta.get("complete")
    summary["complete_by_target"] = {k: v.get("complete") for k, v in tmeta.items()} or None
    summary["by_target"] = {}
    for it in listings:
        summary["by_target"][it["target"]] = summary["by_target"].get(it["target"], 0) + 1
    summary_path = metrics_dir / f"summary_{date}.json"
    atomic_write(summary_path, json.dumps(summary, ensure_ascii=False, indent=2))
    print(f"Saved -> {summary_path}")

    print("\n=== Summary ===")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())


