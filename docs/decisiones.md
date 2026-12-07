# Decisiones de arquitectura (Nota 2)

> Documento compartido. Las decisiones con prefijo numérico (1-8) son de A
> (infraestructura base, sesiones/QR, hosting y despliegue); las `B-*` son de B
> (registro de asistencia). Reconstruido tras resolver el conflicto de merge
> entre `feature/a-web-hosting-s3` y `feature/b-docs-decisiones`.

| # | Decisión | Alternativas | Elegida | Por qué | Pilar asociado |
|---|---|---|---|---|---|
| 1 | Tipo de API | REST API vs HTTP API | HTTP API (API Gateway v2) | Menor costo y latencia; suficiente para este caso (no se necesitan API keys nativas ni WAF) | Optimización de costos |
| 2 | Cómputo | EC2 / contenedores vs Lambda | Lambda (Python 3.12, arm64, 128 MB) | Sin servidores; costo proporcional al uso; las clases son 2 días/semana | Optimización de costos, Sostenibilidad |
| 3 | Rol IAM de las Lambdas | Rol por Lambda (mínimo privilegio) vs rol compartido existente | `LabRole` (parámetro `NombreRolLambda`) | AWS Academy Learner Lab no permite crear roles IAM. Es una limitación del entorno, no una elección de diseño (ver riesgo abajo) | Seguridad |
| 4 | Generación del QR | Servicio/API externa vs librería local | `segno` (Python puro) empaquetado en el zip | El QR se genera dentro de la app, sin dependencias externas ni costo adicional | Seguridad, Optimización de costos |
| 5 | Facturación DynamoDB | Aprovisionada vs bajo demanda | PAY_PER_REQUEST (on-demand) | Tráfico intermitente y bajo; se paga solo por request | Optimización de costos |
| 6 | Hosting de las páginas web | CloudFront + S3 vs S3 website | S3 website (acceso público de solo lectura) | CloudFront agrega costo y complejidad que el objetivo de <1 USD/mes no justifica; las páginas son estáticas y públicas | Optimización de costos |
| 7 | Bucket de artefactos de despliegue | Dentro de CloudFormation vs fuera, gestionado por scripts | Fuera del stack, creado por `deploy.sh` y borrado por `destroy.sh` | `cloudformation package` necesita el bucket **antes** de que exista el stack (problema del huevo y la gallina). Se gestiona con el par simétrico de scripts | Excelencia operativa |
| 8 | Borrado limpio del bucket web | Vaciado manual documentado vs automático | Custom resource + Lambda que vacía el bucket en `delete-stack` | Cumple el criterio "eliminar el stack sin pasos manuales"; costo ~0 (solo corre en operaciones de CFN) | Excelencia operativa |
| 9 | Protección del endpoint del docente (`POST /sesiones`) | (a) API key + usage plan; (b) secreto compartido en header; (c) solo throttling | Secreto compartido en el header `x-api-secret`, validado en `crear_sesion` con `secrets.compare_digest` (401 si no coincide) | HTTP API v2 no soporta API keys nativas (habría que migrar a REST API, más caro); el header ya estaba contemplado en la config de CORS. Parámetro `SecretoDocente` con `NoEcho`; vacío = endpoint abierto para pruebas | Seguridad |
| 10 | URL del estudiante que codifica el QR (`ScanBaseUrl`) | (a) default placeholder fijo; (b) pasar la URL a mano en cada deploy; (c) resolverla sola desde el stack | Si `ScanBaseUrl` va vacío, `crear_sesion` usa la página del estudiante de **este mismo stack** (`!If` sobre la condición `ScanBaseUrlPorDefecto` → `${BucketWeb.WebsiteURL}/estudiante/index.html`) | Resuelve la dependencia circular A↔B dentro del stack: el QR apunta a la página real del estudiante sin pasos manuales. Solo se pasa un valor para un hosting externo | Excelencia operativa |
| 11 | Reto extra: alerta de inasistencias (destinatario y medio) | (a) correo individual a cada estudiante (SES); (b) un correo-resumen a coordinación (SNS); (c) sin alerta | (b) SNS con **un correo-resumen a coordinación** de los estudiantes que superan el umbral de inasistencia; coordinación avisa a cada estudiante | SNS por email exige confirmar cada dirección: suscribir 30 estudiantes/curso no es práctico (sería SES, fuera de alcance). Un topic + una suscripción confirmada cumple el reto y encaja en la capa gratuita | Excelencia operativa / Optimización de costos |
| 12 | Fuente de matriculados y umbral | (a) tabla DynamoDB; (b) objeto JSON por curso en S3; umbral fijo vs configurable | (b) JSON por curso en S3 (`matriculados/<courseId>.json`) + `UmbralInasistencia` configurable por parámetro (default 50%) | Un archivo por curso es el formato más simple de cargar para coordinación (un `aws s3 cp`), sin tabla ni script. El umbral parametrizable evita recompilar para ajustarlo | Excelencia operativa |
| B-1 | Cómo evitar asistencias duplicadas | (a) Consultar si existe y luego escribir; (b) transacción DynamoDB; (c) validar solo en la página | Clave compuesta `sessionId` + `studentId` y `PutItem` con `attribute_not_exists(sessionId)` | Una sola operación atómica: dos solicitudes simultáneas del mismo estudiante no pueden crear dos filas. La opción (a) deja una ventana de carrera y (b) añade costo y complejidad sin ganancia | Fiabilidad |
| B-2 | Cómo saber si un QR venció | (a) Confiar en el TTL de DynamoDB; (b) comparar `expiresAt` en el código | Comparar `expiresAt` con la hora del servidor en cada registro (410) | El TTL borra con retraso de hasta horas, así que un QR vencido seguiría registrando asistencia. Es el criterio de aceptación "un QR vencido nunca registra" | Seguridad / Fiabilidad |
| B-3 | Lectura de la sesión | Lectura eventualmente consistente (por defecto) | Lectura consistente (`ConsistentRead=True`) en `Sesiones` | Evita un 404 falso si el estudiante escanea justo después de crear la sesión. Cuesta el doble de unidades de lectura, un valor despreciable a este volumen | Fiabilidad |
| B-4 | Modo de capacidad de `Asistencias` | Capacidad aprovisionada | On-demand (`PAY_PER_REQUEST`) | El uso son ráfagas de unos minutos dos días a la semana; se paga por solicitud y no hay capacidad ociosa (HU-04) | Optimización de costos |
| B-5 | Copias de seguridad de `Asistencias` | PITR activado | Sin PITR | Decisión de costo. **Riesgo aceptado:** no hay recuperación a un instante dado ante borrado o corrupción. En producción real se activaría | Optimización de costos (a cambio de Fiabilidad) |
| B-6 | Índice para el reporte | Índice con solo claves o con atributos elegidos; consulta con `Scan` | `curso-fecha-index` (PK `courseId`, SK `date`) con proyección `ALL` | C consulta por curso y fecha sin recorrer la tabla. Los ítems son diminutos, así que proyectar todo cuesta poco y evita lecturas adicionales a la tabla base. Pendiente confirmar con C | Eficiencia de rendimiento |
| B-7 | Cómputo de la Lambda | x86; mayor memoria; empaquetar dependencias | Python 3.12, arm64, 128 MB, código en línea (solo `boto3`, ya incluido en el runtime) | Menor costo por ejecución y despliegue sin paso de empaquetado para esta función | Optimización de costos / Sostenibilidad |
| B-8 | Límite de solicitudes en la API | Un único límite global (5 req/s, ráfaga 10) | Límite propio para `POST /asistencias`: 50 req/s, ráfaga 100 (parámetros de CloudFormation) | Toda la clase escanea casi a la vez; el límite global rechazaría con 429 a estudiantes legítimos. Sigue acotando abuso y gasto | Fiabilidad / Optimización de costos |
| B-9 | Rol IAM de la Lambda | Rol propio de mínimo privilegio | `LabRole` existente (parámetro `NombreRolLambda`) | AWS Academy Learner Lab no permite crear roles. **Limitación del entorno**; ver política mínima abajo | Seguridad |
| B-10 | Validación y respuestas de error | Aceptar cualquier entrada; devolver detalle del error interno | `sessionId` con formato de token, `studentId` numérico de 6 a 12 dígitos; 400 para entrada inválida y 500 genérico sin detalles | Reduce abuso y no filtra información interna. Se añade el 400 al contrato original (200/404/410/409) | Seguridad |
| B-11 | Identidad del estudiante | Lista de matriculados; autenticación (p. ej. Cognito) | Solo el código estudiantil, sin autenticación | El alcance del curso no exige autenticación fuerte. **Limitación documentada:** un estudiante puede registrar el código de otro | Seguridad |
| B-12 | Configuración de la página del estudiante | URL de la API escrita en el código; URL recibida por parámetro de la dirección | Archivo `config.js` aparte, que completa quien despliega | Separa código y entorno. Se descartó recibir la API por parámetro porque permitiría armar enlaces que envíen los datos a otro servidor. El hosting final (S3 estático) está pendiente de acordar con A | Excelencia operativa / Seguridad |

