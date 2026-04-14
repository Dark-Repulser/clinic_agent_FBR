"""
api_server.py — MCP Server para alertas epidemiológicas via disease.sh
Puerto: 8003  |  Rutas: GET /health   GET /sse   POST /messages/
"""
import sys
import time
from typing import Any, Sequence

import httpx
from mcp.server import Server
from mcp.server.sse import SseServerTransport
from mcp import types
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Mount, Route

sys.path.insert(0, "/app")
from logger import get_logger

log = get_logger("api")

DISEASE_SH_BASE = "https://disease.sh/v3/covid-19"
TIMEOUT = 10.0

server = Server("api-server")


def _alert_level(active_per_million: float) -> tuple[str, str]:
    if active_per_million >= 5000:
        return "🔴 ALTO",     "Riesgo elevado — reforzar protocolos de bioseguridad"
    elif active_per_million >= 1000:
        return "🟡 MODERADO", "Actividad epidémica moderada — mantener vigilancia"
    else:
        return "🟢 BAJO",     "Situación bajo control — vigilancia rutinaria"


@server.list_tools()
async def list_tools() -> list[types.Tool]:
    return [
        types.Tool(
            name="get_health_alerts",
            description=(
                "Obtiene alertas epidemiológicas actuales desde disease.sh. "
                "Para Colombia usa 'colombia'."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "country": {
                        "type": "string",
                        "description": "País en inglés (ej: 'colombia'). Default: 'colombia'",
                    },
                },
            },
        ),
    ]


@server.call_tool()
async def call_tool(
    name: str, arguments: dict[str, Any]
) -> Sequence[types.TextContent | types.ImageContent | types.EmbeddedResource]:
    if name != "get_health_alerts":
        return [types.TextContent(type="text", text=f"❌ Tool desconocida: {name}")]

    country = arguments.get("country", "colombia").lower().strip()
    t0 = time.perf_counter()

    try:
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            resp = await client.get(f"{DISEASE_SH_BASE}/countries/{country}")
            if resp.status_code == 200:
                data = resp.json()
            else:
                log.warning("país no encontrado, usando datos globales", country=country)
                resp = await client.get(f"{DISEASE_SH_BASE}/all")
                data = resp.json()
                country = "global"

        elapsed = round((time.perf_counter() - t0) * 1000, 2)
        apm = float(data.get("activePerOneMillion") or 0)
        level, advice = _alert_level(apm)

        text = (
            f"🦠 Alertas Epidemiológicas — {data.get('country', country).upper()}\n\n"
            f"  Nivel de alerta     : {level}\n"
            f"  Recomendación       : {advice}\n\n"
            f"  Casos activos       : {data.get('active', 'N/A'):,}\n"
            f"  Activos/millón      : {apm:,.1f}\n"
            f"  Nuevos hoy          : {data.get('todayCases', 0):,}\n"
            f"  Fallecidos hoy      : {data.get('todayDeaths', 0):,}\n"
            f"  Total casos         : {data.get('cases', 'N/A'):,}\n"
            f"  Total fallecidos    : {data.get('deaths', 'N/A'):,}\n"
            f"  Total recuperados   : {data.get('recovered', 'N/A'):,}\n"
        )
        log.info("alertas obtenidas", country=country, level=level, elapsed_ms=elapsed)
        return [types.TextContent(type="text", text=text)]

    except httpx.TimeoutException:
        log.error("timeout disease.sh", country=country)
        return [types.TextContent(type="text", text=(
            "⚠️ No se pudo conectar a disease.sh (timeout).\n"
            "Incluir en el reporte: 'Alertas no disponibles — verificar manualmente.'"
        ))]
    except Exception as e:
        log.exception("error en get_health_alerts", country=country)
        return [types.TextContent(type="text", text=f"⚠️ Error al obtener alertas: {e}")]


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
        return JSONResponse({"status": "ok", "server": "api", "port": 8003})

    log.info("api MCP server iniciado", port=8003)
    return Starlette(routes=[
        Route("/health",    endpoint=health),
        Route("/sse",       endpoint=handle_sse),
        Mount("/messages/", app=sse.handle_post_message),
    ])
