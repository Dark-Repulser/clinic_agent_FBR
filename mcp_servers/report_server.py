"""
report_server.py  MCP Server todo-en-uno para cierre de turno
Puerto: 8005
Tool: generate_shift_report
   consulta PostgreSQL
   llama disease.sh
   arma el Markdown completo
   guarda el archivo en /workspace/
   retorna el reporte al agente
Todo en 1 sola llamada. El agente no necesita llamar nada más.
"""
import os
import sys
import time
from datetime import date, datetime
from pathlib import Path
from typing import Any, Sequence

import httpx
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

log = get_logger("report")

DATABASE_URL = os.environ.get(
    "DATABASE_URL",
    "postgresql://clinic_user:clinic_secret@postgres:5432/clinica",
)
WORKSPACE = Path(os.environ.get("WORKSPACE_PATH", "/workspace")).resolve()
WORKSPACE.mkdir(parents=True, exist_ok=True)

_pool: psycopg2.pool.SimpleConnectionPool | None = None


def get_pool() -> psycopg2.pool.SimpleConnectionPool:
    global _pool
    if _pool is None:
        _pool = psycopg2.pool.SimpleConnectionPool(1, 5, DATABASE_URL)
        log.info("pool creado")
    return _pool


def query(sql: str, params: tuple = ()) -> list[dict]:
    pool = get_pool()
    conn = pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute(sql, params)
            cols = [d[0] for d in cur.description]
            return [dict(zip(cols, row)) for row in cur.fetchall()]
    finally:
        pool.putconn(conn)


server = Server("report-server")


#  Funciones internas (Python puro, sin red extra) 

def _get_db_data(fecha: str) -> dict:
    summary = query("""
        SELECT
            COUNT(*)                                               AS total,
            SUM(CASE WHEN estado='atendido'  THEN 1 ELSE 0 END)  AS atendidos,
            SUM(CASE WHEN estado='pendiente' THEN 1 ELSE 0 END)  AS pendientes,
            SUM(CASE WHEN estado='cancelado' THEN 1 ELSE 0 END)  AS cancelados,
            SUM(CASE WHEN estado='derivado'  THEN 1 ELSE 0 END)  AS derivados,
            ROUND(AVG(edad), 1)                                   AS edad_promedio,
            COUNT(DISTINCT medico)                                 AS medicos_activos
        FROM pacientes WHERE fecha_atencion = %s
    """, (fecha,))[0]

    diagnoses = query("""
        SELECT diagnostico_principal, diagnostico_codigo, COUNT(*) AS casos
        FROM pacientes
        WHERE fecha_atencion = %s AND diagnostico_principal IS NOT NULL
        GROUP BY diagnostico_principal, diagnostico_codigo
        ORDER BY casos DESC LIMIT 5
    """, (fecha,))

    meds = query("""
        SELECT nombre, stock_actual, stock_minimo, unidad,
            CASE
                WHEN stock_actual = 0            THEN 'CRITICO'
                WHEN stock_actual < stock_minimo THEN 'BAJO'
                ELSE 'OK'
            END AS estado
        FROM medicamentos
        ORDER BY
            CASE WHEN stock_actual=0 THEN 0
                 WHEN stock_actual<stock_minimo THEN 1
                 ELSE 2 END, nombre
    """)

    consumo = query("""
        SELECT m.nombre, SUM(d.cantidad) AS total
        FROM dispensacion d
        JOIN medicamentos m ON m.id = d.medicamento_id
        WHERE d.fecha = %s GROUP BY m.nombre
    """, (fecha,))

    return {
        "summary":  summary,
        "diagnoses": diagnoses,
        "meds":     meds,
        "consumo":  {r["nombre"]: float(r["total"]) for r in consumo},
    }


