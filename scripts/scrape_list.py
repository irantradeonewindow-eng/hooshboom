#!/usr/bin/env python3
"""
Scrape Divar listing pages for one city/category.

Strategy (layered, in one browser session):
  A. Network: capture the JSON responses of the list API (body contains "list_widgets").
     Service workers are BLOCKED, because requests made through a service worker are
     often invisible to Playwright's page/context "response" events.
  B. DOM: read every <a href=".../v/<slug>/<token>"> card while scrolling. This covers
     page 1 (server-side rendered, never fetched via XHR) and acts as a fallback.
  C. Results are merged by token (network data is richer and wins).

Safety:
  - Nothing is written if fewer than --min-listings were found (exit code 2).
  - A smaller re-scrape never overwrites a better capture of the same day (exit code 3);
    it is parked in data/archive instead.
  - Any existing file is backed up to data/archive before being replaced.
  - Atomic write (tmp file + os.replace).
  - On failure, a screenshot + HTML + list of seen XHR URLs go to data/debug/.

Usage (PowerShell 5.1):
  py scripts\\scrape_list.py --url https://divar.ir/s/sadra/buy-apartment --max-scrolls 40
  py scripts\\scrape_list.py --headed      # watch the browser
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from divar_sadra.parser import extract_all_from_capture  # noqa: E402
from divar_sadra.utils import date_from_iso, ensure_dirs, setup_console  # noqa: E402

DEFAULT_URL = "https://divar.ir/s/sadra/buy-apartment"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)

# Collect listing cards. The token is the LAST path segment of /v/<slug>/<token>.
JS_CARDS = r"""
() => {
  const out = [];
  for (const a of document.querySelectorAll('a[href*="/v/"]')) {
    const href = a.getAttribute('href') || '';
    const path = href.split('?')[0].split('#')[0].replace(/\/+$/, '');
    const token = path.split('/').pop() || '';
    if (!/^[A-Za-z0-9_-]{6,16}$/.test(token)) continue;
    const lines = (a.innerText || '').split('\n').map(s => s.trim()).filter(Boolean);
    out.push({ token, lines });
  }
  return out;
}
"""

# Scroll the LAST card into view and also every scrollable ancestor (the list may live in an
# inner container, where window.scrollTo does nothing). Triggers IntersectionObserver loaders.
JS_SCROLL = r"""
() => {
  const cards = document.querySelectorAll('a[href*="/v/"]');
  const moved = [];
  const last = cards[cards.length - 1];
  if (last) {
    last.scrollIntoView({ block: 'end' });
    let el = last.parentElement;
    while (el && el !== document.body) {
      const st = getComputedStyle(el);
      if (/(auto|scroll)/.test(st.overflowY) && el.scrollHeight > el.clientHeight + 5) {
        el.scrollTop = el.scrollHeight;
        moved.push(el.tagName + '.' + String(el.className || '').slice(0, 25));
      }
      el = el.parentElement;
    }
  }
  window.scrollTo(0, document.documentElement.scrollHeight);
  return { cards: cards.length, moved, h: document.documentElement.scrollHeight, y: Math.round(window.scrollY) };
}
"""

BLOCK_MARKERS = ("captcha", "access denied", "forbidden", "cloudflare", "arvan")


def is_extra_layer(batch: dict[str, Any]) -> bool:
    """In a normal page of the filtered list the pagination data has NO `layer_id`.
    When the list is exhausted Divar appends an extra layer ("similar results"), whose pages
    carry a `layer_id` (and layer_page restarts at 1). Note: layer_page == page number in
    the normal list, so it must NOT be used for this."""
    data = (batch.get("pagination") or {}).get("data") or {}
    return data.get("layer_id") not in (None, "", 0)


def log(msg: str) -> None:
    print(msg, flush=True)


def dom_card_to_widget(token: str, lines: list[str]) -> dict[str, Any]:
    """Turn the visible text lines of a card into a POST_ROW-shaped widget."""
    title = lines[0] if lines else ""
    price_line = next((l for l in lines[1:] if "تومان" in l or "توافقی" in l), "")
    ladder = any("نردبان" in l for l in lines)
    rest = [l for l in lines[1:] if l != price_line and "نردبان" not in l]
    bottom = " | ".join(rest)

    district = ""
    for l in rest:
        m = re.search(r"(?:^|\s)در\s+(.+)$", l)
        if m:
            district = m.group(1).strip()
            break

    return {
        "widget_type": "POST_ROW",
        "data": {
            "token": token,
            "title": title,
            "middle_description_text": price_line,
            "bottom_description_text": bottom,
            "red_text": "نردبان شده" if ladder else None,
            "image_url": "",
            "image_count": 0,
            "action": {"payload": {"web_info": {"district_persian": district, "city_persian": ""}}},
        },
    }


def tokens_of(responses: list[dict[str, Any]]) -> set[str]:
    out: set[str] = set()
    for r in responses:
        for w in r.get("list_widgets", []):
            if w.get("widget_type") == "POST_ROW":
                t = (w.get("data") or {}).get("token")
                if t:
                    out.add(t)
    return out


def scrape_divar(
    url: str,
    max_scrolls: int,
    wait_ms: int,
    headless: bool,
    debug_dir: Path,
    cdp: str | None = None,
    stop_at: int | None = None,
) -> dict[str, Any]:
    from playwright.sync_api import TimeoutError as PWTimeout
    from playwright.sync_api import sync_playwright

    xhr_batches: list[dict[str, Any]] = []
    pending: list[Any] = []          # response objects, read later in the main loop
    xhr_urls: Counter[str] = Counter()
    dom_cards: dict[str, dict[str, Any]] = {}
    stats = {"xhr_seen": 0, "body_errors": 0, "nav_status": None, "last_error": ""}
    complete = False
    capped = False
    stop_reason = "max_scrolls"
    layer_done = {"v": False}      # True once the filtered list (layer 1) is exhausted
    responses: list[dict[str, Any]] = []
    dom_only: list[dict[str, Any]] = []
    n_unique = 0

    with sync_playwright() as p:
        if cdp:
            # Attach to YOUR real Chrome (real profile/cookies, far less bot-like).
            browser = p.chromium.connect_over_cdp(cdp)
            context = browser.contexts[0] if browser.contexts else browser.new_context()
        else:
            browser = p.chromium.launch(
                headless=headless,
                args=["--disable-blink-features=AutomationControlled"],
            )
            context = browser.new_context(
                locale="fa-IR",
                timezone_id="Asia/Tehran",
                user_agent=USER_AGENT,
                viewport={"width": 1366, "height": 900},
                service_workers="block",   # make every request visible to Playwright
            )
        page = context.new_page()

        def on_response(resp) -> None:  # keep it tiny; never block here
            try:
                if resp.request.resource_type in ("xhr", "fetch"):
                    stats["xhr_seen"] += 1
                    xhr_urls[f"{resp.request.method} {resp.url.split('?')[0]} [{resp.status}]"] += 1
                    if resp.status == 200:
                        pending.append(resp)
            except Exception as exc:  # noqa: BLE001
                stats["last_error"] = repr(exc)

        context.on("response", on_response)

        def drain() -> None:
            while pending:
                resp = pending.pop(0)
                try:
                    body = resp.body()
                    if b"list_widgets" not in body:
                        continue
                    data = json.loads(body.decode("utf-8"))
                    if isinstance(data, dict) and data.get("list_widgets"):
                        if is_extra_layer(data):
                            layer_done["v"] = True      # extras, not part of this list: drop
                        else:
                            xhr_batches.append(data)
                except Exception as exc:  # noqa: BLE001
                    stats["body_errors"] += 1
                    stats["last_error"] = repr(exc)

        def read_dom() -> None:
            if layer_done["v"]:
                return                      # later cards belong to the 'similar results' layer
            try:
                cards = page.evaluate(JS_CARDS)
            except Exception as exc:  # noqa: BLE001
                stats["last_error"] = repr(exc)
                return
            for c in cards:
                tok = c.get("token")
                if tok and tok not in dom_cards:
                    dom_cards[tok] = dom_card_to_widget(tok, c.get("lines") or [])

        log(f"Opening {url} ...")
        try:
            nav = page.goto(url, wait_until="domcontentloaded", timeout=90_000)
            stats["nav_status"] = nav.status if nav else None
        except PWTimeout:
            log("WARNING: navigation timed out (continuing with what loaded).")
        try:
            # Wait for the first listing card instead of 'networkidle' (analytics never idle).
            page.wait_for_selector('a[href*="/v/"]', timeout=30_000)
        except PWTimeout:
            log("WARNING: no listing card appeared within 30s.")
        page.wait_for_timeout(2_000)

        no_change = 0
        prev_total = 0
        cur_wait = wait_ms
        for step in range(1, max_scrolls + 1):
            drain()
            read_dom()
            total = len(tokens_of(xhr_batches) | set(dom_cards))

            last_page = xhr_batches[-1].get("pagination") if xhr_batches else None
            if last_page is not None and last_page.get("has_next_page") is False:
                complete = True
            if layer_done["v"]:
                complete = True

            log(
                f"Scroll {step}/{max_scrolls} -> unique: {total} "
                f"(xhr batches: {len(xhr_batches)}, dom cards: {len(dom_cards)}, "
                f"xhr seen: {stats['xhr_seen']})"
            )
            if complete:
                log("Reached the end of the list (no next page / extra-results layer started).")
                stop_reason = "end"
                break
            if stop_at and total >= stop_at:
                capped = True
                stop_reason = "capped"
                log(f"Band reached {total} listings (>= {stop_at}): too big, it will be split.")
                break

            if total == prev_total:
                no_change += 1
                cur_wait = min(cur_wait * 2, 10_000)      # be more patient after each stall
            else:
                no_change, cur_wait = 0, wait_ms
            prev_total = total
            if no_change >= 6:
                stop_reason = "stalled"
                log("No new listings for 6 scrolls (with growing waits); stopping - list NOT complete.")
                break

            # Some list pages show a "more" button instead of auto-loading.
            try:
                btn = page.get_by_role("button", name=re.compile("بیشتر"))
                if btn.count():
                    btn.first.click(timeout=1_500)
            except Exception:  # noqa: BLE001
                pass

            try:
                info = page.evaluate(JS_SCROLL)
                log(f"   scroll info: {info}")
            except Exception as exc:  # noqa: BLE001
                stats["last_error"] = repr(exc)
            page.wait_for_timeout(cur_wait)
            page.mouse.move(683, 500)            # real wheel events need the cursor over the page
            page.mouse.wheel(0, -300)
            page.wait_for_timeout(300)
            page.mouse.wheel(0, 1500)
            page.keyboard.press("End")
            page.wait_for_timeout(max(300, wait_ms // 2))

        page.wait_for_timeout(1_000)
        drain()
        read_dom()

        page_title = ""
        body_text = ""
        try:
            page_title = page.title()
            body_text = (page.inner_text("body") or "")[:2000].lower()
        except Exception:  # noqa: BLE001
            pass

        blocked = stats["nav_status"] in (403, 429) or any(m in body_text for m in BLOCK_MARKERS)
        # A tiny list is fully server-rendered (no XHR). If the page loaded fine and shows
        # less than one page of cards, that IS the whole list.
        if (not complete and not capped and not xhr_batches and len(dom_cards) < 20
                and stats["nav_status"] == 200 and not blocked):
            complete = True

        # Merge: network batches first (richer), then DOM-only tokens.
        net_tokens = tokens_of(xhr_batches)
        dom_only = [w for t, w in dom_cards.items() if t not in net_tokens]
        responses = list(xhr_batches)
        if dom_only:
            responses.append({"list_widgets": dom_only, "_source": "dom"})

        n_unique = len(extract_all_from_capture({"responses": responses}))
        if n_unique == 0 or (not complete and n_unique < 30):
            ensure_dirs(debug_dir)
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            try:
                page.screenshot(path=str(debug_dir / f"fail_{stamp}.png"), full_page=False)
                (debug_dir / f"fail_{stamp}.html").write_text(page.content(), encoding="utf-8")
            except Exception:  # noqa: BLE001
                pass
            (debug_dir / f"fail_{stamp}_xhr.txt").write_text(
                "\n".join(f"{n:4d}  {u}" for u, n in xhr_urls.most_common()), encoding="utf-8"
            )
            log(f"DIAG: final url={page.url!r} title={page_title!r} nav_status={stats['nav_status']}")
            if stats["nav_status"] in (403, 429) or any(m in body_text for m in BLOCK_MARKERS):
                log("DIAG: the site seems to block this IP (common for foreign/datacenter IPs "
                    "such as GitHub-hosted runners). Run from an Iranian residential IP.")
            log(f"DIAG: debug files saved in {debug_dir}")

        if cdp:
            page.close()               # leave the user's Chrome running
        else:
            context.close()
            browser.close()

    log("Top XHR endpoints seen:")
    for u, n in xhr_urls.most_common(8):
        log(f"  {n:4d}  {u}")
    if stats["last_error"]:
        log(f"Last internal error: {stats['last_error']}")

    return {
        "responses": responses,
        "n_unique": n_unique,
        "meta": {
            "complete": complete,
            "capped": capped,
            "stop_reason": stop_reason,
            "xhr_batches": len(xhr_batches),
            "dom_cards": len(dom_cards),
            "dom_only": len(dom_only),
            "max_scrolls": max_scrolls,
        },
    }


PRICE_MIN, PRICE_MAX = 1, 10**12          # Toman
MAX_SPLIT_DEPTH = 10
PLAN_PATH = ROOT / "config" / "split_plan.json"


def with_price(url: str, lo: int | None, hi: int | None) -> str:
    """Add/replace the ?price=lo-hi filter (Toman), keeping other query params."""
    if lo is None and hi is None:
        return url
    sp = urlsplit(url)
    q = [(k, v) for k, v in parse_qsl(sp.query) if k != "price"]
    q.append(("price", f"{lo if lo is not None else PRICE_MIN}-{hi if hi is not None else PRICE_MAX}"))
    return urlunsplit((sp.scheme, sp.netloc, sp.path, urlencode(q), sp.fragment))


def pick_cut(prices: list[int], lo: int | None, hi: int | None) -> int | None:
    """Split point = median observed price, rounded to 10M Toman."""
    if len(prices) < 50:
        return None
    lo_e, hi_e = lo or PRICE_MIN, hi or PRICE_MAX
    cut = int(round(sorted(prices)[len(prices) // 2] / 10_000_000)) * 10_000_000
    if not (lo_e < cut < hi_e) or hi_e - lo_e < 20_000_000:
        return None
    return cut


def load_plan() -> dict[str, list]:
    try:
        return json.loads(PLAN_PATH.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def save_plan(plan: dict[str, list]) -> None:
    PLAN_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = PLAN_PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(plan, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, PLAN_PATH)


def scrape_target(t: dict[str, Any], args, debug_dir: Path, seen: set[str]) -> tuple[list, dict]:
    """Scrape one target, optionally split into price bands to beat Divar's ~5000-result cap.
    The learned band plan is cached in config/split_plan.json so later days start from it."""
    allow_split = t.get("split") == "price"
    plan = load_plan().get(t["name"]) if allow_split else None
    queue = [(lo, hi, 0) for lo, hi in (plan or [[None, None]])]
    leaves: list[list] = []
    responses: list[dict[str, Any]] = []
    complete = True
    n_total = 0
    n_bands = 0
    stop_reasons: list[str] = []
    while queue:
        lo, hi, depth = queue.pop(0)
        url = with_price(t["url"], lo, hi)
        log(f"--- band {lo}..{hi} (depth {depth}) ---")
        res = scrape_divar(url, args.max_scrolls, args.wait_ms, headless=not args.headed,
                           debug_dir=debug_dir, cdp=args.cdp,
                           stop_at=args.split_threshold if allow_split else None)
        meta = res["meta"]
        if meta["capped"] and depth < MAX_SPLIT_DEPTH:
            prices = [p["price"] for p in extract_all_from_capture({"responses": res["responses"]})
                      if p.get("price")]
            cut = pick_cut(prices, lo, hi)
            if cut:
                log(f"Splitting at {cut:,} Toman")
                queue += [(lo, cut, depth + 1), (cut, hi, depth + 1)]
                continue
        n_bands += 1
        stop_reasons.append(meta.get("stop_reason"))
        leaves.append([lo, hi])
        if not meta["complete"]:
            complete = False
        for r in res["responses"]:
            r["list_widgets"] = [w for w in r.get("list_widgets", [])
                                 if (w.get("data") or {}).get("token") not in seen]
            r["_target"] = t["name"]
            responses.append(r)
        seen |= tokens_of(responses)
        n_total = len(tokens_of(responses))
    if allow_split and n_total:
        plan_all = load_plan()
        plan_all[t["name"]] = leaves
        save_plan(plan_all)
    return responses, {"ok": n_total >= max(1, args.min_listings), "n": n_total, "url": t["url"],
                       "complete": complete and n_total > 0, "bands": n_bands,
                       "stop_reasons": stop_reasons}


def count_listings(path: Path) -> int:
    try:
        cap = json.loads(path.read_text(encoding="utf-8"))
        return len(extract_all_from_capture(cap))
    except Exception:  # noqa: BLE001
        return 0


def target_name(url: str) -> str:
    """https://divar.ir/s/shiraz/buy-apartment/zargari -> 'shiraz_zargari'."""
    parts = [x for x in url.split("?")[0].split("/s/", 1)[-1].split("/") if x]
    parts = [x for x in parts if x != "buy-apartment"]
    return "_".join(parts) or "default"


