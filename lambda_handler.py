import inspect
import os
import traceback
import boto3

from scripts import run_daily


def _call_run_daily(event, context):
    if hasattr(run_daily, "main") and callable(run_daily.main):
        sig = inspect.signature(run_daily.main)
        params = [
            p for p in sig.parameters.values()
            if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)
        ]
        if len(params) >= 2:
            return run_daily.main(event, context)
        if len(params) == 1:
            return run_daily.main(event)
        return run_daily.main()

    if hasattr(run_daily, "run") and callable(run_daily.run):
        return run_daily.run()

    raise RuntimeError("No main() or run() entrypoint found in scripts/run_daily.py")


def handler(event, context):
    bucket = os.environ.get("S3_BUCKET", "hooshboom-sadra-data")
    prefix = os.environ.get("S3_PREFIX", "data/processed/")
    try:
        result = _call_run_daily(event, context)
        s3 = boto3.client("s3")
        resp = s3.list_objects_v2(Bucket=bucket, Prefix=prefix)
        keys = [obj["Key"] for obj in resp.get("Contents", [])]
        return {
            "statusCode": 200,
            "build": "v3",
            "entrypoint": "scripts.run_daily",
            "result": result if isinstance(result, (dict, list, str, int, float, bool, type(None))) else str(result),
            "bucket": bucket,
            "objects_count": len(keys),
        }
    except Exception as exc:
        return {
            "statusCode": 500,
            "build": "v3",
            "error": str(exc),
            "traceback": traceback.format_exc(),
        }