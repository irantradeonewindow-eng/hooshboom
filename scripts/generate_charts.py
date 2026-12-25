#!/usr/bin/env python3
r"""
Generate charts from processed listings. Safe on empty / sparse data.
Usage:
  py scripts\generate_charts.py data\processed\listings_YYYY-MM-DD.json
  py scripts\generate_charts.py --latest
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from divar_sadra.utils import ensure_dirs, setup_console

PALETTE = ["#3b82f6", "#10b981", "#f59e0b", "#ef4444", "#8b5cf6", "#14b8a6", "#f97316", "#64748b"]


def save(fig, path: Path) -> None:
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)
    print(f"Saved -> {path}")


def main() -> int:
    setup_console()
    ap = argparse.ArgumentParser()
    ap.add_argument("input", nargs="?", help="Processed listings JSON")
    ap.add_argument("--latest", action="store_true")
    args = ap.parse_args()

    data_root = Path(os.environ.get("DATA_ROOT") or os.environ.get("HOOSHBOOM_DATA_ROOT") or ROOT); processed_dir = data_root / "data" / "processed"
    figures_dir = data_root / "outputs" / "figures"
    ensure_dirs(figures_dir)

    if args.input:
        input_path = Path(args.input)
    elif args.latest:
        # newest NON-EMPTY file
        candidates = sorted(processed_dir.glob("listings_*.json"), reverse=True)
        input_path = next(
            (p for p in candidates if json.loads(p.read_text(encoding="utf-8"))), None
        )
        if input_path is None:
            print("No non-empty processed files found; no charts generated.")
            return 0
    else:
        print("Provide a file or use --latest")
        return 1

    listings = json.loads(input_path.read_text(encoding="utf-8"))
    date = input_path.stem.replace("listings_", "")
    if not listings:
        print(f"{input_path.name} is empty; skipping charts (existing charts untouched).")
        return 0

    valid = [p for p in listings if p.get("price")]
    prices_b = [p["price"] / 1e9 for p in valid]  # billion Toman
    print(f"Loaded {len(listings)} listings ({len(valid)} with valid price)")

    # 1. Price histogram
    if prices_b:
        fig, ax = plt.subplots(figsize=(10, 5))
        ax.hist(prices_b, bins=min(20, max(5, len(prices_b) // 3)),
                color="#3b82f6", edgecolor="white", alpha=0.85)
        ax.axvline(np.mean(prices_b), color="red", ls="--", label=f"Mean: {np.mean(prices_b):.1f}B")
        ax.axvline(np.median(prices_b), color="orange", ls="--", label=f"Median: {np.median(prices_b):.1f}B")
        ax.set_xlabel("Price (Billion Toman)")
        ax.set_ylabel("Number of Listings")
        ax.set_title(f"Price Distribution - Sadra ({date})")
        ax.legend()
        ax.grid(axis="y", alpha=0.3)
        save(fig, figures_dir / f"price_hist_{date}.png")
    else:
        print("No valid prices; skipping histogram.")

    # 2. District pie (drop zero slices; cycle colors)
    dist = Counter(p.get("district") or "Unknown" for p in listings)
    items = [(k, v) for k, v in dist.most_common() if v > 0]
    if items and sum(v for _, v in items) > 0:
        fig, ax = plt.subplots(figsize=(7, 6))
        ax.pie(
            [v for _, v in items],
            labels=[k for k, _ in items],
            autopct="%1.1f%%",
            colors=[PALETTE[i % len(PALETTE)] for i in range(len(items))],
            startangle=90,
        )
        ax.set_title(f"Listings by District ({date})")
        save(fig, figures_dir / f"district_pie_{date}.png")

    # 3. Ladder bar
    ladder = sum(1 for p in listings if p.get("is_ladder"))
    normal = len(listings) - ladder
    fig, ax = plt.subplots(figsize=(6, 5))
    bars = ax.bar(["Ladder", "Normal"], [ladder, normal], color=["#ef4444", "#64748b"])
    ax.set_ylabel("Count")
    ax.set_title(f"Ladder vs Normal ({date})")
    top = max(ladder, normal, 1)
    for bar, v in zip(bars, [ladder, normal]):
        ax.text(bar.get_x() + bar.get_width() / 2, v + top * 0.01, str(v), ha="center", fontweight="bold")
    save(fig, figures_dir / f"ladder_{date}.png")

    # 4. Price by district box (districts with >= 3 priced listings)
    groups: dict[str, list[float]] = {}
    for p in valid:
        groups.setdefault(p.get("district") or "Unknown", []).append(p["price"] / 1e9)
    groups = {k: v for k, v in groups.items() if len(v) >= 3}
    if groups:
        labels = list(groups)
        fig, ax = plt.subplots(figsize=(8, 5))
        try:
            bp = ax.boxplot(list(groups.values()), tick_labels=labels, patch_artist=True)
        except TypeError:  # matplotlib < 3.9
            bp = ax.boxplot(list(groups.values()), labels=labels, patch_artist=True)
        for i, patch in enumerate(bp["boxes"]):
            patch.set_facecolor(PALETTE[i % len(PALETTE)])
            patch.set_alpha(0.6)
        ax.set_ylabel("Price (Billion Toman)")
        ax.set_title(f"Price by District ({date})")
        ax.grid(axis="y", alpha=0.3)
        save(fig, figures_dir / f"price_by_district_{date}.png")

    print("Done.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

