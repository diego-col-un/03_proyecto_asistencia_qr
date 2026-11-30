#!/usr/bin/env python3
"""Modelo de costos ajustable del Sistema de asistencia con QR (HU-04).

Calcula el costo mensual del sistema completo (partes A, B y C) a partir de
supuestos de uso y precios unitarios editables. Permite recalcular escenarios
sin reescribir formulas.

Uso:
    py docs/modelo_costos.py            # imprime tabla y escenarios
    py docs/modelo_costos.py --csv      # regenera docs/modelo-costos.csv

IMPORTANTE sobre precios: los valores de PRECIOS son los publicos de AWS en
us-east-1. Las tablas de precios de aws.amazon.com se cargan por JavaScript y
no pudieron extraerse automaticamente, asi que DEBEN re-verificarse en la
consola/calculadora antes de presentar cifras como definitivas (ver fuentes y
fecha en docs/estimacion-costos.md).
"""
from __future__ import annotations

import sys
from dataclasses import dataclass, field

# ===========================================================================
# PRECIOS UNITARIOS (us-east-1). Verificar en las fuentes oficiales.
# Fecha de referencia de la ultima revision manual: ver estimacion-costos.md.
# ===========================================================================
PRECIOS = {
    # Lambda (arm64), precio on-demand primer tramo
    "lambda_req_por_millon": 0.20,        # USD por 1,000,000 solicitudes
    "lambda_gb_segundo": 0.0000133334,    # USD por GB-segundo (arm64)
    # API Gateway HTTP API (no REST)
    "apigw_http_por_millon": 1.00,        # USD por 1,000,000 solicitudes (primeras 300M)
    # DynamoDB on-demand (PAY_PER_REQUEST)
    "ddb_wru_por_millon": 1.25,           # USD por 1,000,000 Write Request Units
    "ddb_rru_por_millon": 0.25,           # USD por 1,000,000 Read Request Units
    "ddb_almacenamiento_gb_mes": 0.25,    # USD por GB-mes
    # S3 Standard
    "s3_almacenamiento_gb_mes": 0.023,    # USD por GB-mes
    "s3_put_por_mil": 0.005,              # USD por 1,000 PUT/COPY/POST/LIST
    "s3_get_por_mil": 0.0004,             # USD por 1,000 GET
    # EventBridge: las reglas programadas (scheduled) NO se facturan.
    "eventbridge_regla_programada": 0.00,
    # CloudWatch Logs
    "cwlogs_ingesta_gb": 0.50,            # USD por GB ingerido
    "cwlogs_almacenamiento_gb_mes": 0.03, # USD por GB-mes archivado
    # AWS Budgets: los primeros 2 budgets de costo son gratis.
    "budget_mensual": 0.00,
}

# Capa gratuita mensual relevante (siempre-gratis o 12 meses). Conservador:
# se aplica solo lo "siempre gratis" para no sobreestimar el ahorro.
FREE_TIER = {
    "lambda_requests": 1_000_000,       # siempre gratis
    "lambda_gb_segundos": 400_000,      # siempre gratis
    "apigw_http_requests": 0,           # el free tier de API GW es solo 12 meses: no se asume
    "ddb_almacenamiento_gb": 25,        # siempre gratis (25 GB)
    "s3_almacenamiento_gb": 0,          # free tier S3 es solo 12 meses: no se asume
    "cwlogs_ingesta_gb": 5,             # 5 GB de ingesta siempre gratis
}


@dataclass
class Escenario:
    nombre: str
    cursos: int = 10
    estudiantes_por_curso: int = 30
    sesiones_semana_por_curso: int = 2
    semanas_mes: int = 4
    asistencia_media: float = 0.85          # fraccion de estudiantes que escanean
    consultas_reporte_manual_mes: int = 60  # coordinacion abre reportes
    # Tamanos y rendimiento (supuestos; actualizar con mediciones reales)
    tam_item_asistencia_kb: float = 0.3
    tam_item_sesion_kb: float = 0.3
    tam_reporte_html_kb: float = 20.0
    dur_crear_sesion_ms: int = 350
    dur_registrar_asistencia_ms: int = 250
    dur_generar_reporte_ms: int = 800
    mem_mb: int = 128                        # A y B usan 128; C usa 256 (abajo)
    mem_reporte_mb: int = 256
    log_kb_por_invocacion: float = 2.0

    # --- Derivados ---
    @property
    def sesiones_mes(self) -> int:
        return self.cursos * self.sesiones_semana_por_curso * self.semanas_mes

    @property
    def asistencias_mes(self) -> int:
        return int(self.sesiones_mes * self.estudiantes_por_curso * self.asistencia_media)

    @property
    def reportes_automaticos_mes(self) -> int:
        # Un reporte por curso por dia con sesiones. Dias con sesiones al mes:
        dias_con_sesiones = self.sesiones_semana_por_curso * self.semanas_mes
        return self.cursos * dias_con_sesiones

    @property
    def consultas_reporte_mes(self) -> int:
        return self.consultas_reporte_manual_mes


