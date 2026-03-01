from __future__ import annotations

import os
import uuid

import boto3
import httpx
import psycopg


def main() -> None:
    api_port = os.environ.get("API_PORT", "8000")
    base_url = f"http://127.0.0.1:{api_port}"
    response = httpx.get(f"{base_url}/healthz", timeout=10)
    response.raise_for_status()
    body = response.json()
    if not body.get("ok"):
        raise RuntimeError("health endpoint returned non-ok")

    database_url = os.environ["DATABASE_URL"].replace("+psycopg", "")
    with psycopg.connect(database_url, autocommit=True) as conn:
        with conn.cursor() as cursor:
            cursor.execute("select 1")
            result = cursor.fetchone()
            if result != (1,):
                raise RuntimeError("db probe failed")

    client = boto3.client(
        "s3",
        endpoint_url=os.environ["MINIO_ENDPOINT"],
        aws_access_key_id=os.environ["MINIO_ROOT_USER"],
        aws_secret_access_key=os.environ["MINIO_ROOT_PASSWORD"],
        region_name=os.environ.get("MINIO_REGION", "us-east-1"),
    )

    bucket = os.environ.get("MINIO_BUCKET", "kairosweave")
    try:
        client.create_bucket(Bucket=bucket)
    except client.exceptions.BucketAlreadyOwnedByYou:
        pass

    key = f"smoke/{uuid.uuid4().hex}.txt"
    payload = b"smoke-ok"
    client.put_object(Bucket=bucket, Key=key, Body=payload)
    got = client.get_object(Bucket=bucket, Key=key)["Body"].read()
    if got != payload:
        raise RuntimeError("minio roundtrip mismatch")

    print("smoke=ok")


if __name__ == "__main__":
    main()
