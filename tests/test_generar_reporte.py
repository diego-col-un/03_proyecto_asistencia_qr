"""Pruebas unitarias de la Lambda generar-reporte (Integrante C, HU-03).

No requieren credenciales AWS ni generan costos: DynamoDB y S3 se simulan con
botocore.Stubber. Ejecutar con:  py -m unittest tests.test_generar_reporte -v
"""
import os
import sys
import unittest
from pathlib import Path

# Config por entorno ANTES de importar el handler (lee las variables al cargar).
os.environ.setdefault("TABLA_ASISTENCIAS", "tabla-asistencias-test")
os.environ.setdefault("INDICE_CURSO_FECHA", "curso-fecha-index")
os.environ.setdefault("BUCKET_REPORTES", "bucket-reportes-test")
os.environ.setdefault("PREFIJO_REPORTES", "reportes")
os.environ.setdefault("URL_EXPIRA_SEG", "300")
os.environ.setdefault("ZONA_HORARIA", "America/Bogota")

# Credenciales ficticias: boto3 FIRMA la URL prefirmada en local (no llama a
# AWS). Sin ellas, generate_presigned_url lanza NoCredentialsError. No se usan
# contra ningun servicio real.
os.environ.setdefault("AWS_ACCESS_KEY_ID", "testing")
os.environ.setdefault("AWS_SECRET_ACCESS_KEY", "testing")
os.environ.setdefault("AWS_SESSION_TOKEN", "testing")
os.environ.setdefault("AWS_DEFAULT_REGION", "us-east-1")

import boto3
from botocore.config import Config
from botocore.stub import Stubber

# Permite importar app/generar_reporte/handler.py
RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "app" / "generar_reporte"))
import handler  # noqa: E402


def _item(student_id, course_id="GC-101", date="2026-11-30", session_id="s1", registered_at="1764547200"):
    return {
        "sessionId": {"S": session_id},
        "studentId": {"S": student_id},
        "courseId": {"S": course_id},
        "date": {"S": date},
        "registeredAt": {"N": registered_at},
    }


class PruebaConsultaAsistencias(unittest.TestCase):
    def setUp(self):
        self.ddb = boto3.client("dynamodb", region_name="us-east-1")
        self.stub = Stubber(self.ddb)
        handler._dynamodb = self.ddb  # inyecta el cliente simulado

    def tearDown(self):
        handler._dynamodb = None

    def test_consulta_exitosa(self):
        """1. Consulta exitosa de asistencias (una sola pagina)."""
        self.stub.add_response(
            "query",
            {"Items": [_item("1000000001"), _item("1000000002")]},
            expected_params={
                "TableName": "tabla-asistencias-test",
                "IndexName": "curso-fecha-index",
                "KeyConditionExpression": "courseId = :c AND #d = :f",
                "ExpressionAttributeNames": {"#d": "date"},
                "ExpressionAttributeValues": {
                    ":c": {"S": "GC-101"},
                    ":f": {"S": "2026-11-30"},
                },
            },
        )
        with self.stub:
            regs = handler.consultar_asistencias("GC-101", "2026-11-30")
        self.assertEqual(len(regs), 2)
        self.assertEqual(regs[0]["studentId"], "1000000001")
        self.stub.assert_no_pending_responses()

    def test_consulta_paginada(self):
        """2. Consulta paginada: dos respuestas encadenadas con LastEvaluatedKey."""
        self.stub.add_response(
            "query",
            {
                "Items": [_item("1000000001")],
                "LastEvaluatedKey": {"courseId": {"S": "GC-101"}, "date": {"S": "2026-11-30"}, "sessionId": {"S": "s1"}, "studentId": {"S": "1000000001"}},
            },
        )
        self.stub.add_response("query", {"Items": [_item("1000000002")]})
        with self.stub:
            regs = handler.consultar_asistencias("GC-101", "2026-11-30")
        self.assertEqual(len(regs), 2)
        self.stub.assert_no_pending_responses()

    def test_curso_sin_registros(self):
        """3. Curso sin registros: Query devuelve lista vacia."""
        self.stub.add_response("query", {"Items": []})
        with self.stub:
            regs = handler.consultar_asistencias("GC-999", "2026-11-30")
        self.assertEqual(regs, [])

    def test_datos_incompletos_no_rompen(self):
        """6. Datos incompletos: un item sin registeredAt ni sessionId se tolera."""
        self.stub.add_response("query", {"Items": [{"studentId": {"S": "1000000003"}, "courseId": {"S": "GC-101"}, "date": {"S": "2026-11-30"}}]})
        with self.stub:
            regs = handler.consultar_asistencias("GC-101", "2026-11-30")
        self.assertEqual(regs[0]["studentId"], "1000000003")
        self.assertNotIn("registeredAt", regs[0])


