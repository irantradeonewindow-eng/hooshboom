import os
import traceback

from scripts import run_daily


def handler(event, context):
    event = event or {}
    try:
        # همیشه روی Lambda حالت روزانه: --latest
        # اگر بعداً scrape خواستی، event را {"scrape": true} بفرست
        argv = []
        if event.get("scrape"):
            argv.append("--scrape")
        else:
            argv.append("--latest")

        if event.get("skip_charts"):
            argv.append("--skip-charts")
        if event.get("skip_report"):
            argv.append("--skip-report")

        result = run_daily.main(argv)

        return {
            "statusCode": 200,
            "build": "v4",
            "entrypoint": "scripts.run_daily",
            "argv": argv,
            "result": result if isinstance(result, (dict, list, str, int, float, bool, type(None))) else str(result),
            "bucket": os.environ.get("S3_BUCKET", "hooshboom-sadra-data"),
        }
    except Exception as exc:
        return {
            "statusCode": 500,
            "build": "v4",
            "error": str(exc),
            "traceback": traceback.format_exc(),
        }