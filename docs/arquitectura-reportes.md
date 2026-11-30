# Arquitectura de reportes (HU-03)

## Diagrama integrado

```mermaid
flowchart TD
    subgraph Usuarios
        D[Docente]
        E[Estudiante]
        Coord[Coordinacion]
    end

    subgraph API["API Gateway HTTP v2 (A)"]
        R1["POST /sesiones"]
        R2["POST /asistencias"]
        R3["GET /reportes"]
    end

    D -->|crea sesion| R1 --> LA[Lambda crear-sesion A]
    LA --> TS[(DynamoDB Sesiones)]
    LA -->|QR SVG| D

    E -->|escanea QR| WEB1[Pagina estudiante S3]
    WEB1 --> R2 --> LB[Lambda registrar-asistencia B]
    LB -->|valida sesion| TS
    LB -->|put| TA[(DynamoDB Asistencias + GSI curso-fecha-index)]

    Coord -->|consulta| WEBC[Pagina coordinacion S3]
    WEBC --> R3 --> LC[Lambda generar-reporte C]
    LC -->|Query GSI| TA
    LC -->|put HTML| S3R[(S3 privado reportes)]
    LC -->|URL prefirmada 300s| Coord

    EB[EventBridge cron 04:00 UTC = 23:00 Bogota] -->|invoca| LC
    LC -. descubre cursos del dia .-> TA

    BUD[AWS Budgets 1 USD] -.alerta email.-> Coord
```

## Flujo HTTP (GET /reportes)

1. La página de coordinación hace `fetch` a `GET /reportes?courseId&date`.
2. La Lambda valida `courseId` (2–20 car.) y `date` (YYYY-MM-DD real). Inválido → 400.
3. Calcula la clave `reportes/{courseId}/{date}.html`.
4. **Estrategia anti-desactualización:**
   - Si `date` es **hoy** (hora de Colombia): regenera siempre (aún pueden llegar
     asistencias).
   - Si `date` es **pasado**: reutiliza el objeto si ya existe (los datos ya no
     cambian); si no existe, lo genera.
5. Firma una URL prefirmada (300 s) y responde `200 {"url": "..."}`.

## Flujo programado (EventBridge)

1. La regla dispara a las 04:00 UTC (= 23:00 del día anterior en Colombia).
2. La Lambda deriva la **fecha lógica** desde el `time` del evento con
   `ZoneInfo("America/Bogota")`. Un reintento conserva la misma fecha.
3. Descubre los cursos con asistencias ese día (Scan filtrado por `date`).
4. Genera y sube un reporte por cada curso.

## Consulta a DynamoDB

```python
query(
    TableName=TABLA_ASISTENCIAS,
    IndexName="curso-fecha-index",
    KeyConditionExpression="courseId = :c AND #d = :f",
    ExpressionAttributeNames={"#d": "date"},   # 'date' es palabra reservada
    ExpressionAttributeValues={":c": {"S": courseId}, ":f": {"S": date}},
    ExclusiveStartKey=...,                       # paginación
)
```

- **Query, no Scan**, para el caso normal.
- Paginación con `LastEvaluatedKey` → `ExclusiveStartKey` hasta agotar páginas.
- Sin `ConsistentRead` (no aplica a un GSI; consistencia eventual).

## Contratos

| Endpoint | Entrada | Salida |
|---|---|---|
| `GET /reportes?courseId=GC-101&date=2026-11-30` | query params | `200 {"url": "<prefirmada>"}` · `400` inválido · `500` error controlado |

No se modifican los contratos de A (`POST /sesiones`) ni de B (`POST /asistencias`).

## Zona horaria

Colombia es UTC-5 sin horario de verano. La fecha del reporte se calcula con
`ZoneInfo("America/Bogota")` (requiere `tzdata`, declarado en
`app/generar_reporte/requirements.txt`). El cron `cron(0 4 * * ? *)` corresponde
a las 23:00 de Colombia; a esa hora UTC ya es el día siguiente, por eso la
fecha lógica se toma del instante del evento y no de `today()`.
