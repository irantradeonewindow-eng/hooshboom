"""Parse Divar list responses and extract structured listings."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any


def parse_price(text: str | None) -> int | None:
    """Extract integer price from Persian price string."""
    if not text:
        return None
    cleaned = re.sub(r"[^\d]", "", text)
    if not cleaned:
        return None
    try:
        value = int(cleaned)
        # Filter extreme outliers
        if value < 200_000_000 or value > 80_000_000_000:
            return None
        return value
    except ValueError:
        return None


def extract_listings_from_response(response: dict[str, Any], target: str = "sadra") -> list[dict]:
    """Extract POST_ROW items from one API response page."""
    posts = []
    for widget in response.get("list_widgets", []):
        if widget.get("widget_type") != "POST_ROW":
            continue
        data = widget.get("data", {})
        token = data.get("token")
        if not token:
            continue

        web_info = (
            data.get("action", {})
            .get("payload", {})
            .get("web_info", {})
        )

        info = (
            widget.get("action_log", {})
            .get("server_side_info", {})
            .get("info", {})
        )
        # NOTE: sort_date is the last "bump" (ladder/renew) time, NOT the original
        # publish date. Useful as a freshness feature.
        sort_date = info.get("sort_date") or ""

        price_text = data.get("middle_description_text") or ""
        price = parse_price(price_text)

        posts.append(
            {
                "token": token,
                "url": f"https://divar.ir/v/{token}",
                "title": data.get("title") or "",
                "price_text": price_text,
                "price": price,
                "district": web_info.get("district_persian") or "",
                "city": web_info.get("city_persian") or "",
                "bottom": data.get("bottom_description_text") or "",
                "is_ladder": bool(data.get("red_text")),
                "image_count": data.get("image_count") or 0,
                "image_url": data.get("image_url") or "",
                "sort_date": sort_date,
                "target": target,
            }
        )
    return posts


def extract_all_from_capture(capture: dict[str, Any]) -> list[dict]:
    """Extract unique listings from a full capture file (multiple pages)."""
    seen: set[str] = set()
    all_posts: list[dict] = []

    for response in capture.get("responses", []):
        target = response.get("_target") or capture.get("default_target") or "sadra"
        for post in extract_listings_from_response(response, target):
            if post["token"] in seen:
                continue
            seen.add(post["token"])
            all_posts.append(post)

    return all_posts


def load_capture(path: str | Path) -> dict[str, Any]:
    path = Path(path)
    with path.open(encoding="utf-8") as f:
        return json.load(f)


def save_json(data: Any, path: str | Path) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
