"""
run_servers.py — Inicia los 5 MCP servers en paralelo
"""
import asyncio
import os
import sys

import uvicorn

sys.path.insert(0, "/app")

from filesystem_server import create_app as filesystem_app
from database_server   import create_app as database_app
from api_server        import create_app as api_app
from calculator_server import create_app as calculator_app
from report_server     import create_app as report_app

LOG_LEVEL = os.environ.get("LOG_LEVEL", "info").lower()

SERVERS = [
    ("filesystem", filesystem_app, 8001),
    ("database",   database_app,   8002),
    ("api",        api_app,        8003),
    ("calculator", calculator_app, 8004),
    ("report",     report_app,     8005),  # ← nuevo: consolidado
]


async def serve(name: str, app_factory, port: int) -> None:
    app = app_factory()
    config = uvicorn.Config(
        app, host="0.0.0.0", port=port,
        log_level=LOG_LEVEL, access_log=False,
    )
    srv = uvicorn.Server(config)
    print(f"[MCP] {name:12s} → http://0.0.0.0:{port}/sse", flush=True)
    await srv.serve()


async def main() -> None:
    print("=" * 60, flush=True)
    print("  Clinic Agent — MCP Servers", flush=True)
    print("=" * 60, flush=True)
    await asyncio.gather(*[serve(n, a, p) for n, a, p in SERVERS])


if __name__ == "__main__":
    asyncio.run(main())