**Revisión 6 pilares Well-Architected:**

| Pilar | ¿Cómo lo cumple nuestro diseño? | Riesgo detectado |
|---|---|---|
| Excelencia operativa | Todo es IaC (`iac/main.yaml`); despliegue y teardown con un comando (`deploy.sh` / `destroy.sh`); validación con `cfn-lint` antes de cada PR; scripts de prueba reproducibles (`probar-asistencia.sh`, `prueba_concurrencia.py`); logs con retención de 7 días | El bucket de artefactos y el LogGroup de autovaciado se gestionan por script, no por CFN (documentado abajo); el despliegue depende de credenciales manuales del Learner Lab |
| Seguridad | QR efímero (expiración corta); validación estricta de entrada en las Lambdas; errores sin detalle interno; expiración verificada en el servidor; escritura condicional contra duplicados; límite de solicitudes por ruta; `POST /sesiones` protegido con secreto en header (decisión 9); CORS configurable por parámetro (`OrigenWebPermitido`) | `LabRole` es permisivo (no hay mínimo privilegio); CORS por defecto en `*` (se fija a la URL web al desplegar en producción); suplantación posible con un código estudiantil ajeno |
| Fiabilidad | DynamoDB on-demand (sin límites de capacidad que agotar); lectura consistente al validar sesiones; escritura condicional sin duplicados bajo concurrencia; servicios administrados; reintentos nativos de API Gateway → Lambda | Sin PITR; sin pruebas automáticas aún para `crear_sesion`; con ráfagas de 100 solicitudes locales hubo latencias altas y, en una corrida, 6 sin respuesta (en la segunda no hubo errores) |
| Eficiencia de rendimiento | Lambda arm64 (mejor precio/rendimiento); 128 MB basta para la carga; HTTP API (menor latencia que REST); dos operaciones DynamoDB por registro (`GetItem` y `PutItem`) | Cold starts posibles por el patrón de uso intermitente (aceptable para el caso) |
| Optimización de costos | Todo serverless y bajo demanda; S3 website en vez de CloudFront; sin EC2; logs con retención corta; límite de solicitudes que acota el gasto ante abuso; objetivo <1 USD/mes | Costo por solicitud por calcular y documentar en `costos.md` |
| Sostenibilidad | arm64 (Graviton, más eficiente); recursos que solo consumen al usarse; clases 2 días/semana sin infraestructura ociosa; retención corta de logs | Los datos de prueba se acumulan en `Asistencias`; hay que borrar el stack al terminar el trabajo (`destroy.sh`) |

