"""
test_agent.py — Tests para los MCP servers del Agente Clínico
Ejecutar: docker exec -it clinic_agent python -m pytest tests/test_agent.py -v
"""
import asyncio
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

# Añadir paths para importar los módulos
sys.path.insert(0, "/app")
sys.path.insert(0, "/app/mcp_servers")


# ── Helpers ───────────────────────────────────────────────────────────────────

def run(coro):
    """Ejecuta una corrutina en el event loop."""
    return asyncio.get_event_loop().run_until_complete(coro)


# ─────────────────────────────────────────────────────────────────────────────
# FILESYSTEM SERVER
# ─────────────────────────────────────────────────────────────────────────────

class TestFilesystemServer:

    def setup_method(self):
        self.tmp = tempfile.mkdtemp()
        os.environ["WORKSPACE_PATH"] = self.tmp
        # Re-importar para que tome el nuevo WORKSPACE_PATH
        import importlib
        import mcp_servers.filesystem_server as fs
        importlib.reload(fs)
        self.fs = fs

    def test_write_and_read_file(self):
        from mcp_servers.filesystem_server import call_tool
        result = run(call_tool("write_file", {"filename": "test.txt", "content": "hola mundo"}))
        assert "guardado" in result[0].text.lower()

        result = run(call_tool("read_file", {"filename": "test.txt"}))
        assert result[0].text == "hola mundo"

    def test_list_files_empty(self):
        # workspace vacío (nuevo tmp)
        import tempfile, importlib, mcp_servers.filesystem_server as fs
        tmp2 = tempfile.mkdtemp()
        os.environ["WORKSPACE_PATH"] = tmp2
        importlib.reload(fs)
        result = run(fs.call_tool("list_files", {}))
        assert "vacío" in result[0].text.lower() or "no hay" in result[0].text.lower()

    def test_path_traversal_blocked(self):
        from mcp_servers.filesystem_server import _safe_path
        with pytest.raises(ValueError, match="Acceso denegado"):
            _safe_path("../../etc/passwd")

    def test_write_creates_nested_dirs(self):
        from mcp_servers.filesystem_server import call_tool
        result = run(call_tool("write_file", {"filename": "subdir/report.md", "content": "# Test"}))
        assert "guardado" in result[0].text.lower()

    def test_read_nonexistent_file(self):
        from mcp_servers.filesystem_server import call_tool
        result = run(call_tool("read_file", {"filename": "no_existe.txt"}))
        assert "no encontrado" in result[0].text.lower()

    def test_unknown_tool(self):
        from mcp_servers.filesystem_server import call_tool
        result = run(call_tool("delete_file", {}))
        assert "desconocida" in result[0].text.lower()


# ─────────────────────────────────────────────────────────────────────────────
# CALCULATOR SERVER
# ─────────────────────────────────────────────────────────────────────────────

