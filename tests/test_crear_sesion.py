"""Pruebas unitarias de la Lambda crear-sesion (Integrante A, HU-01).

No requieren credenciales AWS ni generan costos: la tabla DynamoDB se reemplaza
por un doble de prueba inyectado en handler._table (el handler usa _get_table()
perezoso justo para esto). Ejecutar con:

    py -m unittest tests.test_crear_sesion -v
"""
import json
import os
import sys
import unittest
from pathlib import Path

# Config por entorno ANTES de importar el handler (lee las variables al cargar).
os.environ.setdefault("TABLE_NAME", "tabla-sesiones-test")
os.environ.setdefault("SCAN_BASE_URL", "https://ejemplo.test/estudiante/index.html")
os.environ.setdefault("API_SECRET", "")  # por defecto, endpoint abierto
os.environ.setdefault("DEFAULT_DURATION", "180")
os.environ.setdefault("MAX_DURATION", "900")
os.environ.setdefault("MIN_DURATION", "30")
os.environ.setdefault("TZ_OFFSET_HOURS", "-5")

# Se carga app/crear_sesion/handler.py con un nombre de modulo UNICO
# (crear_sesion_handler) en vez del generico "handler". Hay otro handler.py en
# app/generar_reporte/; importar ambos como "handler" los hace colisionar en
# sys.modules cuando las suites corren juntas (unittest discover). Con un nombre
# propio, esta suite funciona sola o junto a las demas.
import importlib.util

RAIZ = Path(__file__).resolve().parents[1]
_ruta = RAIZ / "app" / "crear_sesion" / "handler.py"
_spec = importlib.util.spec_from_file_location("crear_sesion_handler", _ruta)
handler = importlib.util.module_from_spec(_spec)
sys.modules["crear_sesion_handler"] = handler
_spec.loader.exec_module(handler)


class TablaFalsa:
    """Doble de prueba de un Table de DynamoDB: registra los put_item y puede
    simular un fallo condicional (duplicado) o un error generico."""

    def __init__(self, error=None):
        self.llamadas = []
        self.error = error

    def put_item(self, **kwargs):
        self.llamadas.append(kwargs)
        if self.error:
            raise self.error


def _evento(body, headers=None, base64=False):
    ev = {"body": body, "isBase64Encoded": base64}
    if headers is not None:
        ev["headers"] = headers
    return ev


def _cuerpo(resp):
    return json.loads(resp["body"])


class PruebaValidacionCurso(unittest.TestCase):
    def setUp(self):
        handler._table = TablaFalsa()
        handler.API_SECRET = ""

    def tearDown(self):
        handler._table = None

    def test_curso_valido_devuelve_200(self):
        """1. courseId válido -> 200 con los 4 campos esperados."""
        r = handler.lambda_handler(_evento(json.dumps({"courseId": "GC-101"})), None)
        self.assertEqual(r["statusCode"], 200)
        cuerpo = _cuerpo(r)
        self.assertEqual(set(cuerpo), {"sessionId", "expiresAt", "scanUrl", "qrSvg"})

    def test_curso_ausente_devuelve_400(self):
        """2. Sin courseId -> 400."""
        r = handler.lambda_handler(_evento(json.dumps({})), None)
        self.assertEqual(r["statusCode"], 400)

    def test_curso_con_caracteres_invalidos_400(self):
        """3. courseId con caracteres no permitidos -> 400."""
        r = handler.lambda_handler(_evento(json.dumps({"courseId": "GC 101!"})), None)
        self.assertEqual(r["statusCode"], 400)

    def test_curso_demasiado_largo_400(self):
        """4. courseId de más de 20 caracteres -> 400."""
        r = handler.lambda_handler(_evento(json.dumps({"courseId": "C" * 21})), None)
        self.assertEqual(r["statusCode"], 400)

    def test_curso_demasiado_corto_400(self):
        """5. courseId de 1 carácter -> 400."""
        r = handler.lambda_handler(_evento(json.dumps({"courseId": "C"})), None)
        self.assertEqual(r["statusCode"], 400)


