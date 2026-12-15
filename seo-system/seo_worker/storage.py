"""Evidence storage on any S3 API (MinIO locally, R2/S3 in production).

Keys are always t/<tenant_id>/run/<run_id>/<name>: one tenant can never be
handed another tenant's prefix by construction. Large bodies are gzipped.
Each stored object gets an evidence_blobs row with its sha256.
"""
from __future__ import annotations

import gzip
import hashlib
import uuid

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError


class Storage:
    def __init__(self, endpoint: str, bucket: str, access_key: str, secret_key: str):
        self.bucket = bucket
        self.s3 = boto3.client("s3", endpoint_url=endpoint, aws_access_key_id=access_key,
                               aws_secret_access_key=secret_key, region_name="us-east-1",
                               config=Config(signature_version="s3v4",
                                             s3={"addressing_style": "path"}))

    @classmethod
    def from_settings(cls, s) -> "Storage":
        st = cls(s.s3_endpoint, s.s3_bucket, s.s3_access_key, s.s3_secret_key)
        st.ensure_bucket()
        return st

    def ensure_bucket(self) -> None:
        try:
            self.s3.head_bucket(Bucket=self.bucket)
        except ClientError:
            self.s3.create_bucket(Bucket=self.bucket)

    @staticmethod
    def key(tenant_id, run_id, name: str) -> str:
        return f"t/{uuid.UUID(str(tenant_id))}/run/{uuid.UUID(str(run_id))}/{name}"

    def put(self, conn, *, tenant_id, run_id, name: str, data: bytes, mime: str,
            compress: bool = False) -> tuple[str, uuid.UUID]:
        """Store bytes and record the evidence blob. Idempotent on (tenant, key)."""
        body = gzip.compress(data) if compress else data
        key = self.key(tenant_id, run_id, name + (".gz" if compress else ""))
        self.s3.put_object(Bucket=self.bucket, Key=key, Body=body, ContentType=mime,
                           **({"ContentEncoding": "gzip"} if compress else {}))
        blob_id = conn.execute(
            "insert into evidence_blobs (tenant_id, storage_key, sha256, mime, bytes)"
            " values (%s, %s, %s, %s, %s)"
            " on conflict (tenant_id, storage_key) do update"
            "   set sha256 = excluded.sha256, bytes = excluded.bytes, mime = excluded.mime"
            " returning id",
            (tenant_id, key, hashlib.sha256(data).hexdigest(), mime, len(data)),
        ).fetchone()[0]
        return key, blob_id

    def get(self, key: str) -> bytes:
        body = self.s3.get_object(Bucket=self.bucket, Key=key)["Body"].read()
        return gzip.decompress(body) if key.endswith(".gz") else body

    def presign(self, key: str, seconds: int = 300) -> str:
        return self.s3.generate_presigned_url("get_object", Params={"Bucket": self.bucket, "Key": key},
                                              ExpiresIn=seconds)
