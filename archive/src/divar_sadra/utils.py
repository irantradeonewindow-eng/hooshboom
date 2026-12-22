"""Shared helpers."""

from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

# Iran abolished DST in 2022, so a fixed UTC+03:30 offset is correct and avoids
# needing the `tzdata` package on Windows.
TEHRAN = timezone(timedelta(hours=3, minutes=30))


def setup_console() -> None:
    """Make stdout/stderr UTF-8 safe (Windows PowerShell 5.1 uses a legacy codepage)."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except Exception:
            pass


def today_str() -> str:
    """Today's date in Tehran time (YYYY-MM-DD)."""
    return datetime.now(TEHRAN).strftime("%Y-%m-%d")


def date_from_iso(iso: str | None) -> str:
    """Convert an ISO timestamp (UTC, maybe ending in Z) to a Tehran YYYY-MM-DD string."""
    if not iso:
        return today_str()
    dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(TEHRAN).strftime("%Y-%m-%d")


def ensure_dirs(*paths: str | Path) -> None:
    for p in paths:
        Path(p).mkdir(parents=True, exist_ok=True)


def project_root() -> Path:
    """Return project root (two levels up from this file)."""
    return Path(__file__).resolve().parents[2]
