# Caso Práctico — Cierre de Turno Clínico

## Prompt de entrada

```
Genera el cierre del turno de hoy para la clínica Centro Médico Norte
```

## Flujo esperado del agente

| Paso | Tool | Server | Puerto |
|------|------|--------|--------|
| 1 | `get_shift_summary` | database | 8002 |
| 2 | `get_top_diagnoses` | database | 8002 |
| 3 | `get_medication_stock` | database | 8002 |
| 4 | `calculate_occupancy` | calculator | 8004 |
| 5 | `project_stock` (x2) | calculator | 8004 |
| 6 | `get_health_alerts` | api | 8003 |
| 7 | `generate_recommendations` | calculator | 8004 |
| 8 | `write_file` | filesystem | 8001 |

## Reporte generado (ejemplo)

```markdown
# Cierre de Turno — Centro Médico Norte — 2026-04-10

## Resumen Ejecutivo
El turno del día registró 15 pacientes con una ocupación del 75%.
Se identificaron 2 medicamentos con stock crítico que requieren atención inmediata.

## Atención de Pacientes
- Total atendidos: 15
- Médicos activos: 2 (Dr. Rodríguez, Dra. Torres)
- Edad promedio: 47.3 años

### Top 5 Diagnósticos
1. Hipertensión arterial [I10] — 5 casos
2. Diabetes mellitus tipo 2 [E11] — 3 casos
3. Infección respiratoria aguda [J06] — 3 casos
4. Lumbalgia [M54] — 2 casos
5. Gastritis crónica [K29] — 2 casos

## Medicamentos e Inventario

### 🔴 Stock Crítico
- Losartán 50mg — 0 unidades (mínimo: 15)

### 🟡 Stock Bajo
- Ibuprofeno 400mg — 8 unidades (mínimo: 20)

## Alertas Epidemiológicas
Nivel: 🟢 BAJO — Situación bajo control, vigilancia rutinaria.

## Recomendaciones
1. 🔴 URGENTE: Emitir orden de compra para Losartán 50mg
2. 🟡 Programar reabastecimiento de Ibuprofeno antes de 48h
3. 📋 Completar libro de novedades y notificar al turno entrante

---
*Generado automáticamente por el Agente Clínico — 2026-04-10 19:00*
```