class PruebaValidacionDuracion(unittest.TestCase):
    def setUp(self):
        handler._table = TablaFalsa()
        handler.API_SECRET = ""

    def tearDown(self):
        handler._table = None

    def test_duracion_por_defecto(self):
        """6. Sin durationSeconds -> usa el default (180) y responde 200."""
        r = handler.lambda_handler(_evento(json.dumps({"courseId": "GC-101"})), None)
        self.assertEqual(r["statusCode"], 200)

    def test_duracion_en_limite_inferior_ok(self):
        """7. duración = MIN (30) -> 200."""
        r = handler.lambda_handler(
            _evento(json.dumps({"courseId": "GC-101", "durationSeconds": 30})), None
        )
        self.assertEqual(r["statusCode"], 200)

    def test_duracion_en_limite_superior_ok(self):
        """8. duración = MAX (900) -> 200."""
        r = handler.lambda_handler(
            _evento(json.dumps({"courseId": "GC-101", "durationSeconds": 900})), None
        )
        self.assertEqual(r["statusCode"], 200)

    def test_duracion_bajo_minimo_400(self):
        """9. duración < MIN -> 400."""
        r = handler.lambda_handler(
            _evento(json.dumps({"courseId": "GC-101", "durationSeconds": 29})), None
        )
        self.assertEqual(r["statusCode"], 400)

    def test_duracion_sobre_maximo_400(self):
        """10. duración > MAX -> 400."""
        r = handler.lambda_handler(
            _evento(json.dumps({"courseId": "GC-101", "durationSeconds": 901})), None
        )
        self.assertEqual(r["statusCode"], 400)

    def test_duracion_no_entera_400(self):
        """11. duración como string -> 400."""
        r = handler.lambda_handler(
            _evento(json.dumps({"courseId": "GC-101", "durationSeconds": "180"})), None
        )
        self.assertEqual(r["statusCode"], 400)

    def test_duracion_booleana_400(self):
        """12. bool es subclase de int: debe rechazarse explícitamente -> 400."""
        r = handler.lambda_handler(
            _evento(json.dumps({"courseId": "GC-101", "durationSeconds": True})), None
        )
        self.assertEqual(r["statusCode"], 400)

    def test_expiracion_coherente_con_duracion(self):
        """13. expiresAt debe estar ~duración segundos en el futuro."""
        import time
        dur = 120
        antes = int(time.time())
        r = handler.lambda_handler(
            _evento(json.dumps({"courseId": "GC-101", "durationSeconds": dur})), None
        )
        cuerpo = _cuerpo(r)
        # Tolerancia de unos segundos por la ejecución.
        self.assertGreaterEqual(cuerpo["expiresAt"], antes + dur)
        self.assertLessEqual(cuerpo["expiresAt"], antes + dur + 5)


class PruebaTeacherId(unittest.TestCase):
    def setUp(self):
        handler._table = TablaFalsa()
        handler.API_SECRET = ""

    def tearDown(self):
        handler._table = None

    def test_teacher_id_valido_ok(self):
        """14. teacherId válido -> 200 y se guarda en el item."""
        r = handler.lambda_handler(
            _evento(json.dumps({"courseId": "GC-101", "teacherId": "doc.perez@u.edu"})),
            None,
        )
        self.assertEqual(r["statusCode"], 200)
        self.assertEqual(handler._table.llamadas[0]["Item"]["teacherId"], "doc.perez@u.edu")

    def test_teacher_id_invalido_400(self):
        """15. teacherId con caracteres no permitidos -> 400."""
        r = handler.lambda_handler(
            _evento(json.dumps({"courseId": "GC-101", "teacherId": "a b c"})), None
        )
        self.assertEqual(r["statusCode"], 400)


class PruebaSecreto(unittest.TestCase):
    def setUp(self):
        handler._table = TablaFalsa()

    def tearDown(self):
        handler._table = None
        handler.API_SECRET = ""

    def test_sin_secreto_configurado_permite(self):
        """16. API_SECRET vacío -> no se exige header -> 200."""
        handler.API_SECRET = ""
        r = handler.lambda_handler(_evento(json.dumps({"courseId": "GC-101"})), None)
        self.assertEqual(r["statusCode"], 200)

    def test_secreto_correcto_permite(self):
        """17. Header x-api-secret correcto -> 200."""
        handler.API_SECRET = "s3cr3to"
        r = handler.lambda_handler(
            _evento(json.dumps({"courseId": "GC-101"}), headers={"x-api-secret": "s3cr3to"}),
            None,
        )
        self.assertEqual(r["statusCode"], 200)

    def test_secreto_correcto_mayusculas_en_header(self):
        """18. El nombre del header no distingue mayúsculas -> 200."""
        handler.API_SECRET = "s3cr3to"
        r = handler.lambda_handler(
            _evento(json.dumps({"courseId": "GC-101"}), headers={"X-Api-Secret": "s3cr3to"}),
            None,
        )
        self.assertEqual(r["statusCode"], 200)

    def test_secreto_incorrecto_401(self):
        """19. Header presente pero valor incorrecto -> 401."""
        handler.API_SECRET = "s3cr3to"
        r = handler.lambda_handler(
            _evento(json.dumps({"courseId": "GC-101"}), headers={"x-api-secret": "malo"}),
            None,
        )
        self.assertEqual(r["statusCode"], 401)

    def test_secreto_ausente_401(self):
        """20. Secreto exigido pero sin header -> 401 (y no toca la tabla)."""
        handler.API_SECRET = "s3cr3to"
        r = handler.lambda_handler(_evento(json.dumps({"courseId": "GC-101"}), headers={}), None)
        self.assertEqual(r["statusCode"], 401)
        self.assertEqual(handler._table.llamadas, [])  # no se intentó guardar


