"""Private S3-compatible storage for Supabase Storage, with legacy R2 support."""
from __future__ import annotations

import os
from typing import Any


class PersistentStorageError(RuntimeError):
    """Raised when durable private object storage cannot be used."""


_S3_REQUIRED = (
    "STORAGE_S3_ENDPOINT_URL",
    "STORAGE_S3_ACCESS_KEY_ID",
    "STORAGE_S3_SECRET_ACCESS_KEY",
    "STORAGE_S3_BUCKET",
    "STORAGE_S3_REGION",
)
_R2_REQUIRED = (
    "R2_ENDPOINT_URL",
    "R2_ACCESS_KEY_ID",
    "R2_SECRET_ACCESS_KEY",
    "R2_BUCKET",
)


def production_environment() -> bool:
    return (
        os.getenv("RENDER", "").lower() in {"1", "true", "yes"}
        or os.getenv("APP_ENV", "").lower() in {"prod", "production"}
    )


def _configured_backend() -> str | None:
    s3_present = any(os.getenv(name) for name in _S3_REQUIRED)
    if s3_present:
        missing = [name for name in _S3_REQUIRED if not os.getenv(name)]
        if missing:
            raise PersistentStorageError(
                "Supabase S3 configuration is incomplete. Set: " + ", ".join(missing)
            )
        return "s3"

    r2_present = any(os.getenv(name) for name in _R2_REQUIRED)
    if r2_present:
        missing = [name for name in _R2_REQUIRED if not os.getenv(name)]
        if missing:
            raise PersistentStorageError(
                "Legacy R2 configuration is incomplete. Set: " + ", ".join(missing)
            )
        return "r2"
    return None


def configured() -> bool:
    return _configured_backend() is not None


def validate_configuration(require_storage: bool = False) -> str | None:
    backend = _configured_backend()
    if require_storage and backend is None:
        raise PersistentStorageError(
            "Private persistent storage is required in production. Configure "
            "STORAGE_S3_ENDPOINT_URL, STORAGE_S3_ACCESS_KEY_ID, "
            "STORAGE_S3_SECRET_ACCESS_KEY, STORAGE_S3_BUCKET, and STORAGE_S3_REGION."
        )
    return backend


def _validate_key(key: str) -> str:
    if not isinstance(key, str) or not key or key.startswith("/") or "\\" in key:
        raise ValueError("Object keys must be non-empty relative POSIX paths.")
    if any(part in {"", ".", ".."} for part in key.split("/")):
        raise ValueError("Object keys cannot contain empty or traversal path segments.")
    return key


def uri_for_key(key: str) -> str:
    key = _validate_key(key)
    backend = validate_configuration()
    if backend is None:
        raise PersistentStorageError("Private object storage is not configured.")
    return f"{backend}:{key}"


def _s3_client():
    try:
        import boto3
        from botocore.config import Config
    except ImportError as exc:
        raise PersistentStorageError("boto3 is required for S3-compatible storage.") from exc

    return boto3.client(
        "s3",
        endpoint_url=os.environ["STORAGE_S3_ENDPOINT_URL"],
        aws_access_key_id=os.environ["STORAGE_S3_ACCESS_KEY_ID"],
        aws_secret_access_key=os.environ["STORAGE_S3_SECRET_ACCESS_KEY"],
        region_name=os.environ["STORAGE_S3_REGION"],
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
    )


def _r2_client():
    try:
        import boto3
        from botocore.config import Config
    except ImportError as exc:
        raise PersistentStorageError("boto3 is required for S3-compatible storage.") from exc

    return boto3.client(
        "s3",
        endpoint_url=os.environ["R2_ENDPOINT_URL"],
        aws_access_key_id=os.environ["R2_ACCESS_KEY_ID"],
        aws_secret_access_key=os.environ["R2_SECRET_ACCESS_KEY"],
        region_name=os.getenv("R2_REGION", "auto"),
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
    )


def _client_and_bucket(backend: str):
    if backend == "s3":
        return _s3_client(), os.environ["STORAGE_S3_BUCKET"]
    if backend == "r2":
        return _r2_client(), os.environ["R2_BUCKET"]
    raise PersistentStorageError("Unsupported object storage backend.")


def is_remote_uri(uri: str) -> bool:
    return isinstance(uri, str) and uri.startswith(("s3:", "r2:"))


def uri_key(uri: str) -> str:
    if not is_remote_uri(uri):
        raise ValueError("The value is not an S3-compatible object URI.")
    return _validate_key(uri[3:])


def uri_belongs_to_user(uri: str, namespace: str, owner_id: str) -> bool:
    try:
        key = uri_key(uri)
        owner = str(owner_id)
        prefix = f"{namespace}/{owner}/"
        return bool(owner) and key.startswith(prefix)
    except (TypeError, ValueError):
        return False


def put(key: str, data: bytes | bytearray | memoryview, content_type: str = "application/octet-stream") -> str:
    uri = uri_for_key(key)
    backend = uri.split(":", 1)[0]
    try:
        client, bucket = _client_and_bucket(backend)
        client.put_object(
            Bucket=bucket,
            Key=key,
            Body=bytes(data),
            ContentType=content_type,
            Metadata={"private": "true"},
        )
    except Exception as exc:
        raise PersistentStorageError("Private object storage upload failed.") from exc
    return uri


def get(uri: str) -> tuple[bytes, str]:
    if not is_remote_uri(uri):
        if production_environment():
            raise PersistentStorageError(
                "Refusing to read private user data from ephemeral local disk in production."
            )
        with open(uri, "rb") as fh:
            return fh.read(), "application/octet-stream"

    backend = uri.split(":", 1)[0]
    key = uri_key(uri)
    try:
        client, bucket = _client_and_bucket(backend)
        obj: dict[str, Any] = client.get_object(Bucket=bucket, Key=key)
        return obj["Body"].read(), obj.get("ContentType", "application/octet-stream")
    except Exception as exc:
        response = getattr(exc, "response", {})
        error = response.get("Error", {}) if isinstance(response, dict) else {}
        if error.get("Code") in {"NoSuchKey", "NotFound", "404"}:
            raise FileNotFoundError(key) from exc
        raise PersistentStorageError("Private object storage download failed.") from exc


def delete(uri: str) -> None:
    if not is_remote_uri(uri):
        if production_environment():
            raise PersistentStorageError(
                "Refusing to delete private user data from ephemeral local disk in production."
            )
        if os.path.exists(uri):
            os.remove(uri)
        return

    backend = uri.split(":", 1)[0]
    key = uri_key(uri)
    try:
        client, bucket = _client_and_bucket(backend)
        client.delete_object(Bucket=bucket, Key=key)
    except Exception as exc:
        raise PersistentStorageError("Private object storage deletion failed.") from exc
