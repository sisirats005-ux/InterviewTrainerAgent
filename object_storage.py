"""Private recording storage: Cloudflare R2/S3 when configured, local disk otherwise."""
from __future__ import annotations
import io, os
from typing import Any


def configured() -> bool:
    return bool(os.getenv("R2_ENDPOINT_URL") and os.getenv("R2_ACCESS_KEY_ID") and os.getenv("R2_SECRET_ACCESS_KEY") and os.getenv("R2_BUCKET"))


def _client():
    import boto3
    return boto3.client("s3", endpoint_url=os.environ["R2_ENDPOINT_URL"], aws_access_key_id=os.environ["R2_ACCESS_KEY_ID"], aws_secret_access_key=os.environ["R2_SECRET_ACCESS_KEY"], region_name=os.getenv("R2_REGION", "auto"))


def put(key: str, data: bytes, content_type: str = "video/webm") -> str:
    if configured():
        _client().put_object(Bucket=os.environ["R2_BUCKET"], Key=key, Body=data, ContentType=content_type, Metadata={"private": "true"})
        return "r2:" + key
    raise RuntimeError("R2 is not configured")


def get(uri: str) -> tuple[bytes, str]:
    if uri.startswith("r2:"):
        obj = _client().get_object(Bucket=os.environ["R2_BUCKET"], Key=uri[3:])
        return obj["Body"].read(), obj.get("ContentType", "video/webm")
    with open(uri, "rb") as fh: return fh.read(), "video/webm"


def delete(uri: str) -> None:
    if uri.startswith("r2:"):
        _client().delete_object(Bucket=os.environ["R2_BUCKET"], Key=uri[3:])
    elif os.path.exists(uri):
        os.remove(uri)
