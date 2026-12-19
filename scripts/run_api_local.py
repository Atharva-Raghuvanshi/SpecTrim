"""Windows-safe local API runner using SelectorEventLoop for async psycopg3."""
from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

import uvicorn

REPO_ROOT = Path(__file__).resolve().parents[1]
SERVER_DIR = REPO_ROOT / "server"
if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))


def main() -> int:
    host = os.environ.get("API_HOST", "127.0.0.1")
    port = int(os.environ.get("API_PORT", "8001"))
    log_level = os.environ.get("LOG_LEVEL", "info").lower()
    config = uvicorn.Config(
        "app.main:app",
        host=host,
        port=port,
        loop="none",
        log_level=log_level,
    )
    server = uvicorn.Server(config)
    asyncio.run(server.serve(), loop_factory=asyncio.SelectorEventLoop)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