class PruebaGenerarHtml(unittest.TestCase):
    def test_html_basico(self):
        """4. Generacion correcta del HTML con sus secciones clave."""
        regs = [dict(studentId="1000000001", sessionId="s1", registeredAt="1764547200")]
        html = handler.generar_html("GC-101", "2026-11-30", regs)
        self.assertIn("<!doctype html>", html)
        self.assertIn("charset=\"utf-8\"", html)
        self.assertIn(handler.NOMBRE_SISTEMA, html)
        self.assertIn("GC-101", html)
        self.assertIn("2026-11-30", html)
        self.assertIn("1000000001", html)
        self.assertIn("Generado el", html)

    def test_escape_html_malicioso(self):
        """5. Escape de contenido malicioso: un studentId con <script> no se ejecuta."""
        maligno = '<script>alert(1)</script>'
        regs = [dict(studentId=maligno, sessionId="s1", registeredAt="1764547200")]
        html = handler.generar_html("GC-101", "2026-11-30", regs)
        self.assertNotIn("<script>alert(1)</script>", html)
        self.assertIn("&lt;script&gt;", html)

    def test_escape_course_id(self):
        """5b. Tambien se escapa courseId insertado en el HTML."""
        html = handler.generar_html('A"<b>', "2026-11-30", [])
        self.assertNotIn("<b>", html)
        self.assertIn("&lt;b&gt;", html)

    def test_sin_registros_mensaje(self):
        """3b. Reporte vacio valido con mensaje claro cuando no hay registros."""
        html = handler.generar_html("GC-101", "2026-11-30", [])
        self.assertIn("No hay registros de asistencia", html)

    def test_varias_sesiones_y_estudiantes_unicos(self):
        """7 y 8. Varias sesiones del mismo curso y conteo de estudiantes unicos.

        El estudiante 1000000001 asiste a dos sesiones: 3 registros pero 2
        personas unicas.
        """
        regs = [
            dict(studentId="1000000001", sessionId="s1", registeredAt="1764547200"),
            dict(studentId="1000000001", sessionId="s2", registeredAt="1764550800"),
            dict(studentId="1000000002", sessionId="s1", registeredAt="1764547260"),
        ]
        html = handler.generar_html("GC-101", "2026-11-30", regs)
        # 4 tarjetas: presentes=2 y registros=3 deben aparecer
        self.assertIn(">2<", html)  # presentes
        self.assertIn(">3<", html)  # registros
        self.assertIn("Sesiones del dia", html)
        # Columna Sesion aparece cuando hay mas de una sesion
        self.assertIn("<th>Sesion</th>", html)

    def test_sin_lista_matriculados(self):
        """23. Sin lista de matriculados: no se inventan ausentes y se avisa."""
        html = handler.generar_html("GC-101", "2026-11-30", [dict(studentId="1000000001")])
        self.assertIn("No se cargo una lista oficial de matriculados", html)
        self.assertNotIn("Ausentes", html)

    def test_con_lista_matriculados_calcula_ausentes(self):
        """Con lista de matriculados se calculan presentes, ausentes y porcentaje."""
        regs = [dict(studentId="1000000001"), dict(studentId="1000000002")]
        matriculados = ["1000000001", "1000000002", "1000000003", "1000000004"]
        html = handler.generar_html("GC-101", "2026-11-30", regs, lista_matriculados=matriculados)
        self.assertIn("Matriculados", html)
        self.assertIn("Ausentes", html)
        self.assertIn("50.0%", html)  # 2 de 4
        self.assertIn("1000000003", html)  # ausente listado


