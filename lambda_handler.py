import json
import os
import boto3

def handler(event, context):
    bucket = os.environ.get("S3_BUCKET", "hooshboom-sadra-data")
    s3 = boto3.client("s3")
    resp = s3.list_objects_v2(Bucket=bucket, Prefix="data/processed/")
    keys = [obj["Key"] for obj in resp.get("Contents", [])]
    return {"statusCode": 200, "bucket": bucket, "objects": keys}