def load_targets(args) -> list[dict[str, str]]:
    targets: list[dict[str, str]] = []
    if args.targets_file:
        data = json.loads(Path(args.targets_file).read_text(encoding="utf-8"))
        for t in data:
            targets.append({"name": t.get("name") or target_name(t["url"]), "url": t["url"],
                            "split": t.get("split")})
    for u in args.url or []:
        targets.append({"name": target_name(u), "url": u})
    if not targets:
        targets.append({"name": target_name(DEFAULT_URL), "url": DEFAULT_URL})
    names = [t["name"] for t in targets]
    if len(set(names)) != len(names):
        raise SystemExit(f"Duplicate target names: {names}")
    return targets


def main() -> int:
    setup_console()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--url", action="append",
                    help="Divar list URL; repeat for several cities/neighborhoods")
    ap.add_argument("--targets-file", help='JSON: [{"name": "sadra", "url": "https://divar.ir/s/sadra/buy-apartment"}, ...]')
    ap.add_argument("--split-threshold", type=int, default=4500,
                    help="a band with this many listings is split further (Divar caps lists at ~5000)")
    ap.add_argument("--cdp", help="attach to a running Chrome, e.g. http://localhost:9222")
    ap.add_argument("--max-scrolls", type=int, default=40)
    ap.add_argument("--wait-ms", type=int, default=2000)
    ap.add_argument("--min-listings", type=int, default=10,
                    help="a target with fewer listings is treated as failed and skipped")
    ap.add_argument("--date", help="override output date (YYYY-MM-DD, Tehran)")
    ap.add_argument("--force", action="store_true", help="overwrite even if the new capture is smaller")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--headed", action="store_true", help="show the browser window")
    mode.add_argument("--headless", action="store_true", help="(default) no window")
    args = ap.parse_args()

    raw_dir = ROOT / "data" / "raw"
    archive_dir = ROOT / "data" / "archive"
    debug_dir = ROOT / "data" / "debug"
    ensure_dirs(raw_dir, archive_dir)

    targets = load_targets(args)
    all_responses: list[dict[str, Any]] = []
    tmeta: dict[str, Any] = {}
    seen_tokens: set[str] = set()
    total = 0
    for t in targets:
        log(f"\n===== target: {t['name']} =====")
        responses, m = scrape_target(t, args, debug_dir, seen_tokens)
        tmeta[t["name"]] = m
        if not m["ok"]:
            log(f"SKIPPED target {t['name']}: only {m['n']} listings (min {args.min_listings}).")
            continue
        all_responses += responses
        total += m["n"]
        log(f"target {t['name']}: {m['n']} listings in {m['bands']} band(s), complete={m['complete']}, "
            f"stop reasons={m.get('stop_reasons')}")

    ok_targets = [k for k, v in tmeta.items() if v["ok"]]
    if not ok_targets:
        log("ABORTED: no target produced usable data. Existing files untouched.")
        return 2

    now = datetime.now(timezone.utc)
    date_str = args.date or date_from_iso(now.isoformat())
    out_path = raw_dir / f"capture_{date_str}.json"
    stamp = now.strftime("%Y%m%d_%H%M%S")

    payload = {
        "collected_at": now.isoformat(),
        "listing_count": total,
        "response_count": len(all_responses),
        # a target that failed is marked complete=False so it can never "remove" listings
        "meta": {"complete": all(v.get("complete") for v in tmeta.values()), "targets": tmeta},
        "responses": all_responses,
    }
    text = json.dumps(payload, ensure_ascii=False, indent=2)

    if out_path.exists():
        old_n = count_listings(out_path)
        if total < old_n * 0.7 and not args.force:
            parked = archive_dir / f"capture_{date_str}_smaller_{stamp}.json"
            parked.write_text(text, encoding="utf-8")
            log(f"KEPT existing {out_path.name} ({old_n} listings); new capture has only {total}. "
                f"Parked at {parked}. Use --force to overwrite.")
            return 3
        backup = archive_dir / f"{out_path.stem}_bak_{stamp}.json"
        shutil.copy2(out_path, backup)
        log(f"Backed up previous capture -> {backup}")

    tmp = out_path.with_suffix(".json.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, out_path)
    log(f"\nSaved {total} listings from {len(ok_targets)}/{len(targets)} targets -> {out_path}")
    return 0 if len(ok_targets) == len(targets) else 4


if __name__ == "__main__":
    sys.exit(main())
