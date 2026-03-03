from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Settings:
    app_name: str
    app_env: str
    database_url: str
    temporal_address: str
    temporal_namespace: str
    temporal_task_queue: str
    minio_endpoint: str
    minio_region: str
    minio_root_user: str
    minio_root_password: str
    minio_bucket: str
    entity_fuzzy_threshold: float = 0.3

    @classmethod
    def from_env(cls) -> Settings:
        return cls(
            app_name=os.getenv("APP_NAME", "kairosweave-api"),
            app_env=os.getenv("APP_ENV", "dev"),
            database_url=os.getenv(
                "DATABASE_URL", "postgresql+psycopg://postgres:postgres@127.0.0.1:5434/app"
            ),
            temporal_address=os.getenv("TEMPORAL_ADDRESS", "127.0.0.1:7233"),
            temporal_namespace=os.getenv("TEMPORAL_NAMESPACE", "default"),
            temporal_task_queue=os.getenv("TEMPORAL_TASK_QUEUE", "kairosweave-trace"),
            minio_endpoint=os.getenv("MINIO_ENDPOINT", "http://127.0.0.1:9000"),
            minio_region=os.getenv("MINIO_REGION", "us-east-1"),
            minio_root_user=os.getenv("MINIO_ROOT_USER", "minioadmin"),
            minio_root_password=os.getenv("MINIO_ROOT_PASSWORD", "minioadmin"),
            minio_bucket=os.getenv("MINIO_BUCKET", "kairosweave"),
            entity_fuzzy_threshold=float(os.getenv("ENTITY_FUZZY_THRESHOLD", "0.3")),
        )