class PruebaS3(unittest.TestCase):
    def setUp(self):
        self.s3 = boto3.client("s3", region_name="us-east-1", config=Config(signature_version="s3v4"))
        self.stub = Stubber(self.s3)
        handler._s3 = self.s3

    def tearDown(self):
        handler._s3 = None

    def test_clave_s3_correcta(self):
        """9. Ruta correcta del objeto S3: reportes/{courseId}/{date}.html."""
        self.assertEqual(handler.clave_s3("GC-101", "2026-11-30"), "reportes/GC-101/2026-11-30.html")

    def test_guardar_content_type(self):
        """10. Content-Type correcto y clave idempotente (22)."""
        self.stub.add_response(
            "put_object",
            {},
            expected_params={
                "Bucket": "bucket-reportes-test",
                "Key": "reportes/GC-101/2026-11-30.html",
                "Body": b"<html>x</html>",
                "ContentType": "text/html; charset=utf-8",
            },
        )
        with self.stub:
            clave = handler.guardar_reporte_s3("GC-101", "2026-11-30", "<html>x</html>")
        self.assertEqual(clave, "reportes/GC-101/2026-11-30.html")
        self.stub.assert_no_pending_responses()

    def test_url_prefirmada_y_duracion(self):
        """11 y 12. Genera URL prefirmada GET con la duracion configurada."""
        url = handler.generar_url_prefirmada("reportes/GC-101/2026-11-30.html")
        self.assertIn("bucket-reportes-test", url)
        self.assertIn("X-Amz-Expires=300", url)  # URL_EXPIRA_SEG=300
        self.assertIn("X-Amz-Signature", url)


class PruebaValidacion(unittest.TestCase):
    def test_parametros_faltantes(self):
        """13. courseId o date ausentes lanzan ParametroInvalido."""
        with self.assertRaises(handler.ParametroInvalido):
            handler.validar_parametros(None, "2026-11-30")
        with self.assertRaises(handler.ParametroInvalido):
            handler.validar_parametros("GC-101", None)

    def test_fecha_invalida(self):
        """14. Fecha con formato correcto pero inexistente se rechaza."""
        with self.assertRaises(handler.ParametroInvalido):
            handler.validar_parametros("GC-101", "2026-13-40")
        with self.assertRaises(handler.ParametroInvalido):
            handler.validar_parametros("GC-101", "30-11-2026")

    def test_course_id_invalido(self):
        """15. courseId con caracteres de ruta o fuera de formato se rechaza."""
        for malo in ["../etc", "GC/101", "x", "A" * 21, "GC 101"]:
            with self.assertRaises(handler.ParametroInvalido):
                handler.validar_parametros(malo, "2026-11-30")

    def test_parametros_validos(self):
        c, d = handler.validar_parametros("GC-101", "2026-11-30")
        self.assertEqual((c, d), ("GC-101", "2026-11-30"))