## Tabla Sesiones: expiración del QR

La tabla `Sesiones` usa DynamoDB en modo on-demand y TTL sobre el atributo
`expiresAt` (epoch en segundos).

**Importante:** el TTL de DynamoDB elimina los ítems con retraso (puede tardar
horas después de `expiresAt`). Por eso un registro vencido puede seguir existiendo
en la tabla.

Regla para quien valide el token (Lambda `registrar-asistencia`):
no basta con comprobar que el `sessionId` existe. Siempre hay que comparar
`expiresAt` con la hora actual (`int(time.time())`):

- el `sessionId` no existe → 404
- existe pero `expiresAt <= ahora` → 410 (QR expirado)

## Despliegue y borrado limpio del stack (decisiones 7 y 8)

El criterio de aceptación pide que el stack se despliegue y se elimine **sin
pasos manuales**. Hay dos recursos que no pueden vivir dentro de CloudFormation
y se gestionan con los scripts `deploy.sh` / `destroy.sh`:

### Bucket de artefactos (fuera del stack)
`aws cloudformation package` sube el código empaquetado de las Lambdas a un
bucket S3 **antes** de crear el stack. Ese bucket no puede ser parte del stack
que lo necesita para desplegarse (problema del huevo y la gallina). Por eso:

- `deploy.sh` lo crea si no existe (`gtn-<equipo>-artifacts-<cuenta>`).
- `destroy.sh` lo vacía y lo borra al final del teardown.

