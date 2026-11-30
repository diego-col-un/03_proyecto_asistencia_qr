# Estimación de costos — HU-04 (Integrante C)

Objetivo de HU-04: demostrar con números que el sistema cuesta **≤ 1 USD/mes** y
que el costo es **proporcional al uso**. Región de referencia: **us-east-1**.

Todas las cifras de este documento se calculan con `docs/modelo_costos.py`, que
es la fuente de verdad: los supuestos y precios unitarios son editables y el
modelo recalcula sin reescribir fórmulas. El detalle por servicio/escenario
está en `docs/modelo-costos.csv`.

## 1. Escenario de uso (supuestos)

| Supuesto | Valor | Nota |
|---|---|---|
| Cursos | 10 | escenario académico base |
| Estudiantes por curso | 30 | |
| Sesiones por semana por curso | 2 | las clases son 2 días/semana |
| Semanas al mes | 4 | |
| **Sesiones al mes** | **80** | 10 × 2 × 4 |
| Asistencia media | 85 % | fracción que escanea el QR |
| **Registros de asistencia al mes** | **2 040** | 80 × 30 × 0,85 (tope teórico 2 400) |
| Reportes automáticos al mes | 80 | 1 por curso por día con sesiones (10 × 8) |
| Consultas manuales de reporte al mes | 60 | coordinación abre reportes |
| Tamaño ítem DynamoDB (asistencia/sesión) | 0,3 KB | supuesto |
| Tamaño reporte HTML | 20 KB | supuesto |
| Memoria Lambda A/B | 128 MB | real en `iac/main.yaml` |
| Memoria Lambda C (reporte) | 256 MB | real en `iac/main.yaml` |
| Logs por invocación | 2 KB | supuesto |

> Estos son **supuestos de estimación**, no mediciones. Las duraciones de
> Lambda usadas (350/250/800 ms) son provisionales: ver sección 6.

## 2. Precios unitarios usados (us-east-1)

**Fecha de última revisión manual: 2026-02 (revisar antes de la entrega).**

Advertencia de verificación: las tablas de precios de `aws.amazon.com` se
cargan por JavaScript y no se pudieron extraer de forma automática. Los valores
siguientes son los precios públicos estándar de AWS en us-east-1 y **deben
reconfirmarse** en la consola de precios / calculadora antes de presentar las
cifras como definitivas. Fuentes oficiales:

| Servicio | Unidad facturable | Precio unitario | Fuente |
|---|---|---|---|
| Lambda (requests) | por 1 000 000 solicitudes | 0,20 USD | https://aws.amazon.com/lambda/pricing/ |
| Lambda (duración, arm64) | por GB-segundo | 0,0000133334 USD | https://aws.amazon.com/lambda/pricing/ |
| API Gateway HTTP API | por 1 000 000 solicitudes | 1,00 USD | https://aws.amazon.com/api-gateway/pricing/ |
| DynamoDB on-demand (escritura) | por 1 000 000 WRU | 1,25 USD | https://aws.amazon.com/dynamodb/pricing/on-demand/ |
| DynamoDB on-demand (lectura) | por 1 000 000 RRU | 0,25 USD | https://aws.amazon.com/dynamodb/pricing/on-demand/ |
| DynamoDB almacenamiento | por GB-mes | 0,25 USD | https://aws.amazon.com/dynamodb/pricing/on-demand/ |
| S3 Standard almacenamiento | por GB-mes | 0,023 USD | https://aws.amazon.com/s3/pricing/ |
| S3 PUT/LIST | por 1 000 solicitudes | 0,005 USD | https://aws.amazon.com/s3/pricing/ |
| S3 GET | por 1 000 solicitudes | 0,0004 USD | https://aws.amazon.com/s3/pricing/ |
| EventBridge (regla programada) | — | 0,00 USD (las reglas scheduled no se facturan) | https://aws.amazon.com/eventbridge/pricing/ |
| CloudWatch Logs (ingesta) | por GB | 0,50 USD | https://aws.amazon.com/cloudwatch/pricing/ |
| AWS Budgets | por budget de costo | 0,00 USD (primeros 2 gratis) | https://aws.amazon.com/aws-cost-management/aws-budgets/pricing/ |

## 3. Tres niveles de costo

El modelo diferencia explícitamente:

1. **Costo bruto** — sin capa gratuita, como si la cuenta pagara cada unidad.
2. **Costo con beneficios gratuitos** — aplicando solo la capa gratuita
   *siempre gratis* (Lambda 1 M requests + 400 000 GB-s; DynamoDB 25 GB;
   CloudWatch Logs 5 GB de ingesta). El free tier de 12 meses de API Gateway y
   S3 **no** se asume, para no sobreestimar el ahorro.
3. **Créditos de AWS Academy** — son un presupuesto de laboratorio, **no** un
   precio de infraestructura. No se mezclan con el costo real: el objetivo de
   ≤ 1 USD/mes se juzga con el costo real, no con los créditos.

## 4. Proyección mensual por escenario (sistema completo A+B+C)

Cifras calculadas por `docs/modelo_costos.py` (USD/mes):

| Escenario | Bruto | Con free tier | ¿≤ 1 USD? |
|---|---|---|---|
| Sin actividad de usuarios | 0,000000 | 0,000000 | sí |
| Uso académico esperado | 0,013277 | 0,009250 | sí |
| Doble volumen | 0,026555 | 0,018500 | sí |
| Diez veces el volumen | 0,132773 | 0,092483 | sí |

**Conclusión HU-04:** incluso a 10× el uso esperado, el costo mensual del
sistema completo se mantiene en torno a **0,13 USD bruto / 0,09 USD con free
tier**, muy por debajo del objetivo de 1 USD/mes. No fue necesario forzar los
supuestos: el modelo cumple el objetivo con amplio margen.

## 5. Costos que persisten sin usuarios

Con cero actividad de usuarios el costo es prácticamente **0 USD**:

- La regla de EventBridge se ejecuta igual cada noche, pero una Lambda que no
  encuentra cursos hace un Scan mínimo y termina; cae dentro del free tier.
- El almacenamiento en S3 y DynamoDB es casi nulo si no hay datos; además el
  ciclo de vida de S3 expira los reportes a los 30 días.
- Los logs retenidos 7 días son unos pocos KB.

Esto sustenta HU-04: **sin uso, el costo tiende a cero**; con uso, crece de
forma lineal y predecible.

## 6. Mediciones reales vs. supuestos

Datos reales disponibles en el repositorio (pruebas de carga de B,
`evidencias/concurrencia-*.md`): latencias *extremo a extremo* de
`POST /asistencias` con 100 solicitudes simultáneas (p50 ≈ 1,8 s, p95 hasta
30 s por arranques en frío y throttling). Esas latencias incluyen red y cola,
no son la *Billed Duration* de la Lambda.

**Pendiente de medición real** (requiere un despliegue y leer CloudWatch):

- Duración y *Billed Duration* de cada Lambda.
- *Max Memory Used* por invocación.
- Volumen real de logs por invocación.

Cuando B/C obtengan esos datos, actualizar los campos `dur_*_ms`, `mem_*` y
`log_kb_por_invocacion` en `docs/modelo_costos.py` y recalcular. El margen
actual (2 órdenes de magnitud bajo 1 USD) hace improbable que superen el
objetivo.

## 7. Cómo recalcular

```bash
py docs/modelo_costos.py          # imprime los 4 escenarios y el costo por solicitud
py docs/modelo_costos.py --csv    # regenera docs/modelo-costos.csv
```
