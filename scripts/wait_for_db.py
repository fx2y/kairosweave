from __future__ import annotations

import os
import time

import psycopg


def main() -> None:
    database_url = os.environ["DATABASE_URL"].replace("+psycopg", "")
    deadline = time.time() + 60

    while time.time() < deadline:
        try:
            with psycopg.connect(database_url, connect_timeout=2):
                print("db=ready")
                return
        except psycopg.OperationalError:
            time.sleep(1)

    raise SystemExit("db not ready within timeout")


if __name__ == "__main__":
    main()