class TestCalculatorServer:

    def test_occupancy_normal(self):
        from mcp_servers.calculator_server import call_tool
        result = run(call_tool("calculate_occupancy", {
            "pacientes_atendidos": 10,
            "capacidad_diaria": 20,
            "horas_turno": 12,
        }))
        assert "50.0%" in result[0].text

    def test_occupancy_saturated(self):
        from mcp_servers.calculator_server import call_tool
        result = run(call_tool("calculate_occupancy", {
            "pacientes_atendidos": 19,
            "capacidad_diaria": 20,
        }))
        assert "SATURADO" in result[0].text

    def test_occupancy_zero_capacity_error(self):
        from mcp_servers.calculator_server import call_tool
        result = run(call_tool("calculate_occupancy", {
            "pacientes_atendidos": 5,
            "capacidad_diaria": 0,
        }))
        assert "❌" in result[0].text

    def test_project_stock_ok(self):
        from mcp_servers.calculator_server import call_tool
        result = run(call_tool("project_stock", {
            "medicamento": "Paracetamol",
            "stock_actual": 200,
            "consumo_diario": 10,
            "stock_minimo": 50,
        }))
        assert "15.0 días" in result[0].text
        assert "SUFICIENTE" in result[0].text

    def test_project_stock_critico(self):
        from mcp_servers.calculator_server import call_tool
        result = run(call_tool("project_stock", {
            "medicamento": "Losartán",
            "stock_actual": 0,
            "consumo_diario": 5,
        }))
        assert "SIN STOCK" in result[0].text

    def test_project_stock_no_consumption(self):
        from mcp_servers.calculator_server import call_tool
        result = run(call_tool("project_stock", {
            "medicamento": "TestMed",
            "stock_actual": 50,
            "consumo_diario": 0,
        }))
        assert "Sin consumo" in result[0].text

    def test_recommendations_with_criticals(self):
        from mcp_servers.calculator_server import call_tool
        result = run(call_tool("generate_recommendations", {
            "ocupacion_pct": 95,
            "medicamentos_criticos": ["Losartán", "Insulina"],
            "medicamentos_bajos": ["Ibuprofeno"],
            "nivel_alerta_epidemico": "ALTO",
        }))
        text = result[0].text
        assert "URGENTE" in text
        assert "Losartán" in text
        assert "epidémica" in text.lower()

    def test_recommendations_low_occupancy(self):
        from mcp_servers.calculator_server import call_tool
        result = run(call_tool("generate_recommendations", {
            "ocupacion_pct": 20,
        }))
        assert "Baja ocupación" in result[0].text

    def test_recommendations_always_has_novedades(self):
        from mcp_servers.calculator_server import call_tool
        result = run(call_tool("generate_recommendations", {"ocupacion_pct": 60}))
        assert "novedades" in result[0].text.lower()


# ─────────────────────────────────────────────────────────────────────────────
# API SERVER
# ─────────────────────────────────────────────────────────────────────────────

class TestApiServer:

    def test_alert_level_low(self):
        from mcp_servers.api_server import _alert_level
        level, advice = _alert_level(500)
        assert "BAJO" in level

    def test_alert_level_moderate(self):
        from mcp_servers.api_server import _alert_level
        level, _ = _alert_level(2000)
        assert "MODERADO" in level

    def test_alert_level_high(self):
        from mcp_servers.api_server import _alert_level
        level, _ = _alert_level(6000)
        assert "ALTO" in level

    def test_get_health_alerts_success(self):
        from mcp_servers.api_server import call_tool
        import httpx

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "country": "Colombia",
            "active": 1234,
            "activePerOneMillion": 24.0,
            "todayCases": 10,
            "todayDeaths": 0,
            "cases": 6_300_000,
            "deaths": 142_000,
            "recovered": 6_100_000,
        }

        with patch("httpx.AsyncClient") as MockClient:
            mock_ctx = AsyncMock()
            mock_ctx.__aenter__ = AsyncMock(return_value=mock_ctx)
            mock_ctx.__aexit__ = AsyncMock(return_value=None)
            mock_ctx.get = AsyncMock(return_value=mock_response)
            MockClient.return_value = mock_ctx

            result = run(call_tool("get_health_alerts", {"country": "colombia"}))
        assert "COLOMBIA" in result[0].text
        assert "1,234" in result[0].text

    def test_get_health_alerts_timeout(self):
        from mcp_servers.api_server import call_tool
        import httpx

        with patch("httpx.AsyncClient") as MockClient:
            mock_ctx = AsyncMock()
            mock_ctx.__aenter__ = AsyncMock(return_value=mock_ctx)
            mock_ctx.__aexit__ = AsyncMock(return_value=None)
            mock_ctx.get = AsyncMock(side_effect=httpx.TimeoutException("timeout"))
            MockClient.return_value = mock_ctx

            result = run(call_tool("get_health_alerts", {"country": "colombia"}))
        assert "timeout" in result[0].text.lower() or "no se pudo" in result[0].text.lower()

    def test_unknown_tool(self):
        from mcp_servers.api_server import call_tool
        result = run(call_tool("other_tool", {}))
        assert "desconocida" in result[0].text.lower()


# ─────────────────────────────────────────────────────────────────────────────
# DATABASE SERVER (sin BD real — mock del pool)
# ─────────────────────────────────────────────────────────────────────────────

