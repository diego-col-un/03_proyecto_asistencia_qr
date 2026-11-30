# Presentación final — Sistema de asistencia con QR (serverless)

> Formato por diapositivas, listo para trasladar a PowerPoint. El componente C
> (reportes y costos) está detallado; de A y B solo se usa lo que hay en el
> repositorio.

---

## Diapositiva 1 — Portada
- **Sistema de asistencia con QR (serverless)** · Proyecto 03
- Gestión de Tecnologías en la Nube · 2026-2
- Equipo: A (HU-01), B (HU-02), C (HU-03/HU-04)

## Diapositiva 2 — Problema
- El llamado a lista consume ~10 min por sesión de laboratorio.
- Las clases son 2 días/semana: un servidor encendido estaría ocioso el 95 % del tiempo.
- Se necesita: QR único por sesión, registro instantáneo y reporte automático, sin pagar servidores ociosos.

## Diapositiva 3 — Objetivos
- Registro de asistencia por QR efímero.
- Reporte automático por curso y fecha.
- Infraestructura 100 % serverless, costo ≤ 1 USD/mes, todo en CloudFormation.

## Diapositiva 4 — Historias de usuario
- HU-01 (A): el docente genera un QR único y efímero.
- HU-02 (B): el estudiante escanea y ve confirmación inmediata.
- **HU-03 (C): reporte automático por curso y fecha.**
- **HU-04 (C): costo proporcional al uso.**

## Diapositiva 5 — Arquitectura serverless
- API Gateway (HTTP v2) · Lambda (Python 3.12, arm64) · DynamoDB (on-demand) · S3 · EventBridge · CloudFormation.
- Sin EC2, sin contenedores. Rol compartido `LabRole` (AWS Academy).
- (Insertar el diagrama Mermaid de `docs/arquitectura-reportes.md`.)

## Diapositiva 6 — Flujo QR y registro (A y B)
- Docente → `POST /sesiones` → Lambda crea sesión en DynamoDB y devuelve QR (SVG).
- Estudiante escanea → página web → `POST /asistencias` → escritura condicional (sin duplicados).

## Diapositiva 7 — Flujo de reportes (C, HU-03)
- `GET /reportes?courseId&date` → Lambda `generar-reporte`.
- Query al GSI `curso-fecha-index`, HTML escapado, PUT en S3 privado, URL prefirmada.
- Reutiliza reporte de fechas pasadas; regenera el del día en curso.

## Diapositiva 8 — Bucket S3 y seguridad
- Bucket privado: 4 bloqueos públicos activos, `BucketOwnerEnforced`, SSE-S3, política solo-HTTPS.
- Acceso solo por URL prefirmada de 300 s.
- **Honesto:** sin autorización en la API, quien sepa curso+fecha obtiene una URL. Mitigaciones propuestas (header `x-api-secret`, CORS restringido) documentadas, no implementadas por defecto.

## Diapositiva 9 — Automatización (EventBridge)
- Regla diaria `cron(0 4 * * ? *)` = 23:00 Colombia.
- Fecha lógica desde el `time` del evento (zona `America/Bogota`); reintentos consistentes.
- **Limitación:** no detecta sesiones con cero asistentes (se descubre por Asistencias).

## Diapositiva 10 — Escenario de uso
- 10 cursos × 30 estudiantes × 2 sesiones/semana × 4 semanas = 80 sesiones/mes, ~2 040 registros/mes.

## Diapositiva 11 — Costo por solicitud (bruto, us-east-1)
| Operación | USD/solicitud |
|---|---|
| Crear sesión | 0,00000303 |
| Registrar asistencia | 0,00000437 |
| Reporte automático | 0,00001162 |
| Reporte bajo demanda | 0,00001262 |
| Consultar reporte existente | 0,00000200 |
- Una solicitud factura varias unidades (p. ej. la escritura de asistencia duplica en el GSI).

## Diapositiva 12 — Proyección mensual
| Escenario | Bruto | Con free tier |
|---|---|---|
| Sin uso | 0,00 | 0,00 |
| Esperado | 0,013 | 0,009 |
| Doble | 0,027 | 0,019 |
| 10× | 0,133 | 0,092 |
- **Objetivo ≤ 1 USD/mes: cumplido con ~75× de margen (uso esperado).**

## Diapositiva 13 — Serverless vs. tradicional
- EC2 `t3.micro` 730 h ≈ 7,6 USD/mes **fijos**, encendida aunque nadie use el sistema.
- Serverless: ~0,01 USD/mes con uso esperado y ~0 sin uso. ~600× más barato para carga intermitente.

## Diapositiva 14 — Presupuesto y monitoreo
- `AWS::Budgets::Budget` de 1 USD con avisos al 80 % y 100 % por correo (condicional: AWS Academy suele bloquearlo).
- Una alerta avisa, **no detiene** el consumo. Logs con retención de 7 días.