### Bucket web: autovaciado en el borrado
CloudFormation no borra un bucket S3 que contenga objetos (falla con
`BucketNotEmpty`). Como el bucket web se puebla con `aws s3 sync`, se añadió un
**custom resource** (`VaciarBucketWeb`) respaldado por una Lambda que vacía el
bucket cuando el stack se borra. Así `delete-stack` limpia todo solo. La Lambda
usa el módulo `cfnresponse` (disponible automáticamente al usar `Code: ZipFile`
inline) y su costo es despreciable: solo se ejecuta en operaciones de
CloudFormation, no en el uso normal de la app.

### Hallazgo: LogGroup huérfano de la Lambda de autovaciado
La Lambda de autovaciado **escribe logs mientras el stack se está borrando**.
AWS Lambda recrea su LogGroup justo después de que CloudFormation lo elimina, lo
que deja un LogGroup huérfano. Si ese LogGroup se declara en la plantilla, el
siguiente `deploy` falla en la validación temprana
(`AWS::EarlyValidation::ResourceExistenceCheck`: "el recurso ya existe").

**Solución adoptada** (verificada con un ciclo real deploy → destroy → redeploy
en AWS): no declarar el LogGroup de esa Lambda en CloudFormation (dejar que
Lambda lo gestione) y borrarlo en `destroy.sh`. Los LogGroups de
`crear-sesion` y `registrar-asistencia` sí se gestionan en la plantilla, porque
esas Lambdas no se ejecutan durante el borrado y no recrean nada.

> Limitación conocida: el `destroy.sh` espera unos segundos (`sleep`) antes de
> borrar ese LogGroup para atajar la condición de carrera con la escritura de la
> Lambda. No está garantizado al 100%; si reaparece, es un residuo inofensivo
> (no rompe el redeploy ni tiene costo relevante).

## Riesgo documentado: rol `LabRole` (decisiones 3 y B-9)

El acuerdo del equipo pide mínimo privilegio (un rol por Lambda). En AWS Academy
Learner Lab **no se pueden crear roles IAM**, así que todas las Lambdas usan el
rol compartido `LabRole`, que es permisivo. Es una limitación del entorno, no
una elección de diseño. Si el entorno final permite crear roles, se debe migrar
a un rol por Lambda con permisos acotados a sus tablas y buckets.

### Política IAM mínima (referencia, no aplicada en el Learner Lab)
Es la política que tendría el rol propio de `registrar-asistencia` fuera del Learner Lab:
- `dynamodb:GetItem` solo sobre la tabla `Sesiones`.
- `dynamodb:PutItem` solo sobre la tabla `Asistencias`.
- `logs:CreateLogStream` y `logs:PutLogEvents` solo sobre el grupo de logs de la función.

En el Learner Lab se usa `LabRole`, que es más amplio. El riesgo se acota porque el código solo ejecuta esas dos operaciones.

