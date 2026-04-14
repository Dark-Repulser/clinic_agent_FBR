# 🏥 Agente de Cierre de Turno Clínico

Agente de IA construido con **Google ADK** que automatiza el cierre de turno diario de clínicas ambulatorias. Con un solo prompt en lenguaje natural, el agente consulta la base de datos, APIs externas, calcula métricas y genera un reporte completo en Markdown.

**Hecho por David Romero** 🤍

---

## 📐 Arquitectura

```
┌─────────────────────────────────────────────────────────────┐
│                     Docker Network                          │
│                                                             │
│  ┌─────────────┐    ┌──────────────────┐   ┌────────────┐  │
│  │  PostgreSQL  │    │   MCP Servers    │   │ ADK Agent  │  │
│  │   :5432     │◄───│   (contenedor    │◄──│   :8000    │  │
│  │             │    │   separado)      │   │            │  │
│  └─────────────┘    │                  │   └────────────┘  │
│                     │  :8001 filesystem│                   │
│                     │  :8002 database  │                   │
│                     │  :8003 api       │                   │
│                     │  :8004 calculator│                   │
│                     └──────────────────┘                   │
└─────────────────────────────────────────────────────────────┘
```

El agente se comunica con los MCP servers via **SSE (Server-Sent Events)** sobre HTTP — esto permite correrlos en contenedores separados. Cada servidor expone:
- `GET /health` — usado por Docker para el healthcheck
- `GET /sse`    — canal de comunicación MCP
- `POST /messages/` — mensajes MCP

**Orden de arranque garantizado:** `postgres (healthy) → mcp-servers (healthy) → agent`

---

## 🗂 Estructura del Proyecto

```
clinic-agent/
├── agent/
│   ├── __init__.py            # Exporta root_agent para adk web
│   └── agent.py               # Agente ADK — conecta a MCPs via SSE
│
├── mcp_servers/
│   ├── filesystem_server.py   # Puerto 8001 — write/read/list archivos
│   ├── database_server.py     # Puerto 8002 — consultas PostgreSQL
│   ├── api_server.py          # Puerto 8003 — alertas disease.sh
│   ├── calculator_server.py   # Puerto 8004 — métricas clínicas
│   └── run_servers.py         # Arranca los 4 servidores en paralelo
│
├── tests/
│   └── test_agent.py          # 25+ tests automatizados
│
├── use_cases/
│   └── cierre_turno.md        # Documentación del caso práctico
│
├── workspace/                 # Reportes generados (montado en Docker)
├── logs/                      # Logs JSON persistidos (montado en Docker)
├── logger.py                  # Módulo de logging estructurado JSON
├── schema.sql                 # Esquema PostgreSQL + datos de prueba
├── Dockerfile                 # Imagen del agente ADK
├── Dockerfile.mcp             # Imagen de los MCP servers
├── docker-compose.yml         # Orquestación completa
├── requirements.txt           # Deps del agente (google-adk)
├── requirements.mcp.txt       # Deps de MCP servers (mcp, psycopg2, uvicorn)
└── .env.example               # Plantilla de variables de entorno
```

---

## 🔧 Stack Tecnológico

| Componente | Elección | Razón |
|---|---|---|
| Framework agente | Google ADK | Requerimiento obligatorio |
| LLM | Gemini 2.5 Flash | Nativo en ADK, function calling robusto, free tier real |
| Base de datos | PostgreSQL 16 | Estándar producción, concurrencia real |
| API externa | disease.sh | Pública, gratuita, sin API key |
| Transporte MCP | SSE (HTTP) | Permite contenedores separados |
| Contenedor | Docker + Compose | Entorno reproducible |
| Logging | JSON estructurado | Trazabilidad completa por componente |

---

## ✅ Requisitos Previos

