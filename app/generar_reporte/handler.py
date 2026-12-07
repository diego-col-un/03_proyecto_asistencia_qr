"""Lambda generar-reporte (Integrante C, HU-03).

Dos formas de ejecucion:

1. HTTP via API Gateway (HTTP API v2):
     GET /reportes?courseId=GC-101&date=2026-11-30
     Salida: 200 {"url": "<URL prefirmada del HTML>"}

2. Programada via EventBridge (regla diaria):
     Genera el reporte de cada curso que tuvo asistencias en la fecha logica
     (hora de Colombia derivada del timestamp del evento).

El reporte es un HTML autocontenido (sin CDN ni JS externo) que se guarda en
un bucket S3 privado en reportes/{courseId}/{date}.html. El acceso se hace con
una URL prefirmada de corta duracion.

Solo biblioteca estandar + boto3 (ya presente en el runtime de Lambda).
"""
import html
import json
import os
import re
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

# --- Configuracion por variables de entorno (sin credenciales en el codigo) ---
TABLA_ASISTENCIAS = os.environ.get("TABLA_ASISTENCIAS", "")
INDICE_CURSO_FECHA = os.environ.get("INDICE_CURSO_FECHA", "curso-fecha-index")
BUCKET_REPORTES = os.environ.get("BUCKET_REPORTES", "")
PREFIJO_REPORTES = os.environ.get("PREFIJO_REPORTES", "reportes")
URL_EXPIRA_SEG = int(os.environ.get("URL_EXPIRA_SEG", "300"))
ZONA_HORARIA = os.environ.get("ZONA_HORARIA", "America/Bogota")

# --- Reto extra (Integrante A): alerta de inasistencias por SNS ---
BUCKET_MATRICULADOS = os.environ.get("BUCKET_MATRICULADOS", "")
TOPIC_INASISTENCIAS_ARN = os.environ.get("TOPIC_INASISTENCIAS_ARN", "")
UMBRAL_INASISTENCIA = int(os.environ.get("UMBRAL_INASISTENCIA", "50"))

NOMBRE_SISTEMA = "Sistema de asistencia con QR"

