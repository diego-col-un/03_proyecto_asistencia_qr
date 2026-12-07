# Presentación final — Sistema de asistencia con QR (serverless)

> Formato por diapositivas, listo para trasladar a PowerPoint. Refleja el estado
> real del repositorio: las tres historias (A, B, C) y el reto extra están
> implementados y probados en AWS.

---

## Diapositiva 1 — Portada
- **Sistema de asistencia con QR (serverless)** · Proyecto 03
- Gestión de Tecnologías en la Nube · 2026-2
- Equipo: Alejandro Ospina Parra (A · HU-01), B (HU-02), C (HU-03/HU-04)

## Diapositiva 2 — Problema
- El llamado a lista consume ~10 min por sesión de laboratorio.
- Las clases son 2 días/semana: un servidor encendido estaría ocioso el 95 % del tiempo.
- Se necesita: QR único por sesión, registro instantáneo y reporte automático, sin pagar servidores ociosos.

## Diapositiva 3 — Objetivos
- Registro de asistencia por QR efímero.
- Reporte automático por curso y fecha.
- Infraestructura 100 % serverless, costo ≤ 1 USD/mes, todo en CloudFormation.
- Despliegue y eliminación del stack con un solo comando.

## Diapositiva 4 — Historias de usuario
- **HU-01 (A):** el docente genera un QR único y efímero.
- **HU-02 (B):** el estudiante escanea y ve confirmación inmediata.
- **HU-03 (C):** reporte automático por curso y fecha.
- **HU-04 (C):** costo proporcional al uso.
- **Reto extra (A):** alerta de inasistencias por correo (SNS).

## Diapositiva 5 — Arquitectura serverless
- API Gateway (HTTP v2) · Lambda (Python 3.12, arm64) · DynamoDB (on-demand) · S3 · EventBridge · SNS · CloudFormation.
- Sin EC2, sin contenedores. Rol compartido `LabRole` (AWS Academy).
- Diagrama completo en `docs/arquitectura.png` (fuente editable `docs/arquitectura.mmd`).

## Diapositiva 6 — Flujo del docente y el QR (A, HU-01)
- Página del docente (S3) → `POST /sesiones` con header `x-api-secret`.
- Lambda `crear-sesion` valida el curso, genera un `sessionId` aleatorio, lo guarda en DynamoDB con TTL y devuelve el **QR en SVG** (librería `segno`, sin servicios externos).
- El QR codifica la URL de la página del estudiante de este mismo stack; cuenta regresiva y regeneración automática al vencer.

## Diapositiva 7 — Flujo del estudiante (B, HU-02)
- Estudiante escanea el QR → página web (S3) → `POST /asistencias`.
- Validación de sesión con lectura consistente; expiración verificada en el servidor (no depende del TTL).
- Escritura condicional: sin duplicados aun con todo el grupo escaneando a la vez (200/404/410/409/400).

## Diapositiva 8 — Flujo de reportes (C, HU-03)
- `GET /reportes?courseId&date` → Lambda `generar-reporte`.
- Query al GSI `curso-fecha-index`, HTML escapado, PUT en S3 privado, URL prefirmada.
- Reutiliza reporte de fechas pasadas; regenera el del día en curso.

## Diapositiva 9 — Seguridad
- **Endpoint del docente protegido:** `POST /sesiones` exige el header `x-api-secret`, validado con comparación en tiempo constante (401 si no coincide). Parámetro `SecretoDocente` (`NoEcho`).
- **CORS configurable** por parámetro (`OrigenWebPermitido`); se fija a la URL del sitio al desplegar en producción.
- **Bucket de reportes privado:** bloqueos públicos activos, `BucketOwnerEnforced`, SSE-S3, política solo-HTTPS; acceso solo por URL prefirmada de 300 s.
- **Honesto:** sin lista de matriculados no hay autenticación de estudiante; un código ajeno podría registrarse. Documentado como limitación de alcance.

## Diapositiva 10 — Automatización (EventBridge)
- Reporte diario: `cron(0 4 * * ? *)` = 23:00 Colombia; fecha lógica desde el `time` del evento.
- Alerta de inasistencias: regla **semanal** (lunes 07:00 Colombia).
- **Limitación:** no se detectan sesiones con cero asistentes (no dejan rastro en Asistencias).

## Diapositiva 11 — Reto extra: alerta de inasistencias (A)
- Coordinación sube la lista de matriculados por curso a S3 (`matriculados/<courseId>.json`).
- La regla semanal calcula el **% de inasistencia de cada estudiante sobre las clases ya dadas**.
- Si supera el umbral configurable (`UmbralInasistencia`, 50 % por defecto), entra en un **correo-resumen** que se publica en un topic SNS dirigido a coordinación.
- **Decisión:** un correo a coordinación (SNS), no a cada estudiante (sería SES). Coordinación avisa a cada uno.
- Verificado en AWS: 4 estudiantes en riesgo detectados y alerta entregada por correo.

## Diapositiva 12 — Escenario de uso
- 10 cursos × 30 estudiantes × 2 sesiones/semana × 4 semanas = 80 sesiones/mes, ~2 040 registros/mes.

## Diapositiva 13 — Costo por solicitud (bruto, us-east-1)
| Operación | USD/solicitud |
|---|---|
| Crear sesión | 0,00000303 |
| Registrar asistencia | 0,00000437 |
| Reporte automático | 0,00001162 |
| Reporte bajo demanda | 0,00001262 |
| Consultar reporte existente | 0,00000200 |
- Una solicitud factura varias unidades (p. ej. la escritura de asistencia duplica en el GSI).

