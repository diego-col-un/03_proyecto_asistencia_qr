# Costos (FinOps)

Resumen. El detalle completo, los supuestos, las fuentes de precios y el modelo
ajustable están en:

- `docs/estimacion-costos.md` — escenario, precios y proyección mensual.
- `docs/costo-por-solicitud.md` — costo por operación y comparación con EC2.
- `docs/modelo_costos.py` — modelo ajustable (fuente de verdad de las cifras).
- `docs/modelo-costos.csv` — desglose por servicio y escenario.

## Proyección mensual del sistema completo (A+B+C), us-east-1

| Escenario | Estimado bruto (USD/mes) | Con capa gratuita (USD/mes) |
|---|---|---|
| Sin actividad | 0,000000 | 0,000000 |
| Uso académico esperado | 0,013277 | 0,009250 |
| Doble volumen | 0,026555 | 0,018500 |
| Diez veces el volumen | 0,132773 | 0,092483 |

**Presupuesto objetivo del enunciado:** ≤ 1 USD/mes.
**Cumplimiento:** sí, con ~75× de margen en el uso esperado (y ~7× a 10×).

**Optimizaciones aplicadas:** DynamoDB on-demand (paga por solicitud), Lambda
arm64 128–256 MB, HTTP API (más barata que REST), logs con retención de 7 días,
ciclo de vida de S3 que expira los reportes a 30 días, regla EventBridge
programada (sin costo).

### Reto extra (alerta de inasistencias por SNS) — impacto en costo

Impacto **despreciable**, no altera el cumplimiento del objetivo:

- **EventBridge** (regla semanal adicional): las reglas programadas no se
  facturan → 0 USD.
- **SNS** por correo: los primeros 1 000 correos/mes son gratis; el escenario
  esperado son ~40 correos/mes (10 cursos × 4 semanas) → 0 USD efectivo.
- **S3** (lista de matriculados): un objeto pequeño por curso + una lectura
  semanal → céntimos despreciables.
- **DynamoDB**: una Query por curso por semana sobre el GSI → despreciable.

El reto se mantiene dentro de la capa gratuita; el total del sistema sigue
en ~0,01 USD/mes en el uso esperado.

> Costo **real** aún no medido: requiere un despliegue y lectura de CloudWatch.
> Ver mediciones pendientes en `docs/estimacion-costos.md` §6.
