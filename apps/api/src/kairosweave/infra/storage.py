from __future__ import annotations

import boto3
from botocore.exceptions import BotoCoreError, ClientError
from kairosweave.config import Settings


def ping_minio(settings: Settings) -> bool:
    """Liveness probe for MinIO/S3 – returns False on any error."""
    try:
        client = boto3.client(
            "s3",
            endpoint_url=settings.minio_endpoint,
            aws_access_key_id=settings.minio_root_user,
            aws_secret_access_key=settings.minio_root_password,
            region_name=settings.minio_region,
        )
        client.list_buckets()
        return True
    except (BotoCoreError, ClientError, Exception):  # noqa: BLE001
        return False