class TestDatabaseServer:

    def _mock_query(self, return_value):
        """Parchea la función query del módulo database_server."""
        import mcp_servers.database_server as db
        return patch.object(db, "query", return_value=return_value)

    def test_get_shift_summary(self):
        import mcp_servers.database_server as db
        fake = [{
            "total": 15, "atendidos": 13, "pendientes": 1,
            "cancelados": 1, "derivados": 0,
            "edad_promedio": 47.3, "medicos_activos": 2,
        }]
        with patch.object(db, "query", return_value=fake):
            result = run(db.call_tool("get_shift_summary", {"fecha": "2026-04-10"}))
        assert "15" in result[0].text
        assert "13" in result[0].text

    def test_get_top_diagnoses(self):
        import mcp_servers.database_server as db
        fake = [
            {"diagnostico_principal": "Hipertensión arterial", "diagnostico_codigo": "I10", "casos": 5, "medicos": 2},
            {"diagnostico_principal": "Diabetes mellitus tipo 2", "diagnostico_codigo": "E11", "casos": 3, "medicos": 1},
        ]
        with patch.object(db, "query", return_value=fake):
            result = run(db.call_tool("get_top_diagnoses", {}))
        assert "Hipertensión" in result[0].text

    def test_get_medication_stock_categories(self):
        import mcp_servers.database_server as db
        fake = [
            {"nombre": "Losartán", "categoria": "Antihipertensivo", "stock_actual": 0, "stock_minimo": 15, "unidad": "tabletas", "estado": "CRITICO"},
            {"nombre": "Ibuprofeno", "categoria": "AINE", "stock_actual": 8, "stock_minimo": 20, "unidad": "tabletas", "estado": "BAJO"},
            {"nombre": "Paracetamol", "categoria": "Analgésico", "stock_actual": 200, "stock_minimo": 50, "unidad": "tabletas", "estado": "OK"},
        ]
        with patch.object(db, "query", return_value=fake):
            result = run(db.call_tool("get_medication_stock", {}))
        text = result[0].text
        assert "CRÍTICO" in text
        assert "BAJO" in text
        assert "OK" in text

    def test_execute_query_select_allowed(self):
        import mcp_servers.database_server as db
        fake = [{"count": 15}]
        with patch.object(db, "query", return_value=fake):
            result = run(db.call_tool("execute_query", {
                "query": "SELECT COUNT(*) as count FROM pacientes",
            }))
        assert "15" in result[0].text

    def test_execute_query_non_select_rejected(self):
        import mcp_servers.database_server as db
        result = run(db.call_tool("execute_query", {
            "query": "DELETE FROM pacientes WHERE id = 1",
        }))
        assert "❌" in result[0].text
        assert "SELECT" in result[0].text

    def test_execute_query_no_results(self):
        import mcp_servers.database_server as db
        with patch.object(db, "query", return_value=[]):
            result = run(db.call_tool("execute_query", {
                "query": "SELECT * FROM pacientes WHERE 1=0",
            }))
        assert "no retornó" in result[0].text.lower()


# ─────────────────────────────────────────────────────────────────────────────
# INTEGRACIÓN: logger compartido
# ─────────────────────────────────────────────────────────────────────────────

class TestLogger:

    def test_get_logger_returns_bound_logger(self):
        from logger import get_logger, BoundLogger
        log = get_logger("test")
        assert isinstance(log, BoundLogger)

    def test_bind_returns_new_bound_logger(self):
        from logger import get_logger, BoundLogger
        log = get_logger("test").bind(host="localhost")
        assert isinstance(log, BoundLogger)
        assert log._context.get("host") == "localhost"

    def test_safe_extra_renames_reserved(self):
        from logger import _safe_extra
        result = _safe_extra({"level": "info", "custom": "value"})
        assert "f_level" in result
        assert "custom" in result
        assert "level" not in result

    def test_json_formatter_output(self):
        import logging
        import json
        from logger import JSONFormatter
        formatter = JSONFormatter()
        record = logging.LogRecord(
            name="test", level=logging.INFO,
            pathname="", lineno=0, msg="mensaje de prueba",
            args=(), exc_info=None,
        )
        output = formatter.format(record)
        data = json.loads(output)
        assert data["message"] == "mensaje de prueba"
        assert data["level"] == "INFO"
        assert "timestamp" in data


if __name__ == "__main__":
    import pytest
    sys.exit(pytest.main([__file__, "-v"]))
