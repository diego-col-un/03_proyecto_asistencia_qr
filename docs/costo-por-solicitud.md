# Costo por solicitud — HU-04 (Integrante C)

Este documento desglosa cuánto cuesta cada operación del sistema y lo compara
con una alternativa tradicional (EC2) para sustentar HU-04. Las cifras salen de
`docs/modelo_costos.py` (función `costo_por_solicitud`); los precios y su
verificación están en `docs/estimacion-costos.md`.

## 1. Una solicitud puede facturar varias operaciones

El costo de una solicitud no es una sola línea: cada petición dispara varias
unidades facturables en distintos servicios. Ejemplos:

- **Registrar asistencia** escribe en DynamoDB y, como la tabla Asistencias
  tiene un GSI (`curso-fecha-index`), esa escritura se **duplica** (1 WRU en la
  tabla + 1 WRU en el índice). Además hace una lectura previa para validar la
  sesión.
- **Generar reporte** lee N ítems por el GSI (consistencia eventual: 0,5 RRU
  por cada 4 KB) y hace 1 PUT en S3.
- **Firmar una URL prefirmada NO es un GET facturable**: la firma ocurre dentro
  de la Lambda sin llamar a S3. El GET solo se factura cuando alguien **abre**
  el enlace y descarga el objeto. El modelo los separa.

## 2. Costo bruto por tipo de solicitud (us-east-1, sin free tier)

Escenario esperado (30 estudiantes/curso). Valores calculados por el modelo:

| Operación | Servicios facturados | Costo bruto por solicitud (USD) | Solicitudes para 1 USD |
|---|---|---|---|
| Crear sesión (A) | API GW + Lambda + 1 WRU | 0,00000303 | ~330 000 |
| Registrar asistencia (B) | API GW + Lambda + 1 RRU + 2 WRU (tabla+GSI) | 0,00000437 | ~229 000 |
| Reporte automático (C) | Lambda + query (0,5 RRU/ítem) + 1 PUT S3 | 0,00001162 | ~86 000 |
| Reporte bajo demanda (C) | lo anterior + 1 API GW req | 0,00001262 | ~79 000 |
| Consultar reporte existente (C) | API GW + Lambda corta + 1 head/GET S3 | 0,00000200 | ~500 000 |

Lectura: incluso la operación más cara (generar un reporte bajo demanda) cuesta
~0,0000126 USD. Haría falta generar **~79 000 reportes** en un mes para gastar
1 USD solo en esa operación.

## 3. Proyección mensual total

Del escenario esperado (ver `estimacion-costos.md`):

- **Bruto:** 0,0133 USD/mes.
- **Con free tier:** 0,0093 USD/mes.
- **Objetivo:** ≤ 1 USD/mes → **cumplido con ~75× de margen**.

## 4. Comparación con una alternativa tradicional (EC2)

Comparación **solo documental**. No se despliega ninguna EC2 (está prohibido).

Una instancia pequeña encendida todo el mes (~730 horas), por ejemplo
`t3.micro` (2 vCPU, 1 GiB), tiene un precio on-demand de referencia en us-east-1
de ~0,0104 USD/hora (verificar en https://aws.amazon.com/ec2/pricing/on-demand/).

| Concepto | Serverless (este sistema) | EC2 `t3.micro` encendida 730 h |
|---|---|---|
| Cómputo | ~0,013 USD/mes (uso esperado) | ~7,60 USD/mes (0,0104 × 730) |
| Más almacenamiento EBS (8 GB gp3) | incluido/casi nulo | ~0,64 USD/mes |
| Base de datos | DynamoDB on-demand (incluido arriba) | aparte (otra instancia o servicio) |
| Costo sin usuarios | ~0 USD | ~8 USD (la instancia sigue encendida) |
| Escalado en ráfaga (todo el grupo escanea a la vez) | automático | requiere instancia mayor o autoscaling |

**Por qué serverless encaja aquí:** las clases son 2 días/semana. Una EC2
cobra las 730 horas aunque el sistema esté ocioso el 95 % del tiempo (~8
USD/mes fijos). El sistema serverless cobra por solicitud, así que **sin uso
cuesta casi 0 y con el uso académico esperado cuesta ~0,01 USD/mes**. Para una
carga intermitente, serverless es ~600× más barato en este escenario y además
absorbe la ráfaga de registros sin aprovisionar capacidad.

## 5. Datos de rendimiento reales

Las latencias medidas por B (`evidencias/concurrencia-*.md`) son extremo a
extremo, no *Billed Duration*. Las duraciones de Lambda del modelo son
supuestos provisionales. Ver sección 6 de `estimacion-costos.md` para la lista
de mediciones pendientes y cómo incorporarlas.