def _lambda_costo(invocaciones: int, dur_ms: int, mem_mb: int) -> float:
    gb_seg = invocaciones * (dur_ms / 1000.0) * (mem_mb / 1024.0)
    req = invocaciones * PRECIOS["lambda_req_por_millon"] / 1_000_000
    dur = gb_seg * PRECIOS["lambda_gb_segundo"]
    return req + dur


def desglose(e: Escenario) -> list[dict]:
    """Devuelve filas de costo bruto por servicio/operacion (sin free tier)."""
    filas = []

    # --- Invocaciones Lambda ---
    inv_crear = e.sesiones_mes
    inv_registrar = e.asistencias_mes
    inv_reporte = e.reportes_automaticos_mes + e.consultas_reporte_mes

    filas.append(dict(servicio="Lambda", op="crear-sesion (A)", cant=inv_crear, unidad="invocaciones",
                      bruto=_lambda_costo(inv_crear, e.dur_crear_sesion_ms, e.mem_mb)))
    filas.append(dict(servicio="Lambda", op="registrar-asistencia (B)", cant=inv_registrar, unidad="invocaciones",
                      bruto=_lambda_costo(inv_registrar, e.dur_registrar_asistencia_ms, e.mem_mb)))
    filas.append(dict(servicio="Lambda", op="generar-reporte (C)", cant=inv_reporte, unidad="invocaciones",
                      bruto=_lambda_costo(inv_reporte, e.dur_generar_reporte_ms, e.mem_reporte_mb)))

    # --- API Gateway (solo las peticiones HTTP: crear, registrar, consultar) ---
    apigw_req = e.sesiones_mes + e.asistencias_mes + e.consultas_reporte_mes
    filas.append(dict(servicio="API Gateway", op="peticiones HTTP", cant=apigw_req, unidad="solicitudes",
                      bruto=apigw_req * PRECIOS["apigw_http_por_millon"] / 1_000_000))

    # --- DynamoDB ---
    # Escrituras: 1 WRU por sesion (put) + 1 por asistencia (put). El GSI de
    # Asistencias duplica la escritura (1 WRU extra por asistencia).
    wru = e.sesiones_mes + e.asistencias_mes * 2
    # Lecturas: B valida la sesion (1 get_item consistente = 1 RRU por asistencia).
    # C consulta por GSI (eventual = 0.5 RRU por item leido) en reportes auto + manuales.
    items_leidos_reporte = e.asistencias_mes  # aprox: cada reporte lee sus asistencias
    rru = e.asistencias_mes * 1.0 + items_leidos_reporte * 0.5 * (1 + e.consultas_reporte_mes / max(e.reportes_automaticos_mes, 1))
    # Scan nocturno de descubrimiento (C): 0.5 RRU por 4KB; items pequenos.
    rru += (e.asistencias_mes * e.tam_item_asistencia_kb / 4.0) * 0.5 * (e.semanas_mes * e.sesiones_semana_por_curso)
    filas.append(dict(servicio="DynamoDB", op="escrituras (WRU, incl. GSI)", cant=int(wru), unidad="WRU",
                      bruto=wru * PRECIOS["ddb_wru_por_millon"] / 1_000_000))
    filas.append(dict(servicio="DynamoDB", op="lecturas (RRU, get+query+scan)", cant=int(rru), unidad="RRU",
                      bruto=rru * PRECIOS["ddb_rru_por_millon"] / 1_000_000))
    ddb_gb = (e.asistencias_mes * e.tam_item_asistencia_kb + e.sesiones_mes * e.tam_item_sesion_kb) / (1024 * 1024)
    filas.append(dict(servicio="DynamoDB", op="almacenamiento", cant=round(ddb_gb, 4), unidad="GB-mes",
                      bruto=ddb_gb * PRECIOS["ddb_almacenamiento_gb_mes"]))

    # --- S3 ---
    # PUT: un put por reporte generado (automatico + manual que regenere).
    s3_put = e.reportes_automaticos_mes + e.consultas_reporte_mes
    # GET: la descarga efectiva via URL prefirmada (una por consulta manual).
    # Firmar la URL NO es un GET facturable; solo abrir el enlace lo es.
    s3_get = e.consultas_reporte_mes
    filas.append(dict(servicio="S3", op="PUT reportes", cant=s3_put, unidad="PUT",
                      bruto=s3_put * PRECIOS["s3_put_por_mil"] / 1000))
    filas.append(dict(servicio="S3", op="GET (descarga de reportes)", cant=s3_get, unidad="GET",
                      bruto=s3_get * PRECIOS["s3_get_por_mil"] / 1000))
    # Almacenamiento: reportes vivos segun retencion (30 dias ~ 1 mes de acumulado).
    s3_gb = e.reportes_automaticos_mes * e.tam_reporte_html_kb / (1024 * 1024)
    filas.append(dict(servicio="S3", op="almacenamiento reportes", cant=round(s3_gb, 5), unidad="GB-mes",
                      bruto=s3_gb * PRECIOS["s3_almacenamiento_gb_mes"]))

    # --- EventBridge (regla programada: sin costo) ---
    filas.append(dict(servicio="EventBridge", op="regla diaria programada", cant=30, unidad="invocaciones",
                      bruto=PRECIOS["eventbridge_regla_programada"]))

    # --- CloudWatch Logs ---
    total_inv = inv_crear + inv_registrar + inv_reporte
    logs_gb = total_inv * e.log_kb_por_invocacion / (1024 * 1024)
    filas.append(dict(servicio="CloudWatch Logs", op="ingesta de logs", cant=round(logs_gb, 5), unidad="GB",
                      bruto=logs_gb * PRECIOS["cwlogs_ingesta_gb"]))

    # --- Budgets ---
    filas.append(dict(servicio="AWS Budgets", op="presupuesto mensual", cant=1, unidad="budget",
                      bruto=PRECIOS["budget_mensual"]))
    return filas


