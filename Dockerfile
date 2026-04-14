# ── Agente ADK con GPT-4o ──────────────────────────────────────
FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY logger.py .
COPY agent/ ./agent/

EXPOSE 8000

# Igual que antes — la UI de ADK no cambia
CMD ["adk", "web", "/app", "--host", "0.0.0.0", "--port", "8000"]
