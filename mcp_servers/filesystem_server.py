"""
filesystem_server.py — MCP Server para operaciones de archivos (sandboxed)
Puerto: 8001  |  Rutas: GET /health   GET /sse   POST /messages/
"""
import os
import sys
from pathlib import Path
from typing import Any, Sequence

from mcp.server import Server
from mcp.server.sse import SseServerTransport
from mcp import types
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Mount, Route

sys.path.insert(0, "/app")
from logger import get_logger

log = get_logger("filesystem")
WORKSPACE = Path(os.environ.get("WORKSPACE_PATH", "/workspace")).resolve()
WORKSPACE.mkdir(parents=True, exist_ok=True)

server = Server("filesystem-server")


def _safe_path(filename: str) -> Path:
    target = (WORKSPACE / filename).resolve()
    if not str(target).startswith(str(WORKSPACE)):
        log.warning("path traversal bloqueado", filename=filename)
        raise ValueError(f"Acceso denegado: '{filename}' está fuera del workspace")
    return target


@server.list_tools()
async def list_tools() -> list[types.Tool]:
    return [
        types.Tool(
            name="write_file",
            description="Escribe contenido en un archivo dentro del workspace /workspace/.",
            inputSchema={
                "type": "object",
                "properties": {
                    "filename": {"type": "string", "description": "Nombre del archivo (ej: cierre_2026-04-10.md)"},
                    "content":  {"type": "string", "description": "Contenido completo a escribir"},
                },
                "required": ["filename", "content"],
            },
        ),
        types.Tool(
            name="read_file",
            description="Lee el contenido de un archivo existente en el workspace.",
            inputSchema={
                "type": "object",
                "properties": {
                    "filename": {"type": "string", "description": "Nombre del archivo a leer"},
                },
                "required": ["filename"],
            },
        ),
        types.Tool(
            name="list_files",
            description="Lista todos los archivos disponibles en el workspace.",
            inputSchema={"type": "object", "properties": {}},
        ),
    ]


@server.call_tool()
async def call_tool(
    name: str, arguments: dict[str, Any]
) -> Sequence[types.TextContent | types.ImageContent | types.EmbeddedResource]:
    try:
        if name == "write_file":
            filename = arguments["filename"]
            content  = arguments["content"]
            path = _safe_path(filename)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
            size = path.stat().st_size
            log.info("archivo escrito", filename=filename, bytes=size)
            return [types.TextContent(type="text", text=f"✅ Archivo '{filename}' guardado ({size} bytes)")]

        elif name == "read_file":
            filename = arguments["filename"]
            path = _safe_path(filename)
            if not path.exists():
                return [types.TextContent(type="text", text=f"❌ Archivo '{filename}' no encontrado")]
            content = path.read_text(encoding="utf-8")
            log.info("archivo leído", filename=filename, bytes=len(content))
            return [types.TextContent(type="text", text=content)]

        elif name == "list_files":
            files = sorted(WORKSPACE.rglob("*"))
            names = [str(f.relative_to(WORKSPACE)) for f in files if f.is_file()]
            log.info("archivos listados", total=len(names))
            if not names:
                return [types.TextContent(type="text", text="No hay archivos en el workspace")]
            return [types.TextContent(type="text", text="\n".join(names))]

        return [types.TextContent(type="text", text=f"❌ Tool desconocida: {name}")]

    except Exception as e:
        log.exception("error en tool", tool=name)
        return [types.TextContent(type="text", text=f"❌ Error: {e}")]


def create_app() -> Starlette:
    sse = SseServerTransport("/messages/")

    async def handle_sse(request: Request):
        async with sse.connect_sse(
            request.scope, request.receive, request._send
        ) as streams:
            await server.run(
                streams[0], streams[1], server.create_initialization_options()
            )

    async def health(_: Request):
        return JSONResponse({"status": "ok", "server": "filesystem", "port": 8001})

    log.info("filesystem MCP server iniciado", workspace=str(WORKSPACE), port=8001)
    return Starlette(routes=[
        Route("/health",    endpoint=health),
        Route("/sse",       endpoint=handle_sse),
        Mount("/messages/", app=sse.handle_post_message),
    ])
