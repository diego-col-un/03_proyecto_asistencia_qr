# Pruebas — componente C

## Tipos de prueba (diferenciados)

| Tipo | Estado |
|---|---|
| Prueba unitaria ejecutada | ✅ 26/26 aprobadas |
| Validación local (cfn-lint, compilación Python) | ✅ ejecutada |
| Prueba de integración simulada | ✅ documentada (flujo abajo) |
| Prueba de integración real en AWS | ⏳ pendiente (requiere despliegue) |
| Mediciones de CloudWatch | ⏳ pendiente |

## Pruebas unitarias

Archivo: `tests/test_generar_reporte.py`. No requieren credenciales reales:
DynamoDB y S3 se simulan con `botocore.Stubber`; las credenciales de firma de la
URL prefirmada son ficticias (no tocan AWS).

Ejecutar:

```bash
py -m unittest tests.test_generar_reporte -v
```

Resultado real: **`Ran 26 tests ... OK`** (exit code 0).

Casos cubiertos (numeración del enunciado):

1. Consulta exitosa de asistencias — `test_consulta_exitosa`
2. Consulta paginada — `test_consulta_paginada`
3. Curso sin registros — `test_curso_sin_registros`, `test_sin_registros_mensaje`
4. Generación correcta del HTML — `test_html_basico`
5. Escape de contenido malicioso — `test_escape_html_malicioso`, `test_escape_course_id`
6. Datos incompletos — `test_datos_incompletos_no_rompen`
7. Varias sesiones del mismo curso — `test_varias_sesiones_y_estudiantes_unicos`
8. Conteo correcto de estudiantes únicos — `test_varias_sesiones_y_estudiantes_unicos`
9. Ruta correcta del objeto S3 — `test_clave_s3_correcta`
10. Content-Type correcto — `test_guardar_content_type`
11. Generación de URL prefirmada — `test_url_prefirmada_y_duracion`
12. Duración de la URL — `test_url_prefirmada_y_duracion`
13. Parámetros faltantes — `test_parametros_faltantes`
14. Fecha inválida — `test_fecha_invalida`
15. courseId inválido — `test_course_id_invalido`
16. Respuesta HTTP 200 — `test_http_200`, `test_http_genera_si_no_existe`
17. Respuesta HTTP 400 — `test_http_400`
18. Manejo controlado de errores AWS — `test_http_500_error_aws`
19. Procesamiento de eventos EventBridge — `test_evento_programado_varios_cursos`
20. Conversión UTC → America/Bogota — `test_conversion_utc_a_colombia`
21. Reportes para varios cursos — `test_evento_programado_varios_cursos`
22. Idempotencia de la clave S3 — `test_guardar_content_type` (misma clave)
23. Comportamiento sin lista de matriculados — `test_sin_lista_matriculados`
24. Sin información sensible en respuestas — `test_sin_url_en_respuesta_400`

Extra: `test_con_lista_matriculados_calcula_ausentes` (cálculo de ausentes y
porcentaje cuando sí hay lista oficial), `test_dispatcher_distingue_eventos`.

## Validaciones locales

- `cfn-lint iac/main.yaml` (con `.cfnlintrc`): **sin errores ni warnings**.
- `py -m py_compile app/generar_reporte/handler.py`: **compila**.
- `py docs/modelo_costos.py`: **ejecuta** y produce los 4 escenarios.

## Prueba de integración (simulada / guion para AWS real)

Pendiente de ejecutar en un stack desplegado. Pasos:

1. Crear una sesión: `POST /sesiones` con `{"courseId":"GC-101","durationSeconds":180}`.
2. Registrar estudiantes: `POST /asistencias` con `{"sessionId":"<id>","studentId":"1000000001"}`.
3. Consultar: `GET /reportes?courseId=GC-101&date=<hoy>`.
4. Abrir la `url` prefirmada → se descarga el HTML.
5. Verificar en el HTML: curso, fecha, presentes, tabla, hora en Colombia.
6. Comprobar que el bucket **no** es público:
   `aws s3api get-public-access-block --bucket <BucketReportesNombre>`
   (los cuatro flags deben ser `true`), y que un GET directo sin firma da 403.
7. Probar la regla: `aws lambda invoke --function-name <GenerarReporteNombre>
   --payload '{"source":"aws.events","time":"<ISO-UTC>"}' out.json`.
8. Revisar métricas en CloudWatch (Duration, Billed Duration, Max Memory Used).
9. Actualizar `docs/modelo_costos.py` con las mediciones reales y recalcular.

## Datos reales ya disponibles

Latencias de carga de B en `evidencias/concurrencia-*.md` (extremo a extremo, no
Billed Duration). Se usan en la discusión de rendimiento, no como duración
facturable de Lambda.
