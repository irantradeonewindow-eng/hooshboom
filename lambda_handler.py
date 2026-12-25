import json
import os
import traceback
from pathlib import Path
import boto3
from scripts import run_daily

BUCKET = os.environ.get("S3_BUCKET", "hooshboom-sadra-data")
DATA_ROOT = Path(os.environ.get("HOOSHBOOM_DATA_ROOT") or os.environ.get("DATA_ROOT") or "/tmp/hooshboom")

def _pull_prefix(s3, prefix, dest_root):
    resp = s3.list_objects_v2(Bucket=BUCKET, Prefix=prefix)
    for o in resp.get("Contents", []):
        key = o["Key"]
        if key.endswith("/"):
            continue
        rel = key[len("raw/"):] if key.startswith("raw/") else key
        out = dest_root / ("data/raw/" + rel if key.startswith("raw/") else key)
        out.parent.mkdir(parents=True, exist_ok=True)
        s3.download_file(BUCKET, key, str(out))

def _listings_to_capture(rows, date_part):
    widgets = []
    for r in rows:
        tok = r.get("token")
        if not tok:
            continue
        widgets.append({
            "widget_type": "POST_ROW",
            "data": {
                "token": tok,
                "title": r.get("title") or "",
                "middle_description_text": r.get("price_text") or (f"{r['price']} تومان" if r.get("price") else ""),
                "bottom_description_text": r.get("bottom") or "",
                "red_text": "نردبان شده" if r.get("is_ladder") else None,
                "image_count": r.get("image_count") or 0,
                "image_url": r.get("image_url") or "",
                "action": {"payload": {"web_info": {"district_persian": r.get("district") or "", "city_persian": r.get("city") or ""}}},
            },
        })
    return {
        "collected_at": f"{date_part}T00:00:00Z",
        "listing_count": len(widgets),
        "response_count": 1 if widgets else 0,
        "meta": {"complete": False, "targets": {}},
        "responses": [{"_target": r.get("target") or "sadra", "list_widgets": widgets}] if widgets else [],
    }

def _pull_inputs(s3):
    for p in ("raw/", "data/raw/", "data/processed/", "data/history/", "reports/metrics/"):
        _pull_prefix(s3, p, DATA_ROOT)

    raw_dir = DATA_ROOT / "data" / "raw"
    caps = sorted(raw_dir.glob("capture_????-??-??.json"))
    if caps:
        return caps[-1].name

    listings = sorted((DATA_ROOT / "data" / "processed").glob("listings_????-??-??.json"))
    if listings:
        latest = listings[-1]
        date_part = latest.stem.replace("listings_", "")
        rows = json.loads(latest.read_text(encoding="utf-8"))
        if isinstance(rows, list) and rows:
            cap_path = raw_dir / f"capture_{date_part}.json"
            cap_path.write_text(json.dumps(_listings_to_capture(rows, date_part), ensure_ascii=False), encoding="utf-8")
            return cap_path.name
    return None

def _push_dir(s3, local_dir, s3_prefix):
    if not local_dir.exists():
        return
    for p in local_dir.rglob("*"):
        if p.is_file():
            key = f"{s3_prefix}/{p.relative_to(local_dir).as_posix()}"
            s3.upload_file(str(p), BUCKET, key)

def handler(event, context):
    event = event or {}
    s3 = boto3.client("s3")
    try:
        os.environ["HOOSHBOOM_DATA_ROOT"] = str(DATA_ROOT)
        os.environ["DATA_ROOT"] = str(DATA_ROOT)
        latest_capture = _pull_inputs(s3)
        argv = ["--scrape"] if event.get("scrape") else ["--latest"]
        if event.get("skip_charts"):
            argv.append("--skip-charts")
        if event.get("skip_report"):
            argv.append("--skip-report")
        result = run_daily.main(argv)
        _push_dir(s3, DATA_ROOT / "data" / "processed", "data/processed")
        _push_dir(s3, DATA_ROOT / "data" / "history", "data/history")
        _push_dir(s3, DATA_ROOT / "reports" / "metrics", "reports/metrics")
        _push_dir(s3, DATA_ROOT / "outputs", "outputs")
        return {"statusCode": 200, "build": "v10", "latest_capture": latest_capture, "result": result}
    except Exception as exc:
        return {"statusCode": 500, "build": "v10", "error": str(exc), "traceback": traceback.format_exc()}
