"""
agent.py  Agente Clínico con Google ADK + GPT-4o via LiteLLM
1 sola tool  1 solo proceso visible en la UI.
"""
import os
import sys

sys.path.insert(0, "/app")

from mcp import ClientSession
from mcp.client.sse import sse_client
from google.adk.agents import Agent

from logger import get_logger

log = get_logger("agent")

MCP_HOST = os.environ.get("MCP_HOST", "mcp-servers")
MODEL     = os.environ.get("MODEL", "gemini-2.5-flash")

log.info("inicializando agente clínico", model=MODEL, mcp_host=MCP_HOST)


async def _call(port: int, tool: str, args: dict) -> str:
    url = f"http://{MCP_HOST}:{port}/sse"
    try:
        async with sse_client(url) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                result = await session.call_tool(tool, args)
                texts = [b.text for b in result.content if hasattr(b, "text")]
                return "\n".join(texts) if texts else "(sin respuesta)"
    except Exception as e:
        log.error("error en tool", port=port, tool=tool, error=str(e))
        return f" Error al llamar '{tool}': {e}"


#  1 sola tool 

async def generate_shift_report(
    fecha: str = "",
    clinica: str = "Centro Médico Norte",
    country: str = "colombia",
) -> str:
    """
    Genera el reporte COMPLETO de cierre de turno en una sola llamada.
    Internamente consulta la base de datos, obtiene alertas epidemiológicas,
    calcula métricas y guarda el archivo en /workspace/ automáticamente.
    Parámetro fecha: YYYY-MM-DD (vacío = hoy).
    """
    log.info("tool:generate_shift_report", fecha=fecha, clinica=clinica)
    args: dict = {"clinica": clinica, "country": country}
    if fecha:
        args["fecha"] = fecha
    return await _call(8005, "generate_shift_report", args)


#  Instrucción y agente 

INSTRUCTION = """
Eres un asistente especializado en gestión clínica ambulatoria.

## Cómo generar el cierre de turno

Cuando te pidan el cierre de turno, llama generate_shift_report() UNA SOLA VEZ.
Esa función hace todo internamente:
- Consulta la base de datos (pacientes, diagnósticos, medicamentos)
- Obtiene alertas epidemiológicas
- Calcula métricas de ocupación y proyecciones de stock
- Guarda el archivo automáticamente en /workspace/

Después de recibirla, muestra el reporte completo al usuario.

## Reglas
- SOLO 1 tool call por solicitud de cierre de turno.
- No llames ninguna otra herramienta.
- Responde siempre en español.
"""

root_agent = Agent(
    name="clinic_shift_agent",
    model=MODEL,
    description="Agente de cierre de turno clínico. 1 tool call, reporte completo.",
    instruction=INSTRUCTION,
    tools=[generate_shift_report],
)

log.info("agente listo", model=MODEL, tools=1)
