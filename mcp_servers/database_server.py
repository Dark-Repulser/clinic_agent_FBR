"""
database_server.py — MCP Server para consultas PostgreSQL
Puerto: 8002  |  Rutas: GET /health   GET /sse   POST /messages/
"""
import os
import sys
import time
from datetime import date
from typing import Any, Sequence

import psycopg2
import psycopg2.pool

from mcp.server import Server
from mcp.server.sse import SseServerTransport
from mcp import types
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Mount, Route

sys.path.insert(0, "/app")
from logger import get_logger

log = get_logger("database")

DATABASE_URL = os.environ.get(
    "DATABASE_URL",
    "postgresql://clinic_user:clinic_secret@postgres:5432/clinica",
)

_pool: psycopg2.pool.SimpleConnectionPool | None = None


def get_pool() -> psycopg2.pool.SimpleConnectionPool:
    global _pool
    if _pool is None:
        _pool = psycopg2.pool.SimpleConnectionPool(1, 5, DATABASE_URL)
        log.info("pool de conexiones creado", url=DATABASE_URL)
    return _pool


def query(sql: str, params: tuple = ()) -> list[dict]:
    pool = get_pool()
    conn = pool.getconn()
    t0 = time.perf_counter()
    try:
        with conn.cursor() as cur:
            cur.execute(sql, params)
            cols = [d[0] for d in cur.description]
            rows = [dict(zip(cols, row)) for row in cur.fetchall()]
        elapsed = round((time.perf_counter() - t0) * 1000, 2)
        log.info("query ejecutada", rows=len(rows), elapsed_ms=elapsed)
        return rows
    finally:
        pool.putconn(conn)


server = Server("database-server")


@server.list_tools()
async def list_tools() -> list[types.Tool]:
    return [
        types.Tool(
            name="get_shift_summary",
            description="Resumen del turno: total pacientes, atendidos, pendientes, cancelados, derivados.",
            inputSchema={
                "type": "object",
                "properties": {
                    "fecha": {"type": "string", "description": "Fecha YYYY-MM-DD (default: hoy)"},
                },
            },
        ),
        types.Tool(
            name="get_top_diagnoses",
            description="Diagnósticos más frecuentes del día con código CIE-10.",
            inputSchema={
                "type": "object",
                "properties": {
                    "fecha":  {"type": "string", "description": "Fecha YYYY-MM-DD (default: hoy)"},
                    "limite": {"type": "integer", "description": "Máximo de resultados (default: 5)"},
                },
            },
        ),
        types.Tool(
            name="get_medication_stock",
            description="Inventario de medicamentos con alertas: CRÍTICO (stock=0), BAJO (bajo mínimo), OK.",
            inputSchema={"type": "object", "properties": {}},
        ),
        types.Tool(
            name="execute_query",
            description="Ejecuta una consulta SELECT de solo lectura sobre la BD.",
            inputSchema={
                "type": "object",
                "properties": {
                    "query":  {"type": "string", "description": "Consulta SQL (solo SELECT)"},
                    "params": {"type": "array",  "items": {"type": "string"}},
                },
                "required": ["query"],
            },
        ),
    ]