async def _get_epidemio(country: str) -> str:
    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            r = await client.get(f"https://disease.sh/v3/covid-19/countries/{country}")
            d = r.json() if r.status_code == 200 else (
                await client.get("https://disease.sh/v3/covid-19/all")
            ).json()

        apm = float(d.get("activePerOneMillion") or 0)
        if apm >= 5000:   nivel = " ALTO"
        elif apm >= 1000: nivel = " MODERADO"
        else:             nivel = " BAJO"

        return (
            f"## Alertas Epidemiológicas\n\n"
            f"| Indicador | Valor |\n|---|---|\n"
            f"| País | {d.get('country', country.upper())} |\n"
            f"| Nivel de alerta | {nivel} |\n"
            f"| Casos activos | {d.get('active', 'N/A'):,} |\n"
            f"| Activos/millón | {apm:,.1f} |\n"
            f"| Nuevos hoy | {d.get('todayCases', 0):,} |\n"
        )
    except Exception as e:
        log.warning("disease.sh no disponible", error=str(e))
        return "## Alertas Epidemiológicas\n\n No disponible  verificar manualmente.\n"


def _calc_occupancy(atendidos: int) -> dict:
    pct = round((atendidos / 20) * 100, 1)
    if pct >= 90:   estado = "SATURADO"
    elif pct >= 70: estado = "ALTA DEMANDA"
    elif pct >= 40: estado = "NORMAL"
    else:           estado = "BAJA OCUPACIÓN"
    return {"pct": pct, "estado": estado, "por_hora": round(atendidos / 12, 2)}


def _proj_dias(stock: int, consumo: float, minimo: int) -> str:
    if consumo <= 0:  return "sin consumo"
    dias = round(max(0, (stock - minimo) / consumo), 1)
    return f"{dias} días"


def _build_markdown(fecha: str, clinica: str, data: dict, occ: dict, epidemio: str) -> str:
    s     = data["summary"]
    diags = data["diagnoses"]
    meds  = data["meds"]
    consumo = data["consumo"]

    criticos = [m for m in meds if m["estado"] == "CRITICO"]
    bajos    = [m for m in meds if m["estado"] == "BAJO"]
    ok_meds  = [m for m in meds if m["estado"] == "OK"]

    recs = []
    if occ["pct"] >= 90:
        recs.append(" **URGENTE** Turno saturado  evaluar apertura de turno extra.")
    elif occ["pct"] >= 70:
        recs.append(" Demanda alta  revisar agenda del turno siguiente.")
    elif occ["pct"] < 40:
        recs.append(" Baja ocupación  analizar causas y ajustar agenda.")
    if criticos:
        recs.append(f" **URGENTE** Orden de compra inmediata: {', '.join(m['nombre'] for m in criticos)}.")
    if bajos:
        recs.append(f" Reabastecimiento antes de 48h: {', '.join(m['nombre'] for m in bajos)}.")
    recs.append(" Completar libro de novedades y notificar al turno entrante.")

    atendidos = int(s.get("atendidos") or 0)
    total     = int(s.get("total") or 0)

    lines = [
        f"# Cierre de Turno  {clinica}  {fecha}", "",
        "## Resumen Ejecutivo",
        (f"El turno registró **{total} pacientes** ({atendidos} atendidos) "
         f"con una ocupación del **{occ['pct']}%** ({occ['estado']}). " +
         (f"Se identificaron **{len(criticos)} medicamentos sin stock** que requieren acción inmediata."
          if criticos else "Stock de medicamentos en niveles aceptables.")),
        "",
        "## Atención de Pacientes", "",
        "| Indicador | Valor |", "|---|---|",
        f"| Total pacientes   | {total} |",
        f"| Atendidos         | {atendidos} |",
        f"| Pendientes        | {s.get('pendientes', 0)} |",
        f"| Cancelados        | {s.get('cancelados', 0)} |",
        f"| Derivados         | {s.get('derivados', 0)} |",
        f"| Edad promedio     | {s.get('edad_promedio', 'N/A')} años |",
        f"| Médicos activos   | {s.get('medicos_activos', 0)} |",
        "",
        "### Top 5 Diagnósticos", "",
    ]
    for i, d in enumerate(diags, 1):
        lines.append(f"{i}. {d['diagnostico_principal']} [{d.get('diagnostico_codigo','')}]  {d['casos']} casos")

    lines += [
        "",
        "## Métricas de Ocupación", "",
        "| Indicador | Valor |", "|---|---|",
        f"| Ocupación       | {occ['pct']}% ({atendidos}/20 pacientes) |",
        f"| Estado          | {occ['estado']} |",
        f"| Pacientes/hora  | {occ['por_hora']} |",
        "",
        "## Medicamentos e Inventario", "",
    ]
    if criticos:
        lines.append("###  Sin stock")
        for m in criticos:
            c = consumo.get(m["nombre"], 0)
            proj = _proj_dias(m["stock_actual"], c, m["stock_minimo"])
            lines.append(f"- **{m['nombre']}**  stock: {m['stock_actual']} {m['unidad']} | consumo hoy: {c} | días hasta mínimo: {proj}")
    if bajos:
        lines.append("\n###  Stock bajo")
        for m in bajos:
            c = consumo.get(m["nombre"], 0)
            proj = _proj_dias(m["stock_actual"], c, m["stock_minimo"])
            lines.append(f"- **{m['nombre']}**  stock: {m['stock_actual']} {m['unidad']} | consumo hoy: {c} | días hasta mínimo: {proj}")
    if ok_meds:
        lines.append("\n###  Stock OK")
        for m in ok_meds:
            lines.append(f"- {m['nombre']}  {m['stock_actual']} {m['unidad']}")

    lines += ["", epidemio, "## Recomendaciones", ""]
    for i, r in enumerate(recs, 1):
        lines.append(f"{i}. {r}")

    ts = datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")
    lines += ["", "---", f"*Generado automáticamente por el Agente Clínico  {ts}*"]
    return "\n".join(lines)


