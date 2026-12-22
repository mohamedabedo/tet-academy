"""Create the evidence bucket if it is missing (run once by the `setup` service)."""
import os

import boto3
from botocore.exceptions import ClientError

s3 = boto3.client("s3", endpoint_url=os.environ["S3_ENDPOINT"], region_name="us-east-1",
                  aws_access_key_id=os.environ["S3_ACCESS_KEY"],
                  aws_secret_access_key=os.environ["S3_SECRET_KEY"])
bucket = os.environ.get("S3_BUCKET", "seo-evidence")
try:
    s3.head_bucket(Bucket=bucket)
    print("bucket exists:", bucket)
except ClientError:
    s3.create_bucket(Bucket=bucket)
    print("bucket created:", bucket)