## Diapositiva 15 — Pruebas y evidencias
- 26 pruebas unitarias ejecutadas (OK), `cfn-lint` sin errores.
- Pruebas de carga reales de B (latencias p50/p95) en `evidencias/`.
- Integración real en AWS: pendiente de despliegue.

## Diapositiva 16 — Demostración
1. `deploy.sh` → outputs. 2. Crear sesión (QR). 3. Registrar asistencias.
4. Abrir página de coordinación, consultar reporte. 5. Mostrar HTML y bucket privado.

## Diapositiva 17 — Limitaciones
- Sin lista de matriculados no hay ausentes ni %.
- Sin autorización en la API: reportes no completamente privados.
- No se detectan sesiones con 0 asistentes.
- Budgets restringido en Learner Lab.

## Diapositiva 18 — Conclusiones y lecciones
- Serverless cumple el objetivo de costo con amplio margen y escala con el uso.
- Diseñar la consulta alrededor del GSI evita Scans costosos.
- Ser explícito con las limitaciones (seguridad, ausentes) es parte de la ingeniería honesta.

---

## Guion de sustentación (C) — 2 min

"Mi parte son los reportes y los costos. Cuando coordinación pide el reporte de
un curso en una fecha, la API llama a mi Lambda, que consulta la tabla de
asistencias por el índice `curso-fecha-index`, arma un HTML escapando los datos,
lo guarda en un bucket S3 privado y devuelve una URL prefirmada que vence en 5
minutos. Lo mismo corre solo cada noche con EventBridge a las 23:00 de Colombia.
En costos, modelé el sistema completo: con el uso esperado cuesta un centavo al
mes y aun a diez veces el uso no llega a 15 centavos, muy por debajo del dólar.
Lo comparo con una EC2 encendida todo el mes, que costaría ~8 dólares aunque
nadie la use; por eso serverless encaja con clases de 2 días por semana."

### Preguntas y respuestas probables

- **¿Por qué DynamoDB?** Es serverless, on-demand (pagas por solicitud) y escala
  solo en la ráfaga cuando todo el grupo escanea a la vez. Sin servidor que
  mantener.
- **¿Qué es un GSI?** Un índice secundario global: una vista alterna de la tabla
  con otra clave (aquí PK `courseId`, SK `date`) para consultar por curso y
  fecha sin recorrer toda la tabla.
- **¿Por qué Query y no Scan?** Query lee solo los ítems de ese curso y fecha
  usando el índice; Scan leería toda la tabla y cuesta más. Scan solo lo uso
  para descubrir qué cursos tuvieron clase esa noche.
- **¿Qué es una URL prefirmada?** Un enlace temporal firmado que da acceso a un
  objeto privado de S3 por unos minutos, sin hacer público el bucket.
- **¿Por qué el bucket es privado?** Para que los reportes no queden expuestos;
  el único acceso es la URL prefirmada de corta duración.
- **¿Cómo funciona EventBridge?** Una regla con un cron invoca la Lambda a una
  hora fija; no hay servidor escuchando, el evento la despierta.
- **¿Cómo se calcula la fecha en Colombia?** Con `ZoneInfo("America/Bogota")`.
  El cron corre a las 04:00 UTC, que son las 23:00 del día anterior en Colombia,
  así que tomo la fecha del instante del evento, no del reloj UTC.
- **¿Cómo funciona CloudFormation?** Describe toda la infraestructura en YAML;
  un comando crea o actualiza todos los recursos de forma reproducible.
- **¿Por qué el costo es proporcional al uso?** Todos los servicios cobran por
  solicitud o por GB usado, no por tiempo encendido. Sin solicitudes, no hay
  cómputo que pagar.
- **¿Qué pasa si nadie usa el sistema?** El costo tiende a cero: solo quedarían
  unos KB de almacenamiento y logs, y la regla nocturna que no encuentra datos.
- **¿Cómo se calcula el costo por solicitud?** Sumando cada unidad facturable
  que dispara: request de API Gateway, invocación y duración de Lambda, lecturas
  y escrituras de DynamoDB (incluido el GSI) y operaciones de S3.
- **¿Qué limitaciones tiene AWS Academy?** No deja crear roles IAM (usamos
  `LabRole`) y suele bloquear AWS Budgets; por eso el presupuesto es opcional.
- **¿Cómo se evita la inyección HTML?** Todo valor dinámico pasa por
  `html.escape`, así un `studentId` con `<script>` se muestra como texto, no se
  ejecuta.
- **¿Por qué no se pueden calcular ausentes sin lista de matriculados?** El
  sistema solo sabe quién escaneó (presentes). Sin la lista oficial de quién
  debía asistir, no hay con qué comparar, y no se inventan datos.