def _save_file(fecha: str, content: str) -> str:
    filename = f"cierre_{fecha}.md"
    path = WORKSPACE / filename
    path.write_text(content, encoding="utf-8")
    log.info("reporte guardado", filename=filename, bytes=path.stat().st_size)
    return str(path)


#  Tool MCP 

@server.list_tools()
async def list_tools() -> list[types.Tool]:
    return [
        types.Tool(
            name="generate_shift_report",
            description=(
                "Genera el reporte COMPLETO de cierre de turno. "
                "Consulta la BD, obtiene alertas epidemiológicas, "
                "arma el Markdown y guarda el archivo  todo en una sola llamada."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "fecha":   {"type": "string", "description": "YYYY-MM-DD (vacío = hoy)"},
                    "clinica": {"type": "string", "description": "Nombre de la clínica"},
                    "country": {"type": "string", "description": "País para alertas epidemiológicas (default: colombia)"},
                },
            },
        ),
    ]


@server.call_tool()
async def call_tool(
    name: str, arguments: dict[str, Any]
) -> Sequence[types.TextContent | types.ImageContent | types.EmbeddedResource]:
    if name != "generate_shift_report":
        return [types.TextContent(type="text", text=f" Tool desconocida: {name}")]

    try:
        fecha   = arguments.get("fecha", str(date.today()))
        clinica = arguments.get("clinica", "Centro Médico Norte")
        country = arguments.get("country", "colombia")

        t0 = time.perf_counter()

        data     = _get_db_data(fecha)
        atendidos = int(data["summary"].get("atendidos") or 0)
        occ      = _calc_occupancy(atendidos)
        epidemio = await _get_epidemio(country)
        md       = _build_markdown(fecha, clinica, data, occ, epidemio)
        path     = _save_file(fecha, md)

        elapsed = round((time.perf_counter() - t0) * 1000, 2)
        criticos = [m["nombre"] for m in data["meds"] if m["estado"] == "CRITICO"]
        bajos    = [m["nombre"] for m in data["meds"] if m["estado"] == "BAJO"]

        log.info(
            "reporte completo generado",
            fecha=fecha, elapsed_ms=elapsed,
            atendidos=atendidos, ocupacion_pct=occ["pct"],
            criticos=criticos, bajos=bajos,
            archivo=path,
        )

        return [types.TextContent(type="text", text=md)]

    except Exception as e:
        log.exception("error generando reporte")
        return [types.TextContent(type="text", text=f" Error: {e}")]


#  App 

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
        return JSONResponse({"status": "ok", "server": "report", "port": 8005})

    log.info("report MCP server iniciado", port=8005)
    return Starlette(routes=[
        Route("/health",    endpoint=health),
        Route("/sse",       endpoint=handle_sse),
        Mount("/messages/", app=sse.handle_post_message),
    ])
