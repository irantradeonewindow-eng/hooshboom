#!/usr/bin/env python3
r"""
Send the daily market infographic (photo + short caption) and the full text report to a
Telegram channel. Meant to run in GitHub Actions (outside Iran), but works anywhere.

Reads (made by generate_infographic.py):
  outputs/infographics/latest_<target>.png / .txt / _report.txt / .json
Env: TELEGRAM_BOT_TOKEN, TELEGRAM_CHANNEL_ID   (never put these in code)

Duplicate protection: the date of the last sent post is kept in
outputs/infographics/last_sent_<target>.txt; the same date is not sent twice unless --force.

Usage:
  python scripts/send_telegram.py                 # send
  python scripts/send_telegram.py --dry-run       # only show what would be sent
  python scripts/send_telegram.py --force         # send even if this date was already sent
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
DIR = ROOT / "outputs" / "infographics"


def split_text(text: str, limit: int = 4000) -> list[str]:
    parts, cur = [], ""
    for line in text.splitlines(keepends=True):
        if len(cur) + len(line) > limit and cur:
            parts.append(cur)
            cur = ""
        while len(line) > limit:
            parts.append(line[:limit])
            line = line[limit:]
        cur += line
    if cur:
        parts.append(cur)
    return parts or [text]


def tg(api: str, token: str, method: str, **kw) -> dict:
    r = requests.post(f"{api}/bot{token}/{method}", timeout=60, **kw)
    try:
        body = r.json()
    except ValueError:
        body = {"ok": False, "description": r.text[:200]}
    if not body.get("ok"):
        # never print the token: only the Telegram error text
        raise SystemExit(f"Telegram error in {method}: {body.get('description')}")
    return body


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--target", default="sadra")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--expect-date", help="exit 0 without sending unless the infographic is for this YYYY-MM-DD")
    ap.add_argument("--media", choices=["both", "photo", "document"], default="both",
                    help="photo = preview (Telegram shrinks it to ~1280px), document = original quality")
    ap.add_argument("--api-base", default=os.getenv("TELEGRAM_API_BASE", "https://api.telegram.org"))
    args = ap.parse_args()

    t = args.target
    png, cap_f, rep_f, meta_f = (DIR / f"latest_{t}.png", DIR / f"latest_{t}.txt",
                                 DIR / f"latest_{t}_report.txt", DIR / f"latest_{t}.json")
    missing = [p.name for p in (png, cap_f, rep_f, meta_f) if not p.exists()]
    if missing:
        print(f"Nothing to send, missing: {', '.join(missing)}")
        return 0
    date = json.loads(meta_f.read_text(encoding="utf-8")).get("date", "")
    if args.expect_date and date != args.expect_date:
        print(f"::warning::infographic date {date} != expected {args.expect_date}; nothing sent "
              f"(newest processed day is probably not a complete scrape).")
        return 0
    marker = DIR / f"last_sent_{t}.txt"
    if not args.force and marker.exists() and marker.read_text(encoding="utf-8").strip() == date:
        print(f"{date} was already sent; skipping (use --force to resend).")
        return 0

    caption = cap_f.read_text(encoding="utf-8").strip()[:1024]
    report = rep_f.read_text(encoding="utf-8").strip()
    if args.dry_run:
        print(f"[dry-run] photo: {png.name} ({png.stat().st_size // 1024} KB)\n--- caption ---\n{caption}\n--- text report ({len(report)} chars) ---\n{report}")
        return 0

    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat = os.getenv("TELEGRAM_CHANNEL_ID", "").strip()
    if not token or not chat:
        print("TELEGRAM_BOT_TOKEN / TELEGRAM_CHANNEL_ID are not set (GitHub Secrets).")
        return 1

    if args.media in ("both", "photo"):
        with png.open("rb") as f:
            tg(args.api_base, token, "sendPhoto", data={"chat_id": chat, "caption": caption},
               files={"photo": (png.name, f, "image/png")})
        print("Photo sent.")
    if args.media in ("both", "document"):
        doc_caption = "🔍 نسخه‌ی با کیفیت کامل (برای بزرگ‌نمایی)" if args.media == "both" else caption
        with png.open("rb") as f:
            tg(args.api_base, token, "sendDocument", data={"chat_id": chat, "caption": doc_caption},
               files={"document": (f"market_{t}_{date}.png", f, "image/png")})
        print("Full-quality file sent.")
    for chunk in split_text(report):
        tg(args.api_base, token, "sendMessage",
           data={"chat_id": chat, "text": chunk, "disable_web_page_preview": "true"})
    print("Text report sent.")
    marker.write_text(date, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
