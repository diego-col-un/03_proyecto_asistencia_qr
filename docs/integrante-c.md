# Integrante C — Reportes y costos (HU-03 y HU-04)

Responsable: Esteban (rama `esteban`). Este documento resume todo el componente C.

## 1. Historias de usuario

- **HU-03.** Como coordinación, quiero un reporte automático por curso y fecha,
  para detectar deserción a tiempo.
- **HU-04.** Como coordinación, quiero que el costo sea proporcional al uso,
  para no pagar servidores ociosos.

## 2. Qué se implementó

| Entregable | Estado |
|---|---|
| Lambda `generar-reporte` (HTTP + EventBridge) | implementado |
| Bucket S3 privado de reportes (cifrado, ciclo de vida, solo HTTPS) | implementado |
| Endpoint `GET /reportes` en la API existente | implementado |
| Regla EventBridge diaria (23:00 Colombia) | implementado |
| Página de coordinación `app/web/reportes/` | implementado |
| Presupuesto AWS Budgets (condicional) | implementado |
| Modelo de costos ajustable + documentación FinOps | implementado |
| Pruebas unitarias (26, ejecutadas) | implementado |

## 3. Arquitectura del componente

```
Coordinación → GET /reportes?courseId&date → API Gateway (HTTP v2, de A)
                                                   │
                                                   ▼
                                       Lambda generar-reporte (C)
                                       ├─ Query GSI curso-fecha-index (tabla de B)
                                       ├─ genera HTML (escapado) y lo sube a S3 (privado)
                                       └─ devuelve URL prefirmada (300 s)

EventBridge (cron 04:00 UTC = 23:00 Colombia)
        └→ Lambda generar-reporte → descubre cursos del día → 1 reporte por curso
```

Diagrama detallado en `docs/arquitectura-reportes.md`.

## 4. Dependencias con A y B

- **De A:** la plantilla `iac/main.yaml` con la `Api` (API Gateway HTTP v2) y el
  bucket web `BucketWeb`. `GET /reportes` se cuelga de esa misma API; la página
  de coordinación se publica en ese mismo bucket web.
- **De B:** la tabla `TablaAsistencias` con el índice `curso-fecha-index`
  (PK `courseId`, SK `date`, proyección `ALL`). **Confirmado en la plantilla:**
  el índice existe con la proyección `ALL`, así que el reporte puede leer
  `studentId`, `sessionId` y `registeredAt` sin lecturas extra a la tabla base.
- **Para A y B:** el modelo de costos (`docs/modelo_costos.py`) cubre el sistema
  completo, no solo la parte C.

No se modificó ningún recurso propiedad de A o B. Solo se añadió la sección C en
`main.yaml`, parámetros nuevos, un paso de build en `scripts/deploy.sh` y una
regla de ignore en `.cfnlintrc` (justificada).

## 5. Recursos AWS implementados (en `iac/main.yaml`)

| Recurso lógico | Tipo | Propósito |
|---|---|---|
| `BucketReportes` | `AWS::S3::Bucket` | guarda los HTML, privado |
| `PoliticaBucketReportes` | `AWS::S3::BucketPolicy` | exige HTTPS |
| `FuncionVaciarBucketReportes` + `VaciarBucketReportes` | Lambda + CustomResource | borrado limpio del bucket |
| `LogsGenerarReporte` | `AWS::Logs::LogGroup` | logs con retención 7 días |
| `FuncionGenerarReporte` | `AWS::Lambda::Function` | la Lambda (Python 3.12, arm64, 256 MB) |
| `IntegracionGenerarReporte` / `RutaGenerarReporte` | API GW v2 | `GET /reportes` |
| `PermisoApiGenerarReporte` | `AWS::Lambda::Permission` | invocación desde API GW |
| `ReglaReporteDiario` | `AWS::Events::Rule` | cron diario |
| `PermisoEventBridgeGenerarReporte` | `AWS::Lambda::Permission` | invocación desde EventBridge |
| `PresupuestoMensual` | `AWS::Budgets::Budget` | alerta de 1 USD (condicional) |

Outputs añadidos: `BucketReportesNombre`, `GenerarReporteNombre`, `ReportesUrl`,
`ReglaReporteDiarioNombre`, `WebUrlReportes`.

## 6. Variables de entorno de la Lambda

| Variable | Valor | Uso |
|---|---|---|
| `TABLA_ASISTENCIAS` | `!Ref TablaAsistencias` | tabla a consultar |
| `INDICE_CURSO_FECHA` | `curso-fecha-index` | GSI de la consulta |
| `BUCKET_REPORTES` | `!Ref BucketReportes` | destino del HTML |
| `PREFIJO_REPORTES` | `reportes` | prefijo de la clave S3 |
| `URL_EXPIRA_SEG` | `!Ref UrlExpiraSegundos` (300) | duración de la URL prefirmada |
| `ZONA_HORARIA` | `America/Bogota` | fecha lógica del reporte |

