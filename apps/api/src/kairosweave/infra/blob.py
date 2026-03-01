"""BlobStore port (Protocol) + MinIO adapter."""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol, runtime_checkable

import boto3
from botocore.exceptions import BotoCoreError, ClientError

if TYPE_CHECKING:
    from kairosweave.config import Settings


@runtime_checkable
class BlobStore(Protocol):
    def put(self, key: str, data: bytes, content_type: str) -> None: ...
    def get_url(self, key: str) -> str: ...
    def exists(self, key: str) -> bool: ...


class MinioAdapter:
    """S3-compatible blob store backed by MinIO via boto3."""

    def __init__(self, settings: Settings) -> None:
        self._bucket = settings.minio_bucket
        self._client = boto3.client(
            "s3",
            endpoint_url=settings.minio_endpoint,
            aws_access_key_id=settings.minio_root_user,
            aws_secret_access_key=settings.minio_root_password,
            region_name=settings.minio_region,
        )

    def put(self, key: str, data: bytes, content_type: str) -> None:
        self._client.put_object(Bucket=self._bucket, Key=key, Body=data, ContentType=content_type)

    def get_url(self, key: str) -> str:
        return self._client.generate_presigned_url(
            "get_object",
            Params={"Bucket": self._bucket, "Key": key},
            ExpiresIn=3600,
        )

    def exists(self, key: str) -> bool:
        try:
            self._client.head_object(Bucket=self._bucket, Key=key)
            return True
        except (BotoCoreError, ClientError):
            return False
