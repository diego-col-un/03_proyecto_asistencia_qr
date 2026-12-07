# Reto extra — Alerta de inasistencias por SNS (Integrante A)

Alerta por correo a **coordinación** con los estudiantes que superan un umbral de
**inasistencia acumulada** en el curso. Coordinación avisa luego a cada estudiante.

## Qué hace

- Una regla de EventBridge **semanal** (lunes 07:00 Colombia) invoca la Lambda
  `generar-reporte` en modo `alerta-inasistencias`.
- Para cada curso con lista de matriculados cargada, calcula el % de inasistencia
  de cada estudiante **sobre las clases ya dadas** (no sobre el total teórico del
  semestre, que el sistema no conoce).
- Si el % de inasistencia de un estudiante es **≥ `UmbralInasistencia`** (50% por
  defecto), entra en el resumen.
- Publica **un solo correo** en el topic SNS con todos los estudiantes en riesgo,
  agrupados por curso.

## Cómo se mide "clases dadas"

Es el número de `sessionId` distintos que aparecen en la tabla `asistencias` para
el curso (en todo el histórico). **Limitación conocida (heredada):** una sesión a
la que **nadie** escaneó no deja rastro en `asistencias`, así que no cuenta como
"clase dada". Es la misma limitación que ya documenta `docs/integrante-c.md`.

## Formato de la lista de matriculados

Coordinación sube **un archivo JSON por curso** al bucket de matriculados, con la
clave `matriculados/<courseId>.json`. Formato (ver ejemplo en
`docs/ejemplo-matriculados/GC-101.json`):

```json
{
  "courseId": "GC-101",
  "estudiantes": ["1000000001", "1000000002", "1000000003"]
}
```

También se acepta una lista simple `["1000000001", "1000000002"]`. Los `studentId`
deben ser numéricos de 6 a 12 dígitos (mismo criterio que el registro); los que no
cumplan se ignoran.

### Cómo subir la lista

Tras desplegar, el output `BucketMatriculadosNombre` da el nombre del bucket:

```bash
aws s3 cp docs/ejemplo-matriculados/GC-101.json \
  s3://<BucketMatriculadosNombre>/matriculados/GC-101.json
```

## Cómo activar las alertas al desplegar

El topic SNS siempre se crea (es gratis). La **suscripción por correo** es
condicional y requiere un correo que se confirma manualmente:

```bash
./scripts/deploy.sh <equipo> \
  HabilitarAlertasSNS=true \
  EmailResponsable=coordinacion@ejemplo.edu \
  UmbralInasistencia=50
```

AWS envía un correo de **confirmación de suscripción**: hay que abrirlo y pulsar
"Confirm subscription". Hasta confirmarlo, SNS no entrega los mensajes.

## Datos sugeridos para la demostración

Para que la alerta dispare en vivo sin esperar a la regla semanal, se invoca la
Lambda a mano (ver abajo). Escenario de ejemplo con `GC-101` y umbral 50%:

| Estudiante | Asistió a | De N clases | % inasistencia | ¿Alerta? |
|---|---|---|---|---|
| 1000000001 | todas | todas | 0% | no |
| 1000000002 | la mitad | | 50% | **sí** (justo en el umbral) |
| 1000000003 | 2 | | 80% | **sí** |
| 1000000004 | 0 (nunca escaneó) | | 100% | **sí** (matriculado sin registro) |

Pasos de la demo:
1. Desplegar con `HabilitarAlertasSNS=true` y confirmar la suscripción por correo.
2. Subir `GC-101.json` con los 5 estudiantes de ejemplo.
3. Generar unas sesiones (página del docente) y registrar asistencias desiguales
   entre los estudiantes para crear el escenario.
4. Disparar la alerta sin esperar al lunes:
   ```bash
   aws lambda invoke --function-name gtn-<equipo>-generar-reporte \
     --payload '{"modo":"alerta-inasistencias"}' --cli-binary-format raw-in-base64-out \
     respuesta.json
   ```
5. Revisar el correo: llega el resumen con los estudiantes en riesgo.

## Costo

Impacto **~0 USD/mes**, se mantiene el objetivo de ≤1 USD:
- Reglas de EventBridge programadas: gratis.
- SNS: los primeros 1.000 correos/mes son gratis; aquí son ~40/mes (10 cursos × 4
  semanas). Las notificaciones por email de SNS no se facturan.
- Lectura de S3 (lista de matriculados) y Query a DynamoDB: céntimos despreciables,
  una vez por semana.

## Notas y limitaciones

- La alerta va a **un correo de coordinación**, no a cada estudiante. SNS por
  suscripción de correo exige confirmar cada dirección, lo que no es práctico para
  30 estudiantes por curso; el envío individual sería un caso para SES (fuera de
  alcance). Coordinación reenvía a cada estudiante.
- Un curso **sin lista de matriculados** se omite (no se inventan estudiantes).
- Permisos: como todas las Lambdas usan `LabRole`, se depende de que ese rol
  permita `sns:Publish` y lectura del bucket de matriculados.
- Idempotencia: la evaluación es semanal y el mensaje es un resumen del estado
  acumulado, así que repetir la ejecución no crea datos; solo reenvía el resumen.