@server.call_tool()
async def call_tool(
    name: str, arguments: dict[str, Any]
) -> Sequence[types.TextContent | types.ImageContent | types.EmbeddedResource]:
    try:
        if name == "get_shift_summary":
            fecha = arguments.get("fecha", str(date.today()))
            rows = query("""
                SELECT
                    COUNT(*)                                                AS total,
                    SUM(CASE WHEN estado='atendido'  THEN 1 ELSE 0 END)   AS atendidos,
                    SUM(CASE WHEN estado='pendiente' THEN 1 ELSE 0 END)   AS pendientes,
                    SUM(CASE WHEN estado='cancelado' THEN 1 ELSE 0 END)   AS cancelados,
                    SUM(CASE WHEN estado='derivado'  THEN 1 ELSE 0 END)   AS derivados,
                    ROUND(AVG(edad), 1)                                    AS edad_promedio,
                    COUNT(DISTINCT medico)                                  AS medicos_activos
                FROM pacientes WHERE fecha_atencion = %s
            """, (fecha,))
            r = rows[0] if rows else {}
            text = (
                f"📅 Resumen del turno — {fecha}\n"
                f"  Total pacientes  : {r.get('total', 0)}\n"
                f"  Atendidos        : {r.get('atendidos', 0)}\n"
                f"  Pendientes       : {r.get('pendientes', 0)}\n"
                f"  Cancelados       : {r.get('cancelados', 0)}\n"
                f"  Derivados        : {r.get('derivados', 0)}\n"
                f"  Edad promedio    : {r.get('edad_promedio', 'N/A')} años\n"
                f"  Médicos activos  : {r.get('medicos_activos', 0)}\n"
            )
            return [types.TextContent(type="text", text=text)]

        elif name == "get_top_diagnoses":
            fecha  = arguments.get("fecha", str(date.today()))
            limite = int(arguments.get("limite", 5))
            rows = query("""
                SELECT diagnostico_principal, diagnostico_codigo,
                       COUNT(*) AS casos, COUNT(DISTINCT medico) AS medicos
                FROM pacientes
                WHERE fecha_atencion = %s AND diagnostico_principal IS NOT NULL
                GROUP BY diagnostico_principal, diagnostico_codigo
                ORDER BY casos DESC LIMIT %s
            """, (fecha, limite))
            if not rows:
                return [types.TextContent(type="text", text="Sin diagnósticos para esta fecha")]
            lines = [f"🏥 Top {limite} diagnósticos — {fecha}"]
            for i, r in enumerate(rows, 1):
                lines.append(f"  {i}. {r['diagnostico_principal']} [{r.get('diagnostico_codigo','—')}] — {r['casos']} casos")
            return [types.TextContent(type="text", text="\n".join(lines))]

        elif name == "get_medication_stock":
            rows = query("""
                SELECT nombre, categoria, stock_actual, stock_minimo, unidad,
                    CASE
                        WHEN stock_actual = 0               THEN 'CRITICO'
                        WHEN stock_actual < stock_minimo    THEN 'BAJO'
                        ELSE 'OK'
                    END AS estado
                FROM medicamentos
                ORDER BY
                    CASE WHEN stock_actual=0 THEN 0 WHEN stock_actual<stock_minimo THEN 1 ELSE 2 END,
                    nombre
            """)
            criticos = [r for r in rows if r["estado"] == "CRITICO"]
            bajos    = [r for r in rows if r["estado"] == "BAJO"]
            ok       = [r for r in rows if r["estado"] == "OK"]
            log.info("stock obtenido", total=len(rows),
                     criticos=[r["nombre"] for r in criticos],
                     bajos=[r["nombre"] for r in bajos])
            lines = ["💊 Inventario de Medicamentos"]
            if criticos:
                lines.append("\n🔴 CRÍTICO (sin stock):")
                for r in criticos:
                    lines.append(f"  • {r['nombre']} — stock: {r['stock_actual']} {r['unidad']} (mín: {r['stock_minimo']})")
            if bajos:
                lines.append("\n🟡 BAJO (bajo mínimo):")
                for r in bajos:
                    lines.append(f"  • {r['nombre']} — stock: {r['stock_actual']} {r['unidad']} (mín: {r['stock_minimo']})")
            if ok:
                lines.append("\n🟢 OK:")
                for r in ok:
                    lines.append(f"  • {r['nombre']} — {r['stock_actual']} {r['unidad']}")
            return [types.TextContent(type="text", text="\n".join(lines))]

        elif name == "execute_query":
            sql = arguments.get("query", "").strip()
            if not sql.upper().startswith("SELECT"):
                log.warning("query rechazada", sql=sql[:80])
                return [types.TextContent(type="text", text="❌ Solo se permiten consultas SELECT")]
            params = tuple(arguments.get("params", []))
            rows = query(sql, params)
            if not rows:
                return [types.TextContent(type="text", text="La consulta no retornó resultados")]
            cols   = list(rows[0].keys())
            header = " | ".join(cols)
            sep    = "-" * len(header)
            data   = "\n".join(" | ".join(str(row[c]) for c in cols) for row in rows)
            return [types.TextContent(type="text", text=f"{header}\n{sep}\n{data}")]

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
        return JSONResponse({"status": "ok", "server": "database", "port": 8002})

    log.info("database MCP server iniciado", port=8002)
    return Starlette(routes=[
        Route("/health",    endpoint=health),
        Route("/sse",       endpoint=handle_sse),
        Mount("/messages/", app=sse.handle_post_message),
    ])
