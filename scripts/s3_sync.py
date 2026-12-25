#!/usr/bin/env python3
"""
S3 <-> workspace sync for the Telegram workflow.

  down : find newest processed day (reports/metrics/summary_<date>.json), compare with the
         last posted date (outputs/infographics/last_sent_<target>.txt in S3), and if a post
         is needed download data/history/{observations,day_log}.csv (+ marker).
         Writes GITHUB_OUTPUT: expected_date, needs_post.
  up   : upload outputs/infographics/* (PNG, captions, last_sent marker) to S3.

Needs AWS credentials in the environment (aws-actions/configure-aws-credentials).
"""
import argparse
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HISTORY = ["data/history/observations.csv", "data/history/day_log.csv"]  # day_log is optional


def key(prefix: str, rel: str) -> str:
    return f"{prefix.strip('/')}/{rel}" if prefix.strip("/") else rel


try:
    from botocore.exceptions import ClientError
except ImportError:  # only when botocore is absent (local tests)
    ClientError = Exception  # type: ignore[assignment,misc]


def missing(exc: Exception) -> bool:
    """True only for a genuine "object does not exist" answer from S3."""
    if not isinstance(exc, ClientError):
        return False
    code = str(getattr(exc, "response", {}).get("Error", {}).get("Code", ""))
    return code in ("NoSuchKey", "404", "NotFound")


def newest_summary_date(s3, bucket, prefix):
    pat = re.compile(r"reports/metrics/summary_(\d{4}-\d{2}-\d{2})\.json$")
    dates = []
    for page in s3.get_paginator("list_objects_v2").paginate(
            Bucket=bucket, Prefix=key(prefix, "reports/metrics/summary_")):
        for o in page.get("Contents", []):
            m = pat.search(o["Key"])
            if m:
                dates.append(m.group(1))
    return max(dates) if dates else None


def set_output(**kv):
    line = "".join(f"{k}={v}\n" for k, v in kv.items())
    path = os.environ.get("GITHUB_OUTPUT")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write(line)
    print(line.strip())


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["down", "up"])
    ap.add_argument("--bucket", default=os.getenv("S3_BUCKET", "hooshboom-sadra-data"))
    ap.add_argument("--prefix", default=os.getenv("S3_PREFIX", ""))
    ap.add_argument("--region", default=os.getenv("AWS_REGION", "eu-central-1"))
    ap.add_argument("--target", default="sadra")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--expect-date", help="up: upload only if the local sent-marker equals this date")
    a = ap.parse_args()

    import boto3
    s3 = boto3.client("s3", region_name=a.region)
    info_dir = ROOT / "outputs" / "infographics"
    marker_rel = f"outputs/infographics/last_sent_{a.target}.txt"

    if a.cmd == "down":
        expected = newest_summary_date(s3, a.bucket, a.prefix)
        if not expected:
            print("::warning::no reports/metrics/summary_*.json in S3; nothing to post")
            set_output(expected_date="", needs_post="false")
            return 0
        last_sent = ""
        try:
            last_sent = s3.get_object(Bucket=a.bucket, Key=key(a.prefix, marker_rel))["Body"].read().decode().strip()
        except Exception as e:  # noqa: BLE001
            if not missing(e):
                raise
        needs = a.force or last_sent != expected
        set_output(expected_date=expected, needs_post=str(needs).lower())
        if not needs:
            print(f"{expected} was already posted.")
            return 0
        for rel in HISTORY:
            dest = ROOT / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            try:
                s3.download_file(a.bucket, key(a.prefix, rel), str(dest))
                print(f"downloaded {rel}")
            except Exception as e:  # noqa: BLE001
                if rel.endswith("day_log.csv") and missing(e):
                    print("day_log.csv not found (optional)")
                else:
                    raise
        if last_sent:
            info_dir.mkdir(parents=True, exist_ok=True)
            (ROOT / marker_rel).write_text(last_sent, encoding="utf-8")
        return 0

    marker = ROOT / marker_rel
    if a.expect_date:
        sent = marker.read_text(encoding="utf-8").strip() if marker.exists() else ""
        if sent != a.expect_date:
            print(f"::warning::post for {a.expect_date} not confirmed (local marker: {sent or 'none'}); "
                  f"nothing uploaded, S3 marker unchanged.")
            return 0
    n = 0
    files = [p for p in sorted(info_dir.glob("*")) if p.is_file() and p.suffix != ".html" and p != marker]
    for p in files + ([marker] if marker.exists() else []):      # marker LAST: it appears only after the rest
        s3.upload_file(str(p), a.bucket, key(a.prefix, f"outputs/infographics/{p.name}"))
        n += 1
    print(f"uploaded {n} files to s3://{a.bucket}/{key(a.prefix, 'outputs/infographics/')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
