"""Basic analytics and summary statistics."""

from __future__ import annotations

from collections import Counter
from typing import Any
import statistics


def compute_summary(listings: list[dict]) -> dict[str, Any]:
    valid = [p for p in listings if p.get("price")]
    prices = [p["price"] for p in valid]

    by_district = dict(Counter(p.get("district") or "نامشخص" for p in listings))
    ladder_count = sum(1 for p in listings if p.get("is_ladder"))

    summary = {
        "total_listings": len(listings),
        "valid_price_count": len(valid),
        "ladder_count": ladder_count,
        "ladder_percent": round(ladder_count / len(listings) * 100, 1) if listings else 0,
        "by_district": by_district,
    }

    if prices:
        summary.update(
            {
                "min_price": min(prices),
                "max_price": max(prices),
                "mean_price": int(statistics.mean(prices)),
                "median_price": int(statistics.median(prices)),
            }
        )
    else:
        summary.update(
            {
                "min_price": None,
                "max_price": None,
                "mean_price": None,
                "median_price": None,
            }
        )

    return summary


def price_per_sqm(price: int | None, area: float | None) -> int | None:
    if not price or not area or area <= 0:
        return None
    return int(price / area)