## Pruebas realizadas (insumo para el informe)
- Casos funcionales (`scripts/probar-asistencia.sh`): 200, 409, 404, 410 y 400, todos con el resultado esperado en AWS real (captura en `evidencias/`).
- Concurrencia (`scripts/prueba_concurrencia.py`, 100 solicitudes simultáneas por escenario):
  - Mismo estudiante ×100: una sola solicitud con 200 y 99 con 409, en todas las corridas. No hay duplicados.
  - 100 estudiantes distintos: en la segunda corrida, 100 solicitudes con 200 (p50 2684 ms, p95 15779 ms); en la primera, 94 con 200 y 6 sin respuesta.
  - Reportes en `evidencias/concurrencia-*.md`.

## Protección del endpoint del docente (decisión 9)

`POST /sesiones` lo usa solo el docente para generar QR. Sin protección, cualquiera
podría crear sesiones y generar carga/costo. Se eligió un **secreto compartido en
header** por encima de API key + usage plan porque:

- HTTP API v2 (API Gateway v2) **no** soporta API keys nativas ni usage plans; eso
  es exclusivo de REST API (v1), que es más cara y pesada para este caso.
- El header `x-api-secret` ya estaba permitido en la configuración de CORS, así que
  no hubo que cambiar el contrato de la API.

**Cómo funciona:**

1. Parámetro de CloudFormation `SecretoDocente` (`NoEcho: true`, nunca va al repo).
   Se pasa al desplegar: `./scripts/deploy.sh <equipo> SecretoDocente=<valor>`.
2. Se inyecta como variable de entorno `API_SECRET` en la Lambda `crear_sesion`.
3. `crear_sesion` lee el header `x-api-secret` (sin distinguir mayúsculas) y lo
   compara con `secrets.compare_digest` (tiempo constante, no filtra el secreto por
   diferencias de tiempo de respuesta). Si no coincide, responde `401`.
4. Si `SecretoDocente` queda vacío, la validación se desactiva (endpoint abierto).
   Útil para pruebas; en la demo/producción se pasa un secreto real.

La página del docente debe enviar el header `x-api-secret` con el mismo valor. Como
el secreto viajaría al navegador, esta protección frena el abuso anónimo pero no
sustituye a una autenticación real (fuera del alcance del curso; ver decisión B-11).

### CORS
`AllowOrigins` se controla con el parámetro `OrigenWebPermitido`. Por defecto es `"*"`
para no romper pruebas locales; en producción se fija a la URL del sitio web del
equipo (output `WebUrlBase`) al desplegar:
`./scripts/deploy.sh <equipo> OrigenWebPermitido=http://gtn-<equipo>-web-<cuenta>.s3-website-us-east-1.amazonaws.com`

## Integración del QR con la página del estudiante (decisión 10)

El QR que genera el docente codifica `<ScanBaseUrl>?s=<sessionId>` y debe abrir la
página del estudiante. Esa página (de B) vive en el **mismo bucket web** que crea A,
pero su URL solo existe tras desplegar el stack (depende del nombre del equipo y de
la cuenta). Para no dejar un placeholder ni exigir pasos manuales:

- El parámetro `ScanBaseUrl` va **vacío por defecto**.
- Una condición (`ScanBaseUrlPorDefecto`) detecta ese caso e inyecta en la Lambda
  `crear_sesion` la URL del estudiante de este stack:
  `${BucketWeb.WebsiteURL}/estudiante/index.html`.
- Si se pasa un valor (hosting externo), se usa ese en su lugar.

Verificado en AWS (flujo completo): el docente genera un QR → el `scanUrl` apunta a
la página real del estudiante del stack (HTTP 200) → con ese `sessionId` el estudiante
registra asistencia (200) y un segundo intento da 409. Todo sin configuración manual.

> **Nota para B:** se renombró `app/web/estudiante/Index.html` a `index.html`
> (minúscula). S3 website distingue mayúsculas y sirve `index.html` como documento
> índice; con `Index.html` la URL estándar daba 404 y la página no era alcanzable
> desde el QR. El nombre en minúscula es la convención de las tres páginas.