Ninguna credencial va en el código ni en variables de entorno: la Lambda usa el
rol `LabRole` (parámetro `NombreRolLambda`).

## 7. Decisiones técnicas

- **Query sobre el GSI, nunca Scan** para la consulta normal por curso y fecha.
  El Scan solo se usa, de forma paginada, para el *descubrimiento nocturno* de
  cursos (ver limitación abajo).
- **Paginación completa** con `LastEvaluatedKey`/`ExclusiveStartKey`.
- **Sin `ConsistentRead`** en el GSI (un índice secundario no lo admite).
- **HTML autocontenido**: sin CDN ni JS externo; todo el estilo va inline.
- **Escape de todo valor dinámico** con `html.escape(..., quote=True)`.
- **Idempotencia**: la clave S3 es `reportes/{courseId}/{date}.html`; regenerar
  sobrescribe, no duplica.
- **URL prefirmada de 300 s**; nunca se registra en logs.
- **Zona horaria con `zoneinfo.ZoneInfo("America/Bogota")`**; para eventos
  programados se usa el `time` del evento, de modo que un reintento conserva la
  fecha lógica.

## 8. Seguridad del bucket y de los reportes

El bucket es privado (los cuatro bloqueos de acceso público activos,
`BucketOwnerEnforced`, SSE-S3, política que exige HTTPS). El acceso es solo por
URL prefirmada de corta duración.

**Limitación de seguridad honesta:** un bucket privado no basta si cualquiera
puede pedir una URL prefirmada por el endpoint. El proyecto **no tiene** hoy un
mecanismo de autorización en la API (el CORS es `*` y no hay autenticación de
coordinación). Por tanto, **no se afirma que los reportes estén completamente
protegidos**: quien conozca `courseId` y `date` puede obtener una URL.
Mitigaciones propuestas, compatibles con el presupuesto, sin inventar un sistema
de login nuevo:

1. Reutilizar el header `x-api-secret` (ya contemplado en el CORS de la API) y
   validarlo en la Lambda contra un secreto en variable de entorno.
2. Restringir `AllowOrigins` del CORS a la URL real de la página de coordinación.
3. (Si el entorno lo permite) poner la ruta tras un autorizador de API Gateway.

Cualquiera de estas requiere acuerdo del equipo porque toca configuración
compartida de A; por eso se deja documentada y **no** se implementó por defecto.

## 9. Limitaciones conocidas

- **Descubrimiento nocturno de cursos:** el GSI permite consultar un curso
  conocido por fecha, pero no listar todos los cursos solo por fecha. La tabla
  Sesiones tiene TTL y puede estar vacía de noche. Se usa un **Scan filtrado por
  `date` sobre Asistencias**. Consecuencia: **no se detectan sesiones con cero
  asistentes** (no dejan rastro en Asistencias). Esta limitación **no está
  resuelta**; para resolverla habría que persistir el catálogo de sesiones del
  día (p. ej. una tabla o ítem “sesiones-por-fecha”), lo que requiere acuerdo
  con A.
- **Ausentes:** sin lista oficial de matriculados no se pueden calcular ausentes
  ni porcentaje; el reporte lo dice explícitamente y solo muestra presentes.
- **Budgets en AWS Academy:** Learner Lab suele bloquear `AWS::Budgets::Budget`.
  Por eso el recurso es **condicional** (`HabilitarPresupuesto=false` por
  defecto) y su fallo no tumba el stack. Ver `docs/guia-despliegue.md`.

## 10. Reto extra (SNS por inasistencias) — diseño, no implementado

El enunciado contempla un reto extra: alertar por correo al superar un límite de
inasistencias. **No se implementa como funcional** porque depende de datos que
hoy no existen en el repositorio:

- **No hay lista oficial de matriculados**, y sin ella no se puede calcular
  inasistencia (solo se conocen los presentes). No se inventan estudiantes.
- **No hay un umbral acordado** de inasistencias con el equipo.

Diseño propuesto para cuando esos datos existan:

1. Fuente de matriculados: una tabla DynamoDB `matriculados` (PK `courseId`, SK
   `studentId`) o un objeto en S3, cargada por coordinación.
2. Reutilizar `generar_html` / la lógica de presentes vs. matriculados para
   calcular ausentes y porcentaje.
3. Umbral configurable por variable de entorno (p. ej. `UMBRAL_INASISTENCIA`).
4. `AWS::SNS::Topic` + suscripción por correo (requiere confirmar la suscripción
   desde el email). Publicar un mensaje cuando el % supere el umbral.
5. Evitar alertas duplicadas: registrar en DynamoDB qué (curso, fecha) ya
   alertó, o usar una marca idempotente.
6. Incluir el costo de SNS en `docs/modelo_costos.py` (es despreciable: los
   primeros 1 000 correos/mes son gratis).

Mientras no haya matriculados ni umbral, **esto no puede considerarse
funcional** y no se afirma lo contrario.