## Diapositiva 14 — Proyección mensual
| Escenario | Bruto | Con free tier |
|---|---|---|
| Sin uso | 0,00 | 0,00 |
| Esperado | 0,013 | 0,009 |
| Doble | 0,027 | 0,019 |
| 10× | 0,133 | 0,092 |
- **Objetivo ≤ 1 USD/mes: cumplido con ~75× de margen (uso esperado).**
- El reto SNS no mueve la aguja: EventBridge gratis, SNS con 1 000 correos/mes gratis.

## Diapositiva 15 — Serverless vs. tradicional
- EC2 `t3.micro` 730 h ≈ 7,6 USD/mes **fijos**, encendida aunque nadie use el sistema.
- Serverless: ~0,01 USD/mes con uso esperado y ~0 sin uso. ~600× más barato para carga intermitente.

## Diapositiva 16 — Presupuesto y monitoreo
- `AWS::Budgets::Budget` de 1 USD con avisos al 80 % y 100 % por correo (condicional: AWS Academy suele bloquearlo).
- Una alerta avisa, **no detiene** el consumo. Logs con retención de 7 días.

## Diapositiva 17 — Pruebas y evidencias
- **58 pruebas unitarias** (32 de `crear-sesion` + 26 de `generar-reporte`), todas OK, sin AWS ni costos.
- `cfn-lint` sin errores sobre la plantilla.
- Pruebas de carga reales de B (latencias p50/p95) en `evidencias/`.
- **Integración real en AWS verificada:** flujo completo docente → QR → estudiante → registro; despliegue y teardown limpios en un comando; reto SNS entregando correo.

## Diapositiva 18 — Despliegue reproducible
- `./scripts/deploy.sh <equipo>` empaqueta las Lambdas, sube artefactos, despliega el stack y publica las páginas web con su `config.js`.
- `./scripts/destroy.sh <equipo>` elimina todo sin pasos manuales (incluye vaciar los buckets).
- Todo en una sola plantilla `iac/main.yaml`; nada se crea a mano en consola.

## Diapositiva 19 — Demostración
1. `deploy.sh` → outputs. 2. Crear sesión (QR) en la página del docente. 3. Escanear y registrar asistencias.
4. Página de coordinación: consultar reporte, mostrar HTML y bucket privado.
5. Subir matriculados y disparar la alerta de inasistencias → correo.

## Diapositiva 20 — Limitaciones
- Sin lista de matriculados, un curso no entra en la alerta ni calcula ausentes.
- Sin autenticación de estudiante: un código ajeno podría registrarse (alcance del curso).
- No se detectan sesiones con 0 asistentes.
- `LabRole` es más amplio que el mínimo privilegio (limitación de AWS Academy).
- Budgets suele estar restringido en Learner Lab (por eso es condicional).

## Diapositiva 21 — Conclusiones y lecciones
- Serverless cumple el objetivo de costo con amplio margen y escala con el uso.
- Diseñar la consulta alrededor del GSI evita Scans costosos.
- Resolver dependencias dentro del stack (QR → página real, config.js automático) evita pasos manuales.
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

## Guion de sustentación (A) — 2 min

"Mi parte es la generación del QR y la base de la infraestructura. El docente
abre su página, pone el curso y pulsa un botón: mi Lambda `crear-sesion` valida
los datos, genera un identificador aleatorio de sesión, lo guarda en DynamoDB con
expiración y devuelve un QR en SVG generado dentro de la propia app, sin servicios
externos. Ese QR apunta a la página del estudiante del mismo stack, así que el
flujo funciona sin configurar URLs a mano. Protegí el endpoint del docente con un
secreto en el header y dejé el CORS configurable. Además monté el despliegue y el
borrado del stack en un solo comando cada uno, y el reto extra: una alerta semanal
por correo con los estudiantes que superan un umbral de inasistencia, calculada
sobre las clases ya dadas y enviada a coordinación por SNS."

### Preguntas y respuestas probables

- **¿Cómo se genera el QR sin servicios externos?** Con la librería `segno` en
  Python, empaquetada con la Lambda; produce el SVG en memoria. No se llama a
  ninguna API de terceros.
- **¿Cómo se protege el endpoint del docente?** Con un secreto compartido en el
  header `x-api-secret` que valida la Lambda con comparación en tiempo constante;
  si no coincide, responde 401. HTTP API v2 no tiene API keys nativas, por eso el
  secreto en header en vez de un usage plan.
- **¿Por qué el QR apunta solo a la página del estudiante?** Si no se pasa una URL
  externa, CloudFormation inyecta la URL de la página del estudiante de este mismo
  stack; así no hay que configurar nada a mano y el QR siempre lleva a una página
  real.
- **¿Cómo se calcula la inasistencia si no se sabe el total de clases del semestre?**
  Se mide sobre las clases ya dadas: cada sesión distinta con al menos un asistente
  cuenta como clase dada, y las faltas son las clases dadas menos las sesiones a las
  que el estudiante asistió.
- **¿Por qué la alerta va a coordinación y no a cada estudiante?** SNS por correo
  exige confirmar cada dirección; suscribir 30 estudiantes por curso no es práctico
  (eso sería SES). Un correo-resumen a coordinación cumple el reto y es gratis.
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
