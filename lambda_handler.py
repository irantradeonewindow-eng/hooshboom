import json
import os
import traceback
from pathlib import Path
import boto3
from scripts import run_daily

BUCKET = os.environ.get("S3_BUCKET", "hooshboom-sadra-data")
DATA_ROOT = Path(os.environ.get("HOOSHBOOM_DATA_ROOT", "/tmp/hooshboom"))

def _pull_inputs(s3):
    raw_dir = DATA_ROOT / "data" / "raw"
    proc_dir = DATA_ROOT / "data" / "processed"
    raw_dir.mkdir(parents=True, exist_ok=True)
    proc_dir.mkdir(parents=True, exist_ok=True)

    resp = s3.list_objects_v2(Bucket=BUCKET, Prefix="data/processed/")
    for o in resp.get("Contents", []):
        key = o["Key"]
        if not key.endswith("/"):
            s3.download_file(BUCKET, key, str(proc_dir / Path(key).name))

    listings = sorted(proc_dir.glob("listings_*.json"))
    if listings:
        latest = listings[-1]
        date_part = latest.stem.replace("listings_", "")
        raw_data = json.loads(latest.read_text(encoding="utf-8"))
        if isinstance(raw_data, list):
            payload = {"collected_at": f"{date_part}T00:00:00Z", "listings": raw_data}
        else:
            payload = raw_data
        capture = raw_dir / f"capture_{date_part}.json"
        capture.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        return capture.name
    return None

def _push_outputs(s3):
    data_dir = DATA_ROOT / "data"
    if not data_dir.exists():
        return
    for p in data_dir.rglob("*"):
        if p.is_file():
            rel = p.relative_to(DATA_ROOT).as_posix()
            if not rel.startswith("data/raw/"):
                s3.upload_file(str(p), BUCKET, rel)

def handler(event, context):
    event = event or {}
    s3 = boto3.client("s3")
    try:
        os.environ["HOOSHBOOM_DATA_ROOT"] = str(DATA_ROOT)
        prepared = _pull_inputs(s3)
        argv = ["--scrape"] if event.get("scrape") else ["--latest"]
        if event.get("skip_charts"):
            argv.append("--skip-charts")
        if event.get("skip_report"):
            argv.append("--skip-report")
        result = run_daily.main(argv)
        _push_outputs(s3)
        return {"statusCode": 200, "build": "v7", "prepared_capture": prepared, "result": result}
    except Exception as exc:
        return {"statusCode": 500, "build": "v7", "error": str(exc), "traceback": traceback.format_exc()}