- **Docker** y **Docker Compose** instalados
- **Google API Key** gratuita → [aistudio.google.com/apikey](https://aistudio.google.com/apikey)
  - Crear cuenta → "Get API Key" → "Create API key"
  - Si tienes problemas de cuota: david_romerom@cun.edu.co / 3045953836

---

## 🚀 Instalación y Ejecución — Paso a Paso

### Paso 1 — Clonar / descomprimir el proyecto

```bash
# Si descargaste el .zip, descomprimir y entrar al directorio
unzip clinic-agent.zip
cd clinic-agent
```

### Paso 2 — Configurar variables de entorno

```bash
# Linux / Mac
cp .env.example .env

# Windows PowerShell
Copy-Item .env.example .env
```

Editar `.env` y poner tu Google API Key:

```env
GOOGLE_API_KEY=AIzaSy...tu_clave_aqui...
MODEL=gemini-2.5-flash
DB_PASSWORD=clinic_secret
LOG_LEVEL=INFO
```

### Paso 3 — Crear carpetas de salida

```bash
# Linux / Mac
mkdir -p logs workspace

# Windows PowerShell
mkdir logs, workspace
```

### Paso 4 — Construir y levantar los servicios

```bash
docker-compose up -d --build
```

Este comando:
1. Construye la imagen del agente (`Dockerfile`)
2. Construye la imagen de los MCP servers (`Dockerfile.mcp`)
3. Arranca PostgreSQL y espera a que esté listo
4. Arranca los 4 MCP servers y espera a que pasen el healthcheck
5. Arranca el agente ADK cuando todo está listo

### Paso 5 — Verificar que todo está corriendo

```bash
docker-compose ps
```

Deberías ver los 3 servicios con estado `healthy` o `running`:

```
NAME              STATUS
clinic_postgres   Up (healthy)
clinic_mcp        Up (healthy)
clinic_agent      Up
```

Si `clinic_mcp` no llega a `healthy`, revisar los logs:
```bash
docker-compose logs mcp-servers
```

### Paso 6 — Abrir la interfaz web

Abrir en el navegador:

```
http://localhost:8000
```

### Paso 7 — Ejecutar el caso práctico

En el chat de la UI, escribir:

```
Genera el cierre del turno de hoy para la clínica Centro Médico Norte
```

El agente ejecutará automáticamente ~8 tool calls y generará el reporte.

### Paso 8 — Ver el reporte generado

El reporte aparece en tu PC directamente:

```bash
# Linux / Mac
cat workspace/cierre_$(date +%F).md

# Windows PowerShell
Get-Content workspace\cierre_2026-04-10.md
```

---

## 🧪 Ejecutar Tests

```bash
# Todos los tests
docker exec -it clinic_agent python -m pytest tests/test_agent.py -v

# Con detalle de errores
docker exec -it clinic_agent python -m pytest tests/test_agent.py -v --tb=short

# Solo un grupo de tests
docker exec -it clinic_agent python -m pytest tests/test_agent.py -v -k "Calculator"
docker exec -it clinic_agent python -m pytest tests/test_agent.py -v -k "Database"
docker exec -it clinic_agent python -m pytest tests/test_agent.py -v -k "Filesystem"
```

---

## 🛠 MCP Servers — Detalle

### filesystem_server (puerto 8001)

Operaciones de archivos sandboxed en `/workspace/`. Bloquea path traversal.

| Tool | Descripción |
|---|---|
| `write_file(filename, content)` | Guarda un archivo en /workspace/ |
| `read_file(filename)` | Lee un archivo existente |
| `list_files()` | Lista todos los archivos del workspace |

### database_server (puerto 8002)

Consultas PostgreSQL. Solo permite `SELECT` en `execute_query`.

| Tool | Descripción |
|---|---|
| `get_shift_summary(fecha?)` | Resumen del turno: totales por estado |
| `get_top_diagnoses(fecha?, limite?)` | Diagnósticos más frecuentes con CIE-10 |
| `get_medication_stock()` | Inventario con alertas CRÍTICO / BAJO / OK |
| `execute_query(query, params?)` | SELECT libre (solo lectura) |

### api_server (puerto 8003)

Alertas epidemiológicas sin API key.

| Tool | Descripción |
|---|---|
| `get_health_alerts(country?)` | Casos activos, nivel de alerta, datos de disease.sh |

### calculator_server (puerto 8004)

Métricas clínicas y proyecciones. División por cero protegida.

| Tool | Descripción |
|---|---|
| `calculate_occupancy(atendidos, capacidad?, horas?)` | % ocupación, pacientes/hora, estado |
| `project_stock(medicamento, stock_actual, consumo_diario, stock_minimo?)` | Días hasta stock mínimo |
| `generate_recommendations(ocupacion_pct, criticos?, bajos?, nivel_epidemico?)` | Recomendaciones operativas priorizadas |

---

## 📋 Logging Estructurado JSON

Cada línea de log es un objeto JSON independiente:

```json
{
  "timestamp": "2026-04-10T14:23:01.482Z",
  "level": "INFO",
  "logger": "database",
  "pid": 42,
  "message": "stock de medicamentos obtenido",
  "total": 10,
  "criticos": ["Losartán 50mg"],
  "bajos": ["Ibuprofeno 400mg"]
}
```

### Ver logs en tiempo real

```bash
# Agente
docker-compose logs -f agent

# MCP servers
docker-compose logs -f mcp-servers

# Archivo en tu PC — pretty print
tail -f logs/agent.log | python -m json.tool

# Solo errores
tail -f logs/mcp.log | grep '"level":"ERROR"'

# Por componente
tail -f logs/mcp.log | grep '"logger":"database"'
```

---

## 🗄 Conectarse a PostgreSQL Directamente

```
Host:     localhost
Port:     5432
Database: clinica
User:     clinic_user
Password: clinic_secret
```

```bash
# Ver pacientes de hoy
docker exec clinic_postgres psql -U clinic_user -d clinica \
  -c "SELECT nombre, diagnostico_principal, estado FROM pacientes WHERE fecha_atencion = CURRENT_DATE;"

# Ver stock de medicamentos
docker exec clinic_postgres psql -U clinic_user -d clinica \
  -c "SELECT nombre, stock_actual, stock_minimo FROM medicamentos ORDER BY stock_actual;"
```

---

## 🔍 Verificar MCP Servers Manualmente

Cada servidor expone un endpoint `/health`:

```bash
curl http://localhost:8001/health   # filesystem
curl http://localhost:8002/health   # database
curl http://localhost:8003/health   # api
curl http://localhost:8004/health   # calculator
```

Respuesta esperada:
```json
{"status": "ok", "server": "filesystem", "port": 8001}
```

---

## ⚙️ Variables de Entorno

| Variable | Default | Descripción |
|---|---|---|
| `GOOGLE_API_KEY` | — | **Obligatoria.** Clave de Google AI Studio |
| `MODEL` | `gemini-2.5-flash` | Modelo Gemini a usar |
| `DB_PASSWORD` | `clinic_secret` | Contraseña de PostgreSQL |
| `LOG_LEVEL` | `INFO` | `DEBUG` \| `INFO` \| `WARNING` \| `ERROR` |
| `LOG_FILE` | — | Si se define, también escribe logs a archivo |

---

## 🔄 Comandos Útiles

```bash
# Reconstruir solo un servicio
docker-compose up -d --build mcp-servers

# Ver logs de todos los servicios
docker-compose logs -f

# Reiniciar solo el agente
docker-compose restart agent

# Bajar y conservar datos de PostgreSQL
docker-compose down

# Reset completo (borra la BD)
docker-compose down -v

# Inspeccionar la red interna
docker network inspect clinic-agent_default
```

---

## 🐛 Solución de Problemas

**`clinic_mcp` nunca llega a `healthy`**
```bash
docker-compose logs mcp-servers
# Revisar si PostgreSQL está accesible desde el contenedor MCP
docker exec clinic_mcp python -c "import psycopg2; psycopg2.connect('postgresql://clinic_user:clinic_secret@postgres:5432/clinica'); print('OK')"
```

**El agente no encuentra las herramientas MCP**
```bash
# Verificar que los servidores SSE responden
docker exec clinic_agent curl -s http://mcp-servers:8001/health
docker exec clinic_agent curl -s http://mcp-servers:8002/health
```

**Error de cuota en Google API**
- Contactar: david_romerom@cun.edu.co o al 3045953836
- Cambiar a `MODEL=gemini-2.0-flash` en el `.env` (consume menos tokens)

**Puerto 8000 ocupado**
```bash
# Cambiar el puerto del agente en docker-compose.yml
ports:
  - "8080:8000"   # usar http://localhost:8080
```

---

## 📦 Puntos Bonus Implementados

- ✅ Docker funcional con 3 contenedores separados
- ✅ MCP servers en contenedor independiente con SSE transport
- ✅ Healthchecks con orden de arranque garantizado
- ✅ Implementación asíncrona completa (asyncio + uvicorn)
- ✅ 4 MCP servers con utilidad real
- ✅ ADK Web UI en http://localhost:8000
- ✅ Logging estructurado JSON con trazabilidad por componente
- ✅ Anti path-traversal en filesystem server
- ✅ Anti SQL-injection en database server (params separados + solo SELECT)
- ✅ Fallback graceful si disease.sh no responde
- ✅ División por cero protegida en calculator server
- ✅ 25+ tests automatizados con mocks