def aplicar_free_tier(filas: list[dict], e: Escenario) -> list[dict]:
    """Resta la capa gratuita 'siempre gratis' (conservadora) a cada fila."""
    # Lambda requests
    inv_total = sum(f["cant"] for f in filas if f["servicio"] == "Lambda")
    gb_seg_total = (
        e.sesiones_mes * (e.dur_crear_sesion_ms / 1000) * (e.mem_mb / 1024)
        + e.asistencias_mes * (e.dur_registrar_asistencia_ms / 1000) * (e.mem_mb / 1024)
        + (e.reportes_automaticos_mes + e.consultas_reporte_mes)
        * (e.dur_generar_reporte_ms / 1000) * (e.mem_reporte_mb / 1024)
    )
    for f in filas:
        f["final"] = f["bruto"]
        if f["servicio"] == "Lambda":
            # Se distribuye proporcionalmente el descuento de requests/GB-s.
            pass
    # Descuento global de Lambda (requests + GB-s gratis)
    req_grat = min(inv_total, FREE_TIER["lambda_requests"])
    gbs_grat = min(gb_seg_total, FREE_TIER["lambda_gb_segundos"])
    desc_lambda = (req_grat * PRECIOS["lambda_req_por_millon"] / 1_000_000
                   + gbs_grat * PRECIOS["lambda_gb_segundo"])
    # DynamoDB almacenamiento gratis (25 GB)
    for f in filas:
        if f["servicio"] == "DynamoDB" and "almacenamiento" in f["op"]:
            f["final"] = max(0.0, f["bruto"] - min(f["cant"], FREE_TIER["ddb_almacenamiento_gb"]) * PRECIOS["ddb_almacenamiento_gb_mes"])
        if f["servicio"] == "CloudWatch Logs":
            gb = f["cant"]
            gratis = min(gb, FREE_TIER["cwlogs_ingesta_gb"])
            f["final"] = max(0.0, (gb - gratis) * PRECIOS["cwlogs_ingesta_gb"])
    # Aplica el descuento Lambda a la suma de filas Lambda (reparto simple).
    lambda_bruto = sum(f["bruto"] for f in filas if f["servicio"] == "Lambda")
    for f in filas:
        if f["servicio"] == "Lambda":
            proporcion = (f["bruto"] / lambda_bruto) if lambda_bruto else 0
            f["final"] = max(0.0, f["bruto"] - desc_lambda * proporcion)
    return filas


def totales(filas: list[dict]) -> tuple[float, float]:
    return sum(f["bruto"] for f in filas), sum(f.get("final", f["bruto"]) for f in filas)


