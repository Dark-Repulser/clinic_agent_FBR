"""
calculator_server.py — MCP Server para métricas clínicas y proyecciones
Puerto: 8004  |  Rutas: GET /health   GET /sse   POST /messages/
"""
import sys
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

log = get_logger("calculator")
server = Server("calculator-server")


@server.list_tools()
async def list_tools() -> list[types.Tool]:
    return [
        types.Tool(
            name="calculate_occupancy",
            description="Calcula % de ocupación, pacientes/hora y estado del turno.",
            inputSchema={
                "type": "object",
                "properties": {
                    "pacientes_atendidos": {"type": "integer"},
                    "capacidad_diaria":    {"type": "integer", "description": "Default: 20"},
                    "horas_turno":         {"type": "number",  "description": "Default: 12"},
                },
                "required": ["pacientes_atendidos"],
            },
        ),
        types.Tool(
            name="project_stock",
            description="Proyecta cuántos días durará el stock de un medicamento hasta llegar al mínimo.",
            inputSchema={
                "type": "object",
                "properties": {
                    "medicamento":    {"type": "string"},
                    "stock_actual":   {"type": "integer"},
                    "consumo_diario": {"type": "number"},
                    "stock_minimo":   {"type": "integer", "description": "Default: 10"},
                },
                "required": ["medicamento", "stock_actual", "consumo_diario"],
            },
        ),
        types.Tool(
            name="generate_recommendations",
            description="Genera recomendaciones operativas priorizadas según las métricas del turno.",
            inputSchema={
                "type": "object",
                "properties": {
                    "ocupacion_pct":           {"type": "number"},
                    "medicamentos_criticos":   {"type": "array", "items": {"type": "string"}},
                    "medicamentos_bajos":      {"type": "array", "items": {"type": "string"}},
                    "nivel_alerta_epidemico":  {"type": "string", "description": "ALTO | MODERADO | BAJO"},
                },
                "required": ["ocupacion_pct"],
            },
        ),
    ]


@server.call_tool()
async def call_tool(
    name: str, arguments: dict[str, Any]
) -> Sequence[types.TextContent | types.ImageContent | types.EmbeddedResource]:
    try:
        if name == "calculate_occupancy":
            atendidos = int(arguments["pacientes_atendidos"])
            capacidad = int(arguments.get("capacidad_diaria", 20))
            horas     = float(arguments.get("horas_turno", 12))

            if capacidad <= 0:
                return [types.TextContent(type="text", text="❌ La capacidad debe ser mayor a 0")]

            pct      = round((atendidos / capacidad) * 100, 1)
            por_hora = round(atendidos / horas, 2) if horas > 0 else 0

            if pct >= 90:   estado = "🔴 SATURADO"
            elif pct >= 70: estado = "🟡 ALTA DEMANDA"
            elif pct >= 40: estado = "🟢 NORMAL"
            else:           estado = "🔵 BAJA OCUPACIÓN"

            log.info("ocupación calculada", pct=pct, atendidos=atendidos, status=estado)
            return [types.TextContent(type="text", text=(
                f"📊 Métricas de Ocupación\n"
                f"  Estado            : {estado}\n"
                f"  Ocupación         : {pct}% ({atendidos}/{capacidad} pacientes)\n"
                f"  Pacientes/hora    : {por_hora}\n"
                f"  Horas de turno    : {horas}h\n"
            ))]

        elif name == "project_stock":
            medicamento    = arguments["medicamento"]
            stock_actual   = int(arguments["stock_actual"])
            consumo_diario = float(arguments["consumo_diario"])
            stock_minimo   = int(arguments.get("stock_minimo", 10))

            if consumo_diario <= 0:
                alerta   = "🔵 Sin consumo registrado"
                dias_str = "∞"
            else:
                dias = round(max(0, (stock_actual - stock_minimo) / consumo_diario), 1)
                dias_str = f"{dias} días"
                if stock_actual == 0:     alerta = "🔴 SIN STOCK — pedido urgente HOY"
                elif dias <= 2:           alerta = "🔴 CRÍTICO — pedido en las próximas horas"
                elif dias <= 7:           alerta = "🟡 BAJO — programar pedido esta semana"
                else:                     alerta = "🟢 SUFICIENTE"

            log.info("stock proyectado", medicamento=medicamento, stock_actual=stock_actual, alerta=alerta)
            return [types.TextContent(type="text", text=(
                f"💊 Proyección — {medicamento}\n"
                f"  Stock actual      : {stock_actual} unidades\n"
                f"  Consumo diario    : {consumo_diario} unidades/día\n"
                f"  Stock mínimo      : {stock_minimo} unidades\n"
                f"  Días hasta mínimo : {dias_str}\n"
                f"  Estado            : {alerta}\n"
            ))]

        elif name == "generate_recommendations":
            pct     = float(arguments.get("ocupacion_pct", 0))
            criticos = arguments.get("medicamentos_criticos", [])
            bajos    = arguments.get("medicamentos_bajos", [])
            nivel    = arguments.get("nivel_alerta_epidemico", "BAJO").upper()

            recs: list[str] = []

            if pct >= 90:
                recs.append("🔴 URGENTE: Turno saturado. Evaluar apertura de turno extra.")
            elif pct >= 70:
                recs.append("🟡 Demanda alta. Revisar agenda del turno siguiente.")
            elif pct < 40:
                recs.append("🔵 Baja ocupación. Analizar causas y ajustar agenda.")

            if criticos:
                recs.append(f"🔴 URGENTE: Orden de compra inmediata para: {', '.join(criticos)}.")
            if bajos:
                recs.append(f"🟡 Reabastecimiento antes de 48h para: {', '.join(bajos)}.")

            if "ALTO" in nivel:
                recs.append("🔴 Activar protocolo epidémico: reforzar EPP, aislamiento y triaje.")
            elif "MODERADO" in nivel:
                recs.append("🟡 Vigilancia activa. Reportar casos inusuales a epidemiología.")

            recs.append("📋 Completar libro de novedades y notificar al turno entrante.")

            urgentes = sum(1 for r in recs if r.startswith("🔴"))
            log.info("recomendaciones generadas", total=len(recs), urgentes=urgentes)

            lines = ["📋 Recomendaciones Operativas\n"]
            for i, r in enumerate(recs, 1):
                lines.append(f"  {i}. {r}")
            return [types.TextContent(type="text", text="\n".join(lines))]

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
        return JSONResponse({"status": "ok", "server": "calculator", "port": 8004})

    log.info("calculator MCP server iniciado", port=8004)
    return Starlette(routes=[
        Route("/health",    endpoint=health),
        Route("/sse",       endpoint=handle_sse),
        Mount("/messages/", app=sse.handle_post_message),
    ])