class PruebaHttp(unittest.TestCase):
    def setUp(self):
        self.ddb = boto3.client("dynamodb", region_name="us-east-1")
        self.s3 = boto3.client("s3", region_name="us-east-1", config=Config(signature_version="s3v4"))
        self.stub_ddb = Stubber(self.ddb)
        self.stub_s3 = Stubber(self.s3)
        handler._dynamodb = self.ddb
        handler._s3 = self.s3

    def tearDown(self):
        handler._dynamodb = None
        handler._s3 = None

    def _evento_http(self, course_id="GC-101", date="2026-11-30"):
        params = {}
        if course_id is not None:
            params["courseId"] = course_id
        if date is not None:
            params["date"] = date
        return {
            "routeKey": "GET /reportes",
            "rawPath": "/reportes",
            "requestContext": {"http": {"method": "GET"}},
            "queryStringParameters": params,
        }

    def test_http_200(self):
        """16. Respuesta HTTP 200 con URL para una fecha pasada ya existente."""
        # Fecha pasada y el reporte ya existe => no se regenera, solo se firma.
        self.stub_s3.add_response("head_object", {}, expected_params={"Bucket": "bucket-reportes-test", "Key": "reportes/GC-101/2000-01-01.html"})
        with self.stub_s3:
            resp = handler.procesar_solicitud_api(self._evento_http(date="2000-01-01"))
        self.assertEqual(resp["statusCode"], 200)
        import json
        cuerpo = json.loads(resp["body"])
        self.assertIn("url", cuerpo)

    def test_http_genera_si_no_existe(self):
        """HTTP 200 generando el reporte cuando no existe (fecha pasada)."""
        self.stub_s3.add_client_error("head_object", service_error_code="404")
        self.stub_ddb.add_response("query", {"Items": [_item("1000000001", date="2000-01-01")]})
        self.stub_s3.add_response("put_object", {})
        with self.stub_s3, self.stub_ddb:
            resp = handler.procesar_solicitud_api(self._evento_http(date="2000-01-01"))
        self.assertEqual(resp["statusCode"], 200)

    def test_http_400(self):
        """17. Respuesta HTTP 400 ante parametros invalidos."""
        resp = handler.procesar_solicitud_api(self._evento_http(course_id="../x"))
        self.assertEqual(resp["statusCode"], 400)

    def test_http_500_error_aws(self):
        """18. Manejo controlado de error de AWS (ClientError) => HTTP 500."""
        self.stub_s3.add_client_error("head_object", service_error_code="InternalError", http_status_code=500)
        with self.stub_s3:
            resp = handler.procesar_solicitud_api(self._evento_http(date="2000-01-01"))
        self.assertEqual(resp["statusCode"], 500)

    def test_sin_url_en_respuesta_400(self):
        """24. La respuesta 400 no filtra URLs ni datos sensibles."""
        resp = handler.procesar_solicitud_api(self._evento_http(course_id="x"))
        self.assertNotIn("http", resp["body"].lower().replace("error", ""))


class PruebaEventBridge(unittest.TestCase):
    def setUp(self):
        self.ddb = boto3.client("dynamodb", region_name="us-east-1")
        self.s3 = boto3.client("s3", region_name="us-east-1", config=Config(signature_version="s3v4"))
        self.stub_ddb = Stubber(self.ddb)
        self.stub_s3 = Stubber(self.s3)
        handler._dynamodb = self.ddb
        handler._s3 = self.s3

    def tearDown(self):
        handler._dynamodb = None
        handler._s3 = None

    def test_evento_programado_varios_cursos(self):
        """19 y 21. EventBridge: descubre cursos (Scan) y genera un reporte por cada uno."""
        # Scan de descubrimiento devuelve dos cursos
        self.stub_ddb.add_response("scan", {"Items": [{"courseId": {"S": "GC-101"}}, {"courseId": {"S": "GC-202"}}, {"courseId": {"S": "GC-101"}}]})
        # Un query + put por curso (orden alfabetico: GC-101, GC-202)
        self.stub_ddb.add_response("query", {"Items": [_item("1000000001")]})
        self.stub_s3.add_response("put_object", {})
        self.stub_ddb.add_response("query", {"Items": [_item("1000000005", course_id="GC-202")]})
        self.stub_s3.add_response("put_object", {})
        evento = {"source": "aws.events", "detail-type": "Scheduled Event", "time": "2026-11-30T04:00:00Z"}
        with self.stub_ddb, self.stub_s3:
            res = handler.procesar_evento_programado(evento)
        self.assertEqual(res["total"], 2)
        self.assertEqual(res["cursos"], ["GC-101", "GC-202"])

    def test_conversion_utc_a_colombia(self):
        """20. 04:00 UTC equivale a las 23:00 del dia anterior en Colombia."""
        # 2026-12-01T04:00:00Z -> 2026-11-30 en America/Bogota (UTC-5)
        epoch = handler._timestamp_evento({"time": "2026-12-01T04:00:00Z"})
        fecha = handler.obtener_fecha_colombia(epoch)
        self.assertEqual(fecha, "2026-11-30")

    def test_dispatcher_distingue_eventos(self):
        """El handler principal enruta correctamente HTTP vs programado."""
        self.assertTrue(handler._es_evento_http({"routeKey": "GET /reportes"}))
        self.assertTrue(handler._es_evento_programado({"source": "aws.events"}))
        self.assertFalse(handler._es_evento_http({"source": "aws.events"}))


if __name__ == "__main__":
    unittest.main(verbosity=2)