def costo_por_solicitud(e: Escenario) -> dict:
    """Costo incremental (bruto, sin free tier) de cada tipo de operacion."""
    # Crear sesion: 1 API req + 1 Lambda + 1 WRU
    crear = (
        PRECIOS["apigw_http_por_millon"] / 1_000_000
        + _lambda_costo(1, e.dur_crear_sesion_ms, e.mem_mb)
        + 1 * PRECIOS["ddb_wru_por_millon"] / 1_000_000
    )
    # Registrar asistencia: 1 API + 1 Lambda + 1 RRU (get sesion) + 2 WRU (put + GSI)
    registrar = (
        PRECIOS["apigw_http_por_millon"] / 1_000_000
        + _lambda_costo(1, e.dur_registrar_asistencia_ms, e.mem_mb)
        + 1 * PRECIOS["ddb_rru_por_millon"] / 1_000_000
        + 2 * PRECIOS["ddb_wru_por_millon"] / 1_000_000
    )
    # Reporte automatico: 1 Lambda + query (0.5 RRU/item, n items) + 1 PUT S3
    n = max(1, e.estudiantes_por_curso)
    reporte_auto = (
        _lambda_costo(1, e.dur_generar_reporte_ms, e.mem_reporte_mb)
        + n * 0.5 * PRECIOS["ddb_rru_por_millon"] / 1_000_000
        + 1 * PRECIOS["s3_put_por_mil"] / 1000
    )
    # Reporte bajo demanda (hoy): igual que auto + 1 API req (no incluye el GET del usuario)
    reporte_demanda = reporte_auto + PRECIOS["apigw_http_por_millon"] / 1_000_000
    # Consultar reporte existente (fecha pasada): API + Lambda + head_object + firma (sin GET)
    consultar = (
        PRECIOS["apigw_http_por_millon"] / 1_000_000
        + _lambda_costo(1, 120, e.mem_reporte_mb)  # solo head + firma, muy corto
        + 1 * PRECIOS["s3_get_por_mil"] / 1000      # head_object se tarifa como GET
    )
    return {
        "crear_sesion": crear,
        "registrar_asistencia": registrar,
        "reporte_automatico": reporte_auto,
        "reporte_bajo_demanda": reporte_demanda,
        "consultar_reporte_existente": consultar,
    }


ESCENARIOS = [
    Escenario("Sin actividad", cursos=0, consultas_reporte_manual_mes=0, asistencia_media=0),
    Escenario("Uso academico esperado"),  # valores por defecto (10x30x2x4)
    Escenario("Doble volumen", cursos=20, consultas_reporte_manual_mes=120),
    Escenario("Diez veces", cursos=100, consultas_reporte_manual_mes=600),
]


def imprimir(e: Escenario):
    filas = aplicar_free_tier(desglose(e), e)
    bruto, final = totales(filas)
    print(f"\n=== Escenario: {e.nombre} ===")
    print(f"Cursos={e.cursos}  sesiones/mes={e.sesiones_mes}  asistencias/mes={e.asistencias_mes}  "
          f"reportes auto/mes={e.reportes_automaticos_mes}")
    print(f"{'Servicio':<16}{'Operacion':<34}{'Cantidad':>12}  {'Bruto USD':>11}  {'Final USD':>11}")
    for f in filas:
        print(f"{f['servicio']:<16}{f['op']:<34}{str(f['cant']):>12}  {f['bruto']:>11.6f}  {f.get('final', f['bruto']):>11.6f}")
    print(f"{'TOTAL':<62}  {bruto:>11.6f}  {final:>11.6f}")


def exportar_csv(ruta: str):
    import csv
    with open(ruta, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["escenario", "servicio", "operacion", "cantidad_mensual", "unidad",
                    "precio_unitario_fuente", "costo_bruto_usd", "beneficio_gratuito_usd", "costo_final_usd"])
        for e in ESCENARIOS:
            filas = aplicar_free_tier(desglose(e), e)
            for f in filas:
                beneficio = f["bruto"] - f.get("final", f["bruto"])
                w.writerow([e.nombre, f["servicio"], f["op"], f["cant"], f["unidad"],
                            "ver estimacion-costos.md", f"{f['bruto']:.6f}", f"{beneficio:.6f}",
                            f"{f.get('final', f['bruto']):.6f}"])


if __name__ == "__main__":
    if "--csv" in sys.argv:
        import os
        ruta = os.path.join(os.path.dirname(__file__), "modelo-costos.csv")
        exportar_csv(ruta)
        print(f"CSV escrito en {ruta}")
    else:
        for e in ESCENARIOS:
            imprimir(e)
        print("\n--- Costo por solicitud (bruto, sin free tier), escenario esperado ---")
        for k, v in costo_por_solicitud(Escenario("esperado")).items():
            print(f"{k:<30} {v:.8f} USD")