class PruebaCuerpoYConfig(unittest.TestCase):
    def setUp(self):
        handler._table = TablaFalsa()
        handler.API_SECRET = ""

    def tearDown(self):
        handler._table = None
        handler.TABLE_NAME = "tabla-sesiones-test"
        handler.SCAN_BASE_URL = "https://ejemplo.test/estudiante/index.html"

    def test_json_malformado_400(self):
        """21. Body que no es JSON válido -> 400."""
        r = handler.lambda_handler(_evento("{no es json"), None)
        self.assertEqual(r["statusCode"], 400)

    def test_body_no_objeto_400(self):
        """22. Body que es un JSON pero no un objeto -> 400."""
        r = handler.lambda_handler(_evento(json.dumps([1, 2, 3])), None)
        self.assertEqual(r["statusCode"], 400)

    def test_body_vacio_400(self):
        """23. Body vacío equivale a {} -> falta courseId -> 400."""
        r = handler.lambda_handler(_evento(""), None)
        self.assertEqual(r["statusCode"], 400)

    def test_body_base64(self):
        """24. Body en base64 se decodifica correctamente -> 200."""
        import base64
        payload = base64.b64encode(json.dumps({"courseId": "GC-101"}).encode()).decode()
        r = handler.lambda_handler(_evento(payload, base64=True), None)
        self.assertEqual(r["statusCode"], 200)

    def test_sin_table_name_500(self):
        """25. Falta configuración (TABLE_NAME) -> 500."""
        handler.TABLE_NAME = ""
        r = handler.lambda_handler(_evento(json.dumps({"courseId": "GC-101"})), None)
        self.assertEqual(r["statusCode"], 500)


class PruebaEscrituraYSalida(unittest.TestCase):
    def setUp(self):
        handler._table = TablaFalsa()
        handler.API_SECRET = ""

    def tearDown(self):
        handler._table = None

    def test_escritura_condicional(self):
        """26. El put_item usa ConditionExpression attribute_not_exists(sessionId)."""
        handler.lambda_handler(_evento(json.dumps({"courseId": "GC-101"})), None)
        self.assertEqual(len(handler._table.llamadas), 1)
        self.assertIn("attribute_not_exists", handler._table.llamadas[0]["ConditionExpression"])

    def test_item_tiene_campos_requeridos(self):
        """27. El item guardado tiene las claves del contrato de Sesiones."""
        handler.lambda_handler(_evento(json.dumps({"courseId": "GC-101"})), None)
        item = handler._table.llamadas[0]["Item"]
        self.assertEqual(set(item) >= {"sessionId", "courseId", "date", "createdAt", "expiresAt"}, True)
        self.assertEqual(item["courseId"], "GC-101")

    def test_scan_url_incluye_session_id(self):
        """28. scanUrl = SCAN_BASE_URL con ?s=<sessionId>."""
        r = handler.lambda_handler(_evento(json.dumps({"courseId": "GC-101"})), None)
        cuerpo = _cuerpo(r)
        self.assertIn("?s=" + cuerpo["sessionId"], cuerpo["scanUrl"])

    def test_scan_url_usa_ampersand_si_ya_hay_query(self):
        """29. Si SCAN_BASE_URL ya tiene '?', el separador es '&'."""
        original = handler.SCAN_BASE_URL
        handler.SCAN_BASE_URL = "https://ejemplo.test/est?lang=es"
        try:
            r = handler.lambda_handler(_evento(json.dumps({"courseId": "GC-101"})), None)
            cuerpo = _cuerpo(r)
            self.assertIn("&s=" + cuerpo["sessionId"], cuerpo["scanUrl"])
        finally:
            handler.SCAN_BASE_URL = original

    def test_session_id_unico(self):
        """30. Dos llamadas generan sessionId distintos."""
        r1 = _cuerpo(handler.lambda_handler(_evento(json.dumps({"courseId": "GC-101"})), None))
        r2 = _cuerpo(handler.lambda_handler(_evento(json.dumps({"courseId": "GC-101"})), None))
        self.assertNotEqual(r1["sessionId"], r2["sessionId"])

    def test_qr_svg_es_svg(self):
        """31. qrSvg es un SVG (empieza con <svg)."""
        r = handler.lambda_handler(_evento(json.dumps({"courseId": "GC-101"})), None)
        self.assertTrue(_cuerpo(r)["qrSvg"].startswith("<svg"))

    def test_error_al_guardar_devuelve_500(self):
        """32. Si put_item lanza un error, el handler responde 500."""
        handler._table = TablaFalsa(error=RuntimeError("fallo DynamoDB"))
        r = handler.lambda_handler(_evento(json.dumps({"courseId": "GC-101"})), None)
        self.assertEqual(r["statusCode"], 500)


if __name__ == "__main__":
    unittest.main(verbosity=2)
