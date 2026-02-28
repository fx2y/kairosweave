from __future__ import annotations

import uvicorn

from kairosweave.app import create_app

app = create_app()


def run() -> None:
    uvicorn.run("kairosweave.main:app", host="127.0.0.1", port=8000, reload=False)