# courseId: igual criterio que la Lambda de A (2 a 20 car.: letras, numeros, - o _).
# Esto ademas impide que el valor altere la ruta S3 (nada de "/", "..", etc.).
COURSE_RE = re.compile(r"^[A-Za-z0-9_-]{2,20}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

_dynamodb = None
_s3 = None
_sns = None


# ---------------------------------------------------------------------------
# Clientes perezosos (facilita las pruebas con Stubber y arranques en frio)
# ---------------------------------------------------------------------------
def _get_dynamodb():
    global _dynamodb
    if _dynamodb is None:
        _dynamodb = boto3.client("dynamodb")
    return _dynamodb


def _get_s3():
    global _s3
    if _s3 is None:
        # SigV4 explicito: las URL prefirmadas lo requieren en varias regiones.
        _s3 = boto3.client("s3", config=Config(signature_version="s3v4"))
    return _s3


def _get_sns():
    global _sns
    if _sns is None:
        _sns = boto3.client("sns")
    return _sns


# ---------------------------------------------------------------------------
# Fechas y zona horaria
# ---------------------------------------------------------------------------
def obtener_fecha_colombia(timestamp=None):
    """Fecha YYYY-MM-DD en America/Bogota.

    Si se pasa un timestamp (epoch en segundos, p. ej. el del evento de
    EventBridge), se usa ese instante; asi un reintento conserva la fecha
    logica original. Sin timestamp usa 'ahora'.
    """
    if timestamp is None:
        momento = datetime.now(timezone.utc)
    else:
        momento = datetime.fromtimestamp(timestamp, tz=timezone.utc)
    return momento.astimezone(ZoneInfo(ZONA_HORARIA)).strftime("%Y-%m-%d")


def obtener_fecha_hora_colombia():
    """Fecha y hora legible 'YYYY-MM-DD HH:MM:SS (America/Bogota)' para el pie del HTML."""
    ahora = datetime.now(ZoneInfo(ZONA_HORARIA))
    return ahora.strftime("%Y-%m-%d %H:%M:%S") + f" ({ZONA_HORARIA})"


# ---------------------------------------------------------------------------
# Validacion
# ---------------------------------------------------------------------------
class ParametroInvalido(ValueError):
    """Se lanza cuando courseId o date no cumplen el formato (produce HTTP 400)."""


def validar_parametros(course_id, date):
    """Valida courseId y date. Devuelve (course_id, date) normalizados o lanza ParametroInvalido."""
    if not isinstance(course_id, str) or not COURSE_RE.match(course_id):
        raise ParametroInvalido(
            "courseId es obligatorio (2 a 20 caracteres: letras, numeros, - o _)"
        )
    if not isinstance(date, str) or not DATE_RE.match(date):
        raise ParametroInvalido("date es obligatorio con formato YYYY-MM-DD")
    # Que el patron YYYY-MM-DD no baste: debe ser una fecha real (rechaza 2026-13-40).
    try:
        datetime.strptime(date, "%Y-%m-%d")
    except ValueError:
        raise ParametroInvalido("date no es una fecha valida (use YYYY-MM-DD)")
    return course_id, date


# ---------------------------------------------------------------------------
# Consulta a DynamoDB (Query sobre el GSI, con paginacion completa)
# ---------------------------------------------------------------------------
def consultar_asistencias(course_id, date):
    """Consulta la tabla Asistencias por curso y fecha usando el GSI curso-fecha-index.

    Usa Query (no Scan) y pagina con ExclusiveStartKey/LastEvaluatedKey.
    No usa ConsistentRead (un GSI no admite lecturas fuertemente consistentes).
    Devuelve una lista de dicts planos con las claves presentes en cada item.
    """
    cliente = _get_dynamodb()
    items = []
    start_key = None
    while True:
        kwargs = {
            "TableName": TABLA_ASISTENCIAS,
            "IndexName": INDICE_CURSO_FECHA,
            "KeyConditionExpression": "courseId = :c AND #d = :f",
            # 'date' es palabra reservada en DynamoDB: se usa un alias.
            "ExpressionAttributeNames": {"#d": "date"},
            "ExpressionAttributeValues": {
                ":c": {"S": course_id},
                ":f": {"S": date},
            },
        }
        if start_key:
            kwargs["ExclusiveStartKey"] = start_key
        respuesta = cliente.query(**kwargs)
        for item in respuesta.get("Items", []):
            items.append(_desempaquetar(item))
        start_key = respuesta.get("LastEvaluatedKey")
        if not start_key:
            break
    return items


def _desempaquetar(item):
    """Convierte un item de DynamoDB (formato de bajo nivel) a un dict plano simple.

    Solo interesan atributos string/numero; se ignora lo que no se reconozca
    sin romper (datos inesperados no deben tumbar el reporte).
    """
    plano = {}
    for clave, valor in item.items():
        if "S" in valor:
            plano[clave] = valor["S"]
        elif "N" in valor:
            plano[clave] = valor["N"]
        # otros tipos (M, L, BOOL, ...) se omiten: no se esperan en Asistencias
    return plano


# ---------------------------------------------------------------------------
# Generacion del HTML
# ---------------------------------------------------------------------------
def _fmt_hora_registro(registered_at):
    """registeredAt es epoch en segundos (string). Lo muestra en hora de Colombia."""
    if not registered_at:
        return ""
    try:
        epoch = int(registered_at)
    except (TypeError, ValueError):
        return ""
    momento = datetime.fromtimestamp(epoch, tz=timezone.utc).astimezone(
        ZoneInfo(ZONA_HORARIA)
    )
    return momento.strftime("%Y-%m-%d %H:%M:%S")


def generar_html(course_id, date, registros, lista_matriculados=None):
    """Construye el HTML del reporte.

    registros: lista de dicts con al menos studentId; puede traer sessionId y
    registeredAt. Todos los valores dinamicos se escapan con html.escape.

    lista_matriculados: opcional. Si se entrega (lista de studentId), se
    calculan presentes/ausentes/porcentaje. Si es None, el reporte solo informa
    estudiantes presentes y lo dice explicitamente (no se inventan ausentes).
    """
    esc = lambda v: html.escape(str(v), quote=True)  # noqa: E731

    total_registros = len(registros)
    # Estudiantes unicos: un alumno puede figurar en 2 sesiones del mismo curso/fecha.
    presentes = sorted({r.get("studentId", "") for r in registros if r.get("studentId")})
    total_presentes = len(presentes)
    sesiones = sorted({r.get("sessionId", "") for r in registros if r.get("sessionId")})

    generado = obtener_fecha_hora_colombia()

    partes = []
    partes.append("<!doctype html>")
    partes.append('<html lang="es"><head><meta charset="utf-8">')
    partes.append('<meta name="viewport" content="width=device-width, initial-scale=1">')
    partes.append(f"<title>Reporte {esc(course_id)} {esc(date)}</title>")
    partes.append("<style>")
    partes.append(
        "body{font:16px/1.5 system-ui,-apple-system,'Segoe UI',Roboto,sans-serif;"
        "margin:0;padding:24px;background:#f5f6f8;color:#1b1f24}"
        "main{max-width:900px;margin:0 auto;background:#fff;border:1px solid #d0d5dc;"
        "border-radius:14px;padding:24px}"
        "h1{font-size:1.4rem;margin:0 0 4px}h2{font-size:1.1rem;margin:24px 0 8px}"
        ".sub{color:#5b6572;margin:0 0 16px}"
        ".meta{display:flex;flex-wrap:wrap;gap:12px;margin:16px 0}"
        ".card{flex:1;min-width:140px;background:#f0f4fb;border:1px solid #d0d5dc;"
        "border-radius:10px;padding:12px}"
        ".card .n{font-size:1.6rem;font-weight:700;color:#1f5fd1}"
        ".card .l{color:#5b6572;font-size:.9rem}"
        "table{width:100%;border-collapse:collapse;margin-top:8px}"
        "th,td{text-align:left;padding:8px 10px;border-bottom:1px solid #e3e7ec}"
        "th{background:#f0f4fb;color:#1b1f24}"
        ".vacio{background:#fff1d6;color:#8a5a00;border:1px solid #f0c066;"
        "border-radius:10px;padding:14px;margin-top:12px}"
        ".nota{color:#5b6572;font-size:.9rem;margin-top:8px}"
        "footer{color:#5b6572;font-size:.85rem;margin-top:24px;"
        "border-top:1px solid #e3e7ec;padding-top:12px}"
    )
    partes.append("</style></head><body><main>")
    partes.append(f"<h1>{esc(NOMBRE_SISTEMA)}</h1>")
    partes.append('<p class="sub">Reporte de asistencia por curso y fecha</p>')

    partes.append('<div class="meta">')
    partes.append(f'<div class="card"><div class="l">Curso</div><div class="n">{esc(course_id)}</div></div>')
    partes.append(f'<div class="card"><div class="l">Fecha</div><div class="n">{esc(date)}</div></div>')
    partes.append(
        f'<div class="card"><div class="l">Estudiantes presentes</div>'
        f'<div class="n">{total_presentes}</div></div>'
    )
    partes.append(
        f'<div class="card"><div class="l">Registros de asistencia</div>'
        f'<div class="n">{total_registros}</div></div>'
    )
    if len(sesiones) > 1:
        partes.append(
            f'<div class="card"><div class="l">Sesiones del dia</div>'
            f'<div class="n">{len(sesiones)}</div></div>'
        )
    partes.append("</div>")

    # --- Resumen de matriculados (solo si hay lista oficial) ---
    if lista_matriculados is not None:
        matriculados = sorted(set(lista_matriculados))
        total_matriculados = len(matriculados)
        set_presentes = set(presentes)
        ausentes = [m for m in matriculados if m not in set_presentes]
        pct = (total_presentes / total_matriculados * 100) if total_matriculados else 0.0
        partes.append("<h2>Resumen frente a matriculados</h2>")
        partes.append('<div class="meta">')
        partes.append(f'<div class="card"><div class="l">Matriculados</div><div class="n">{total_matriculados}</div></div>')
        partes.append(f'<div class="card"><div class="l">Presentes</div><div class="n">{total_presentes}</div></div>')
        partes.append(f'<div class="card"><div class="l">Ausentes</div><div class="n">{len(ausentes)}</div></div>')
        partes.append(f'<div class="card"><div class="l">Asistencia</div><div class="n">{pct:.1f}%</div></div>')
        partes.append("</div>")
        if ausentes:
            partes.append("<h2>Estudiantes ausentes</h2>")
            partes.append("<table><thead><tr><th>Identificador de estudiante</th></tr></thead><tbody>")
            for est in ausentes:
                partes.append(f"<tr><td>{esc(est)}</td></tr>")
            partes.append("</tbody></table>")
    else:
        partes.append(
            '<p class="nota">No se cargo una lista oficial de matriculados: este '
            "reporte solo puede identificar a los estudiantes presentes. No es "
            "posible calcular ausentes ni porcentaje de asistencia.</p>"
        )

    # --- Tabla de presentes ---
    partes.append("<h2>Estudiantes presentes</h2>")
    if total_registros == 0:
        partes.append(
            '<div class="vacio">No hay registros de asistencia para este curso y '
            "fecha.</div>"
        )
    else:
        mostrar_sesion = len(sesiones) > 1
        partes.append("<table><thead><tr><th>Estudiante</th>")
        if mostrar_sesion:
            partes.append("<th>Sesion</th>")
        partes.append("<th>Hora de registro</th></tr></thead><tbody>")
        # Ordena por studentId y luego por hora para una lectura estable.
        for r in sorted(
            registros,
            key=lambda x: (x.get("studentId", ""), x.get("registeredAt", "")),
        ):
            partes.append("<tr>")
            partes.append(f"<td>{esc(r.get('studentId', ''))}</td>")
            if mostrar_sesion:
                partes.append(f"<td>{esc(r.get('sessionId', ''))}</td>")
            partes.append(f"<td>{esc(_fmt_hora_registro(r.get('registeredAt')))}</td>")
            partes.append("</tr>")
        partes.append("</tbody></table>")
        if mostrar_sesion:
            partes.append(
                '<p class="nota">Hubo varias sesiones del curso en esta fecha. '
                "Los registros cuentan asistencias; los estudiantes presentes se "
                "cuentan una sola vez aunque hayan asistido a mas de una sesion.</p>"
            )

    partes.append(f"<footer>Generado el {esc(generado)}</footer>")
    partes.append("</main></body></html>")
    return "".join(partes)


# ---------------------------------------------------------------------------
# S3: guardar y firmar
# ---------------------------------------------------------------------------
def clave_s3(course_id, date):
    """Ruta del objeto en S3: reportes/{courseId}/{date}.html (idempotente)."""
    return f"{PREFIJO_REPORTES}/{course_id}/{date}.html"


def guardar_reporte_s3(course_id, date, contenido_html):
    """Sube el HTML al bucket privado. Devuelve la clave del objeto.

    Mismo curso/fecha => misma clave => se sobrescribe (idempotente, sin duplicados).
    """
    clave = clave_s3(course_id, date)
    _get_s3().put_object(
        Bucket=BUCKET_REPORTES,
        Key=clave,
        Body=contenido_html.encode("utf-8"),
        ContentType="text/html; charset=utf-8",
    )
    return clave


def existe_reporte(clave):
    """True si el objeto ya existe en el bucket (para decidir si se regenera)."""
    try:
        _get_s3().head_object(Bucket=BUCKET_REPORTES, Key=clave)
        return True
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") in ("404", "NoSuchKey", "NotFound"):
            return False
        raise


def generar_url_prefirmada(clave):
    """URL prefirmada GET de corta duracion. No se registra en logs."""
    return _get_s3().generate_presigned_url(
        "get_object",
        Params={"Bucket": BUCKET_REPORTES, "Key": clave},
        ExpiresIn=URL_EXPIRA_SEG,
    )


# ---------------------------------------------------------------------------
# Logica de alto nivel: generar y publicar un reporte
# ---------------------------------------------------------------------------
def generar_y_guardar(course_id, date, lista_matriculados=None):
    """Consulta asistencias, arma el HTML y lo guarda en S3. Devuelve la clave."""
    registros = consultar_asistencias(course_id, date)
    contenido = generar_html(course_id, date, registros, lista_matriculados)
    return guardar_reporte_s3(course_id, date, contenido)


# ---------------------------------------------------------------------------
# Respuestas HTTP
# ---------------------------------------------------------------------------
def construir_respuesta_http(status, cuerpo):
    return {
        "statusCode": status,
        "headers": {
            "Content-Type": "application/json",
            "Cache-Control": "no-store",
            "Access-Control-Allow-Origin": "*",
        },
        "body": json.dumps(cuerpo, ensure_ascii=False),
    }


# ---------------------------------------------------------------------------
# Punto de entrada por API Gateway (GET /reportes)
# ---------------------------------------------------------------------------
def procesar_solicitud_api(event):
    params = event.get("queryStringParameters") or {}
    course_id = params.get("courseId")
    date = params.get("date")
    try:
        course_id, date = validar_parametros(course_id, date)
    except ParametroInvalido as exc:
        return construir_respuesta_http(400, {"error": str(exc)})

    if not BUCKET_REPORTES or not TABLA_ASISTENCIAS:
        print("ERROR de configuracion: faltan BUCKET_REPORTES o TABLA_ASISTENCIAS")
        return construir_respuesta_http(500, {"error": "Error interno de configuracion"})

    clave = clave_s3(course_id, date)
    hoy = obtener_fecha_colombia()
    try:
        # Estrategia anti-desactualizacion: si el reporte es del dia en curso,
        # se regenera siempre (pueden seguir llegando asistencias). Para fechas
        # pasadas se reutiliza el objeto si ya existe (los datos ya no cambian).
        if date == hoy or not existe_reporte(clave):
            clave = generar_y_guardar(course_id, date)
        url = generar_url_prefirmada(clave)
    except ClientError as exc:
        # No se registra la URL ni datos sensibles; solo el tipo de error de AWS.
        print(f"ERROR de AWS al generar el reporte: {exc.response.get('Error', {}).get('Code')}")
        return construir_respuesta_http(500, {"error": "No se pudo generar el reporte"})

    return construir_respuesta_http(200, {"url": url})


# ---------------------------------------------------------------------------
# Punto de entrada por EventBridge (regla diaria)
# ---------------------------------------------------------------------------
def _timestamp_evento(event):
    """Epoch en segundos del campo 'time' del evento de EventBridge, si existe.

    'time' viene en ISO-8601 UTC (p. ej. 2026-11-30T04:00:00Z). Permite que un
    reintento conserve la fecha logica. Si no esta, se devuelve None (usa ahora).
    """
    raw = event.get("time")
    if not raw:
        return None
    try:
        return int(
            datetime.fromisoformat(raw.replace("Z", "+00:00")).timestamp()
        )
    except (ValueError, AttributeError):
        return None


def _descubrir_cursos(date):
    """Descubre los cursos con asistencias en 'date' mediante un Scan paginado.

    Limitacion documentada: el GSI curso-fecha-index permite consultar un curso
    conocido por fecha, pero no listar todos los cursos solo por fecha. La tabla
    Sesiones tiene TTL y sus sesiones pueden haber expirado, asi que no es fuente
    fiable de noche. Se usa un Scan filtrado por date sobre Asistencias como
    mecanismo de descubrimiento. Consecuencia: NO se detectan sesiones con cero
    asistentes (no dejan rastro en Asistencias). El volumen mensual es bajo
    (pocos miles de items), por lo que el costo del Scan es despreciable.
    """
    cliente = _get_dynamodb()
    cursos = set()
    start_key = None
    while True:
        kwargs = {
            "TableName": TABLA_ASISTENCIAS,
            "FilterExpression": "#d = :f",
            "ExpressionAttributeNames": {"#d": "date"},
            "ExpressionAttributeValues": {":f": {"S": date}},
            "ProjectionExpression": "courseId",
        }
        if start_key:
            kwargs["ExclusiveStartKey"] = start_key
        respuesta = cliente.scan(**kwargs)
        for item in respuesta.get("Items", []):
            if "courseId" in item and "S" in item["courseId"]:
                cursos.add(item["courseId"]["S"])
        start_key = respuesta.get("LastEvaluatedKey")
        if not start_key:
            break
    return sorted(cursos)


def procesar_evento_programado(event):
    """Genera un reporte por cada curso con asistencias en la fecha logica."""
    date = obtener_fecha_colombia(_timestamp_evento(event))
    cursos = _descubrir_cursos(date)
    generados = []
    for course_id in cursos:
        try:
            generar_y_guardar(course_id, date)
            generados.append(course_id)
        except ClientError as exc:
            print(
                f"ERROR de AWS generando reporte de {course_id} {date}: "
                f"{exc.response.get('Error', {}).get('Code')}"
            )
    print(f"Reportes generados para {date}: {len(generados)} curso(s)")
    return {"date": date, "cursos": generados, "total": len(generados)}


# ===========================================================================
# RETO EXTRA (Integrante A): alerta semanal de inasistencias por SNS
# ===========================================================================
def leer_matriculados(course_id):
    """Lee matriculados/<courseId>.json del bucket de matriculados.

    Formato esperado del objeto (JSON):
        {"courseId": "GC-101", "estudiantes": ["1000000001", "1000000002"]}
    Tambien se acepta una lista simple: ["1000000001", "1000000002"].

    Devuelve una lista de studentId (str) o None si no hay lista para el curso
    (sin lista no se puede calcular inasistencia: no se inventan estudiantes).
    """
    if not BUCKET_MATRICULADOS:
        return None
    clave = f"matriculados/{course_id}.json"
    try:
        obj = _get_s3().get_object(Bucket=BUCKET_MATRICULADOS, Key=clave)
        datos = json.loads(obj["Body"].read().decode("utf-8"))
    except ClientError as exc:
        codigo = exc.response.get("Error", {}).get("Code")
        if codigo in ("NoSuchKey", "404", "NotFound"):
            return None  # el curso no tiene lista cargada
        raise
    except (ValueError, KeyError):
        print(f"ERROR: matriculados de {course_id} con formato invalido")
        return None

    if isinstance(datos, dict):
        estudiantes = datos.get("estudiantes", [])
    elif isinstance(datos, list):
        estudiantes = datos
    else:
        return None
    # Solo studentId validos (numericos 6-12), sin duplicados.
    validos = {str(e).strip() for e in estudiantes if re.match(r"^[0-9]{6,12}$", str(e).strip())}
    return sorted(validos) if validos else None


def consultar_asistencias_curso(course_id):
    """Todas las asistencias del curso en el histórico (todas las fechas).

    Query al GSI solo por courseId (HASH); devuelve asistencias de todas las
    sesiones/fechas. Pagina completo. Base para contar clases dadas y faltas.
    """
    cliente = _get_dynamodb()
    items = []
    start_key = None
    while True:
        kwargs = {
            "TableName": TABLA_ASISTENCIAS,
            "IndexName": INDICE_CURSO_FECHA,
            "KeyConditionExpression": "courseId = :c",
            "ExpressionAttributeValues": {":c": {"S": course_id}},
        }
        if start_key:
            kwargs["ExclusiveStartKey"] = start_key
        respuesta = cliente.query(**kwargs)
        for item in respuesta.get("Items", []):
            items.append(_desempaquetar(item))
        start_key = respuesta.get("LastEvaluatedKey")
        if not start_key:
            break
    return items


def calcular_inasistencias(course_id, umbral):
    """Calcula los estudiantes de un curso con % de inasistencia >= umbral.

    Clases dadas = numero de sessionId distintos del curso en el histórico
    (una sesion deja rastro si al menos un estudiante escaneo). Faltas de un
    estudiante = clases_dadas - sesiones a las que asistio.

    Devuelve dict con: clases_dadas, umbral, y lista 'en_riesgo' de
    {studentId, asistio, falto, pct_inasistencia}. Si no hay matriculados o no
    hay clases dadas, devuelve None (no hay con que calcular).
    """
    matriculados = leer_matriculados(course_id)
    if not matriculados:
        return None

    registros = consultar_asistencias_curso(course_id)
    sesiones = {r.get("sessionId") for r in registros if r.get("sessionId")}
    clases_dadas = len(sesiones)
    if clases_dadas == 0:
        return None

    # Sesiones distintas a las que asistio cada estudiante.
    asistio_por_est = {}
    for r in registros:
        sid = r.get("studentId")
        ses = r.get("sessionId")
        if sid and ses:
            asistio_por_est.setdefault(sid, set()).add(ses)

    en_riesgo = []
    for est in matriculados:
        asistio = len(asistio_por_est.get(est, set()))
        falto = clases_dadas - asistio
        pct = (falto / clases_dadas) * 100
        if pct >= umbral:
            en_riesgo.append({
                "studentId": est,
                "asistio": asistio,
                "falto": falto,
                "pct_inasistencia": round(pct, 1),
            })
    en_riesgo.sort(key=lambda x: (-x["pct_inasistencia"], x["studentId"]))
    return {"clases_dadas": clases_dadas, "umbral": umbral, "en_riesgo": en_riesgo}


def _mensaje_alerta(resultados_por_curso):
    """Arma el texto del correo con los estudiantes en riesgo por curso."""
    lineas = [
        "Alerta de inasistencias — Sistema de asistencia con QR",
        "",
        f"Umbral: faltar a {UMBRAL_INASISTENCIA}% o mas de las clases ya dadas.",
        "",
    ]
    hubo_alguno = False
    for course_id in sorted(resultados_por_curso):
        datos = resultados_por_curso[course_id]
        en_riesgo = datos["en_riesgo"]
        if not en_riesgo:
            continue
        hubo_alguno = True
        lineas.append(f"Curso {course_id} ({datos['clases_dadas']} clases dadas):")
        for e in en_riesgo:
            lineas.append(
                f"  - Estudiante {e['studentId']}: falto a {e['falto']} de "
                f"{datos['clases_dadas']} ({e['pct_inasistencia']}% inasistencia)"
            )
        lineas.append("")
    if not hubo_alguno:
        return None  # nadie supera el umbral: no se envia correo
    lineas.append("Coordinacion: por favor contactar a los estudiantes listados.")
    return "\n".join(lineas)


def procesar_alerta_inasistencias(event):
    """Evalua inasistencias de todos los cursos con lista de matriculados y, si
    hay estudiantes en riesgo, publica un unico correo-resumen en SNS."""
    if not TOPIC_INASISTENCIAS_ARN:
        print("ERROR de configuracion: falta TOPIC_INASISTENCIAS_ARN")
        return {"alertados": 0, "error": "sin topic"}

    # Cursos a evaluar: los que tienen lista de matriculados cargada en S3.
    cursos = _listar_cursos_con_matriculados()
    resultados = {}
    for course_id in cursos:
        try:
            datos = calcular_inasistencias(course_id, UMBRAL_INASISTENCIA)
            if datos is not None:
                resultados[course_id] = datos
        except ClientError as exc:
            print(
                f"ERROR de AWS evaluando inasistencias de {course_id}: "
                f"{exc.response.get('Error', {}).get('Code')}"
            )

    mensaje = _mensaje_alerta(resultados)
    total_en_riesgo = sum(len(d["en_riesgo"]) for d in resultados.values())
    if mensaje is None:
        print("Alerta de inasistencias: nadie supera el umbral, no se envia correo")
        return {"cursos_evaluados": len(resultados), "alertados": 0}

    try:
        _get_sns().publish(
            TopicArn=TOPIC_INASISTENCIAS_ARN,
            Subject="Alerta de inasistencias (resumen semanal)",
            Message=mensaje,
        )
    except ClientError as exc:
        print(f"ERROR de AWS al publicar en SNS: {exc.response.get('Error', {}).get('Code')}")
        return {"cursos_evaluados": len(resultados), "alertados": total_en_riesgo, "error": "sns"}

    print(f"Alerta de inasistencias enviada: {total_en_riesgo} estudiante(s) en riesgo")
    return {"cursos_evaluados": len(resultados), "alertados": total_en_riesgo}


def _listar_cursos_con_matriculados():
    """Lista los courseId que tienen un objeto matriculados/<courseId>.json."""
    if not BUCKET_MATRICULADOS:
        return []
    cursos = []
    try:
        paginador = _get_s3().get_paginator("list_objects_v2")
        for pagina in paginador.paginate(Bucket=BUCKET_MATRICULADOS, Prefix="matriculados/"):
            for obj in pagina.get("Contents", []):
                clave = obj["Key"]
                if clave.endswith(".json"):
                    cursos.append(clave[len("matriculados/"):-len(".json")])
    except ClientError as exc:
        print(f"ERROR de AWS al listar matriculados: {exc.response.get('Error', {}).get('Code')}")
    return sorted(c for c in cursos if c)


# ---------------------------------------------------------------------------
# Dispatcher: distingue evento HTTP vs EventBridge
# ---------------------------------------------------------------------------
def _es_evento_http(event):
    """Un evento de API Gateway HTTP v2 trae requestContext.http o routeKey."""
    if "routeKey" in event or "rawPath" in event:
        return True
    rc = event.get("requestContext")
    return isinstance(rc, dict) and "http" in rc


def _es_evento_programado(event):
    """EventBridge scheduled: source=aws.events y detail-type='Scheduled Event'."""
    return (
        event.get("source") == "aws.events"
        or event.get("detail-type") == "Scheduled Event"
    )


def lambda_handler(event, context):
    event = event or {}
    # Regla semanal de inasistencias: EventBridge envia Input {"modo": ...}, que
    # reemplaza el evento completo. Se revisa antes que las demas ramas.
    if event.get("modo") == "alerta-inasistencias":
        return procesar_alerta_inasistencias(event)
    if _es_evento_http(event):
        return procesar_solicitud_api(event)
    if _es_evento_programado(event):
        return procesar_evento_programado(event)
    # Invocacion manual/desconocida: se trata como programada (comportamiento util
    # para pruebas de "aws lambda invoke" sin payload de API).
    return procesar_evento_programado(event)
