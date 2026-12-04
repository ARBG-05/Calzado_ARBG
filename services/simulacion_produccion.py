"""
Módulo de Simulación Estocástica de Producción (100% SQL — BD Normalizada calzado_arbg).

Responde a la pregunta operativa:
    "Si un cliente pide X pares, ¿para cuándo estarían listos (días y fechas)?"

Lee automáticamente la cola activa en lotes_produccion y el ritmo diario histórico desde
produccion_diaria en PostgreSQL.
"""

from __future__ import annotations

import datetime
import math
import random
import statistics
import uuid
from dataclasses import asdict, dataclass
from enum import Enum
from typing import Any

from sqlalchemy import text
from services import produccion_service

ETAPAS_FABRICA: list[dict[str, Any]] = [
    {"clave": "CORTE", "label": "Corte", "core": False},
    {"clave": "PRELIMINARES", "label": "Preliminares", "core": False},
    {"clave": "BORDADO", "label": "Bordado", "core": False},
    {"clave": "PESPUNTE", "label": "Pespunte", "core": True},
    {"clave": "JARETA", "label": "Jareta", "core": True},
    {"clave": "MONTADO", "label": "Montado", "core": True},
    {"clave": "PREACABADO", "label": "Preacabado", "core": False},
    {"clave": "ADORNO", "label": "Adorno (Salida)", "core": True},
]

CAPACIDAD_RESPALDO_DIARIA = 135.0
CV_RESPALDO = 0.22


class PrioridadPedido(str, Enum):
    NORMAL = "normal"
    ALTA = "alta"
    URGENTE = "urgente"


@dataclass
class EtapaEstado:
    nombre: str
    etiqueta: str
    lotes: int
    pares: int
    capacidad_diaria: float
    desviacion_diaria: float
    cv: float
    dias_cola_estimados: float
    es_cuello_botella: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class EstadoPlantaSnapshot:
    fecha_consulta: str
    anio_referencia: int
    cola_por_etapa: list[EtapaEstado]
    pares_en_planta: int
    lotes_en_planta: int
    pares_en_pedido: int
    lotes_en_pedido: int
    pares_cola_total: int
    capacidad_base_diaria: float
    cv_capacidad: float
    cuello_botella_carga: str
    cuello_botella_ritmo: str
    dias_transito_base: float

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["cola_por_etapa"] = [e.to_dict() for e in self.cola_por_etapa]
        return data


@dataclass
class ParametrosSimulacion:
    cantidad_pares: int = 500
    prioridad: str = PrioridadPedido.NORMAL.value
    capacidad_diaria_base: float = 0.0
    cola_actual_pares: int = -1
    incluir_pedidos_pendientes: bool = True
    dias_laborales_semana: int = 5
    iteraciones: int = 2000
    semilla: int | None = 42
    fecha_inicio: str | None = None
    prob_incidencia_diaria: float = 0.12
    cv_eficiencia: float = 0.22
    dias_preparacion_min: float = 1.0
    dias_preparacion_moda: float = 2.0
    dias_preparacion_max: float = 4.0
    dias_transito_min: float = 5.0
    dias_transito_max: float = 8.0
    etiqueta_cliente: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ResultadoEscenario:
    clave: str
    nombre: str
    descripcion: str
    prioridad_aplicada: str
    capacidad_media_diaria: float
    cola_efectiva_media: float
    prob_incidencia_aplicada: float
    min_dias: float
    p10_dias: float
    promedio_dias: float
    mediana_dias: float
    p80_dias: float
    p90_dias: float
    p95_dias: float
    max_dias: float
    desviacion_std: float
    dias_preparacion_prom: float
    dias_espera_cola_prom: float
    dias_proceso_pedido_prom: float
    dias_retraso_incidencias_prom: float
    fecha_min: str
    fecha_mediana: str
    fecha_p80: str
    fecha_p90: str
    fecha_max: str
    fecha_min_iso: str
    fecha_mediana_iso: str
    fecha_p80_iso: str
    fecha_p90_iso: str
    fecha_max_iso: str
    delta_p80_vs_base: float
    histograma: list[dict[str, Any]]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ResultadoSimulacion:
    id_simulacion: str
    creado_en: str
    semilla_utilizada: int
    parametros: ParametrosSimulacion
    estado_planta: EstadoPlantaSnapshot
    escenario_principal: ResultadoEscenario
    escenarios: list[ResultadoEscenario]
    resumen_ejecutivo: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "id_simulacion": self.id_simulacion,
            "creado_en": self.creado_en,
            "semilla_utilizada": self.semilla_utilizada,
            "parametros": self.parametros.to_dict(),
            "estado_planta": self.estado_planta.to_dict(),
            "escenario_principal": self.escenario_principal.to_dict(),
            "escenarios": [e.to_dict() for e in self.escenarios],
            "resumen_ejecutivo": self.resumen_ejecutivo,
        }


def _parse_fecha_iso(fecha_raw: str | datetime.date | None) -> datetime.date:
    if isinstance(fecha_raw, datetime.datetime):
        return fecha_raw.date()
    if isinstance(fecha_raw, datetime.date):
        return fecha_raw
    texto = str(fecha_raw or "").strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.datetime.strptime(texto, fmt).date()
        except ValueError:
            continue
    return datetime.date.today()


def _sumar_dias_laborales(fecha_base: datetime.date, dias_habiles: int, dias_laborales_semana: int = 5) -> datetime.date:
    n_dias = max(int(dias_habiles or 0), 0)
    if n_dias == 0:
        return fecha_base
    max_weekday = 4 if dias_laborales_semana <= 5 else 5
    actual = fecha_base
    restantes = n_dias
    while restantes > 0:
        actual += datetime.timedelta(days=1)
        if actual.weekday() <= max_weekday:
            restantes -= 1
    return actual


def _percentil_lineal(muestra_ordenada: list[float], p: float) -> float:
    n = len(muestra_ordenada)
    if n == 0:
        return 0.0
    if n == 1:
        return float(muestra_ordenada[0])
    idx_real = max(0.0, min(1.0, p)) * (n - 1)
    idx_inf = int(math.floor(idx_real))
    idx_sup = int(math.ceil(idx_real))
    if idx_inf == idx_sup:
        return float(muestra_ordenada[idx_inf])
    frac = idx_real - idx_inf
    return float(muestra_ordenada[idx_inf] * (1.0 - frac) + muestra_ordenada[idx_sup] * frac)


def _construir_histograma(muestra_ordenada: list[float], num_bins: int = 12) -> list[dict[str, Any]]:
    total = len(muestra_ordenada)
    if total == 0:
        return []
    vmin = math.floor(muestra_ordenada[0])
    vmax = math.ceil(muestra_ordenada[-1])
    if vmax <= vmin:
        return [{"etiqueta": f"{vmin}d", "desde": vmin, "hasta": vmax, "conteo": total, "pct": 100.0, "prob_acum_pct": 100.0}]
    rango_total = vmax - vmin + 1
    bins_eff = max(6, min(num_bins, rango_total))
    ancho = max(1, math.ceil(rango_total / bins_eff))
    buckets: list[dict[str, Any]] = []
    inicio = vmin
    acumulado = 0
    idx = 0
    while inicio <= vmax:
        fin = inicio + ancho - 1
        conteo = 0
        while idx < total and muestra_ordenada[idx] <= fin + 0.999999:
            if muestra_ordenada[idx] >= inicio or inicio == vmin:
                conteo += 1
            idx += 1
        acumulado += conteo
        etiqueta = f"{inicio}d" if inicio == fin else f"{inicio}-{fin}d"
        buckets.append({
            "etiqueta": etiqueta, "desde": int(inicio), "hasta": int(fin),
            "conteo": conteo, "pct": round((conteo / total) * 100.0, 1),
            "prob_acum_pct": round((acumulado / total) * 100.0, 1),
        })
        inicio = fin + 1
    return buckets


class RepositorioDatosFabrica:
    """Lee la cola activa de lotes y el ritmo diario histórico directo desde PostgreSQL."""

    @staticmethod
    def _consultar_cola_sql(engine) -> tuple[dict[str, dict[str, int]], int, int]:
        cola_raw: dict[str, dict[str, int]] = {}
        pares_pedido = 0
        lotes_pedido = 0
        with engine.connect() as conn:
            rows = conn.execute(text("""
                SELECT COALESCE(d.codigo, 'PEDIDO') AS proceso,
                       l.estatus,
                       COUNT(*) AS lotes,
                       COALESCE(SUM(l.cantidad_pares), 0) AS pares
                FROM lotes_produccion l
                LEFT JOIN departamentos d ON d.id_departamento = l.id_departamento_actual
                WHERE l.estatus IN ('PEDIDO', 'EN_PROCESO')
                GROUP BY COALESCE(d.codigo, 'PEDIDO'), l.estatus
            """)).fetchall()
        for proc, est, lotes, pares in rows:
            if est == "PEDIDO" or proc == "PEDIDO":
                pares_pedido += int(pares or 0)
                lotes_pedido += int(lotes or 0)
            else:
                cola_raw[proc] = {"lotes": int(lotes or 0), "pares": int(pares or 0)}
        return cola_raw, pares_pedido, lotes_pedido

    @staticmethod
    def _calcular_capacidades_diarias(engine, anio_ref: int) -> dict[str, tuple[float, float, float]]:
        stats_depto: dict[str, tuple[float, float, float]] = {}
        with engine.connect() as conn:
            rows = conn.execute(text("""
                SELECT d.codigo, pd.fecha, SUM(pd.pares) AS total_dia
                FROM produccion_diaria pd
                JOIN departamentos d ON d.id_departamento = pd.id_departamento
                JOIN semanas_fabriles sf ON sf.id_semana = pd.id_semana
                WHERE sf.anio = :anio
                GROUP BY d.codigo, pd.fecha
            """), {"anio": int(anio_ref)}).fetchall()

        por_dep: dict[str, list[int]] = {}
        for dep, _, tot in rows:
            por_dep.setdefault(dep, []).append(int(tot or 0))
        for dep, vals in por_dep.items():
            prom = float(statistics.mean(vals))
            sd = float(statistics.stdev(vals)) if len(vals) > 1 else prom * CV_RESPALDO
            cv = min(0.45, max(0.08, sd / prom)) if prom > 0 else CV_RESPALDO
            stats_depto[dep] = (round(prom, 1), round(sd, 1), round(cv, 3))
        return stats_depto

    @classmethod
    def obtener_estado_planta(cls, engine, anio: int | None = None) -> EstadoPlantaSnapshot:
        anios_disp = produccion_service.listar_anios_disponibles()
        anio_ref = int(anio) if anio else (anios_disp[0] if anios_disp else datetime.date.today().year)
        cola_raw, pares_pedido, lotes_pedido = cls._consultar_cola_sql(engine)
        stats_depto = cls._calcular_capacidades_diarias(engine, anio_ref)

        etapas: list[EtapaEstado] = []
        pares_en_planta = 0
        lotes_en_planta = 0
        core_caps: list[tuple[str, float, float]] = []

        for etapa_cfg in ETAPAS_FABRICA:
            clave = etapa_cfg["clave"]
            datos_sql = cola_raw.get(clave, {"lotes": 0, "pares": 0})
            lotes_e = int(datos_sql["lotes"])
            pares_e = int(datos_sql["pares"])
            pares_en_planta += pares_e
            lotes_en_planta += lotes_e

            cap_dia, sd_dia, cv_dia = stats_depto.get(
                clave, (CAPACIDAD_RESPALDO_DIARIA, round(CAPACIDAD_RESPALDO_DIARIA * CV_RESPALDO, 1), CV_RESPALDO)
            )
            dias_cola = round(pares_e / max(cap_dia, 1.0), 2)
            etapas.append(
                EtapaEstado(
                    nombre=clave, etiqueta=etapa_cfg["label"], lotes=lotes_e, pares=pares_e,
                    capacidad_diaria=cap_dia, desviacion_diaria=sd_dia, cv=cv_dia,
                    dias_cola_estimados=dias_cola, es_cuello_botella=False,
                )
            )
            if etapa_cfg["core"]:
                core_caps.append((clave, cap_dia, cv_dia))

        cuello_carga = "SIN CARGA"
        if etapas:
            etapa_max = max(etapas, key=lambda e: (e.dias_cola_estimados, e.pares))
            if etapa_max.pares > 0:
                etapa_max.es_cuello_botella = True
                cuello_carga = etapa_max.nombre

        if core_caps:
            menor = min(core_caps, key=lambda x: x[1])
            cuello_ritmo = menor[0]
            adorno = [x for x in core_caps if x[0] == "ADORNO"]
            if adorno and adorno[0][1] > 0:
                capacidad_base = round(min(adorno[0][1], menor[1] * 1.03), 1)
                cv_base = round(max(0.10, min(0.35, statistics.mean(x[2] for x in core_caps))), 3)
            else:
                capacidad_base = round(menor[1], 1)
                cv_base = round(max(0.10, min(0.35, menor[2])), 3)
        else:
            cuello_ritmo = "ADORNO"
            capacidad_base = CAPACIDAD_RESPALDO_DIARIA
            cv_base = CV_RESPALDO

        return EstadoPlantaSnapshot(
            fecha_consulta=datetime.datetime.now().strftime("%d/%m/%Y %H:%M"),
            anio_referencia=anio_ref, cola_por_etapa=etapas,
            pares_en_planta=pares_en_planta, lotes_en_planta=lotes_en_planta,
            pares_en_pedido=pares_pedido, lotes_en_pedido=lotes_pedido,
            pares_cola_total=pares_en_planta + pares_pedido,
            capacidad_base_diaria=max(capacidad_base, 20.0), cv_capacidad=cv_base,
            cuello_botella_carga=cuello_carga, cuello_botella_ritmo=cuello_ritmo,
            dias_transito_base=6.0,
        )


class MotorSimulacionCalzado:
    """Motor Monte Carlo día a día con semilla común (CRN)."""

    @staticmethod
    def normalizar_parametros(raw: dict[str, Any] | ParametrosSimulacion, snapshot: EstadoPlantaSnapshot) -> tuple[ParametrosSimulacion, int]:
        datos = raw.to_dict() if isinstance(raw, ParametrosSimulacion) else dict(raw or {})
        cantidad = max(1, min(200000, int(float(datos.get("cantidad_pares") or 500))))
        prio_raw = str(datos.get("prioridad") or PrioridadPedido.NORMAL.value).strip().lower()
        prioridad = prio_raw if prio_raw in ("normal", "alta", "urgente") else PrioridadPedido.NORMAL.value
        cap_in = float(datos.get("capacidad_diaria_base") or 0)
        capacidad_base = snapshot.capacidad_base_diaria if cap_in <= 0 else cap_in
        cola_in = int(float(datos.get("cola_actual_pares") if datos.get("cola_actual_pares") is not None else -1))
        cola_val = snapshot.pares_cola_total if cola_in < 0 else cola_in
        semilla = abs(int(float(datos.get("semilla") or 42)))
        fecha_ini_iso = _parse_fecha_iso(datos.get("fecha_inicio")).strftime("%Y-%m-%d")

        params = ParametrosSimulacion(
            cantidad_pares=cantidad, prioridad=prioridad,
            capacidad_diaria_base=round(max(10.0, capacidad_base), 1),
            cola_actual_pares=max(0, cola_val), incluir_pedidos_pendientes=True,
            dias_laborales_semana=5, iteraciones=max(100, min(5000, int(datos.get("iteraciones") or 2000))),
            semilla=semilla, fecha_inicio=fecha_ini_iso,
            prob_incidencia_diaria=0.12, cv_eficiencia=snapshot.cv_capacidad,
        )
        return params, semilla

    @staticmethod
    def _cola_efectiva(cola_tot: int, en_planta: int, prio: str, factor: float) -> float:
        base = float(cola_tot) * factor
        if prio == "urgente":
            return round(min(float(en_planta) * factor, base) * 0.15, 2)
        if prio == "alta":
            return round(min(float(en_planta) * factor, base * 0.65), 2)
        return round(base, 2)

    @classmethod
    def _simular_escenario(
        cls, clave: str, nombre: str, descripcion: str, params: ParametrosSimulacion,
        snapshot: EstadoPlantaSnapshot, semilla: int, prioridad_escenario: str,
        factor_capacidad: float = 1.0, factor_cola: float = 1.0,
        prob_incidencia_override: float | None = None, factor_transito: float = 1.0,
    ) -> ResultadoEscenario:
        rng = random.Random(semilla)
        fecha_ini = _parse_fecha_iso(params.fecha_inicio)
        prob_inc = params.prob_incidencia_diaria if prob_incidencia_override is None else prob_incidencia_override
        cola_base = cls._cola_efectiva(params.cola_actual_pares, snapshot.pares_en_planta, prioridad_escenario, factor_cola)
        esc_p = 1.0 if prioridad_escenario == "normal" else (0.75 if prioridad_escenario == "alta" else 0.45)
        esc_t = 1.0 if prioridad_escenario == "normal" else (0.90 if prioridad_escenario == "alta" else 0.80)

        p_min, p_moda, p_max = params.dias_preparacion_min * esc_p, params.dias_preparacion_moda * esc_p, params.dias_preparacion_max * esc_p
        t_min, t_max = params.dias_transito_min * factor_transito * esc_t, params.dias_transito_max * factor_transito * esc_t

        totales, preps, esps, procs, rets, caps = [], [], [], [], [], []
        for _ in range(params.iteraciones):
            dp = rng.triangular(p_min, p_max, p_moda)
            dt = rng.uniform(t_min, t_max)
            cola_r = cola_base * rng.choice((0.95, 1.0, 1.05))
            ped_r = float(params.cantidad_pares)
            dc = dp_it = dr_it = cap_ac = 0.0
            d_trab = 0
            while (cola_r > 0.0 or ped_r > 0.0) and d_trab < 1500:
                d_trab += 1
                eff = max(0.45, min(1.30, rng.gauss(factor_capacidad, params.cv_eficiencia)))
                f_inc = 1.0
                if prob_inc > 0 and rng.random() < prob_inc:
                    sev = rng.choices(("menor", "moderada", "severa"), weights=(0.55, 0.30, 0.15), k=1)[0]
                    perd = rng.uniform(0.15, 0.25) if sev == "menor" else (rng.uniform(0.30, 0.45) if sev == "moderada" else rng.uniform(0.50, 0.70))
                    f_inc = 1.0 - perd
                    dr_it += perd
                cap_dia = max(5.0, params.capacidad_diaria_base * eff * f_inc)
                cap_ac += cap_dia
                if cola_r > 0.0:
                    if cap_dia <= cola_r:
                        cola_r -= cap_dia
                        dc += 1.0
                    else:
                        frac = cola_r / cap_dia
                        dc += frac
                        sob = cap_dia - cola_r
                        cola_r = 0.0
                        if ped_r <= sob:
                            dp_it += ped_r / cap_dia
                            ped_r = 0.0
                        else:
                            ped_r -= sob
                            dp_it += 1.0 - frac
                else:
                    if ped_r <= cap_dia:
                        dp_it += ped_r / cap_dia
                        ped_r = 0.0
                    else:
                        ped_r -= cap_dia
                        dp_it += 1.0
            totales.append(dp + max(dt, dc + dp_it))
            preps.append(dp)
            esps.append(dc)
            procs.append(dp_it)
            rets.append(dr_it)
            caps.append(cap_ac / d_trab if d_trab > 0 else params.capacidad_diaria_base * factor_capacidad)

        ord_t = sorted(totales)
        min_d, p10_d = round(ord_t[0], 1), round(_percentil_lineal(ord_t, 0.10), 1)
        med_d, p80_d = round(_percentil_lineal(ord_t, 0.50), 1), round(_percentil_lineal(ord_t, 0.80), 1)
        p90_d, p95_d = round(_percentil_lineal(ord_t, 0.90), 1), round(_percentil_lineal(ord_t, 0.95), 1)
        max_d = round(ord_t[-1], 1)

        f_min = _sumar_dias_laborales(fecha_ini, math.ceil(min_d), params.dias_laborales_semana)
        f_med = _sumar_dias_laborales(fecha_ini, math.ceil(med_d), params.dias_laborales_semana)
        f_p80 = _sumar_dias_laborales(fecha_ini, math.ceil(p80_d), params.dias_laborales_semana)
        f_p90 = _sumar_dias_laborales(fecha_ini, math.ceil(p90_d), params.dias_laborales_semana)
        f_max = _sumar_dias_laborales(fecha_ini, math.ceil(max_d), params.dias_laborales_semana)

        return ResultadoEscenario(
            clave=clave, nombre=nombre, descripcion=descripcion, prioridad_aplicada=prioridad_escenario,
            capacidad_media_diaria=round(statistics.mean(caps), 1), cola_efectiva_media=round(cola_base, 1),
            prob_incidencia_aplicada=round(prob_inc, 3), min_dias=min_d, p10_dias=p10_d,
            promedio_dias=round(statistics.mean(ord_t), 1), mediana_dias=med_d, p80_dias=p80_d,
            p90_dias=p90_d, p95_dias=p95_d, max_dias=max_d,
            desviacion_std=round(statistics.stdev(ord_t), 1) if len(ord_t) > 1 else 0.0,
            dias_preparacion_prom=round(statistics.mean(preps), 1),
            dias_espera_cola_prom=round(statistics.mean(esps), 1),
            dias_proceso_pedido_prom=round(statistics.mean(procs), 1),
            dias_retraso_incidencias_prom=round(statistics.mean(rets), 1),
            fecha_min=f_min.strftime("%d/%m/%Y"), fecha_mediana=f_med.strftime("%d/%m/%Y"),
            fecha_p80=f_p80.strftime("%d/%m/%Y"), fecha_p90=f_p90.strftime("%d/%m/%Y"),
            fecha_max=f_max.strftime("%d/%m/%Y"), fecha_min_iso=f_min.isoformat(),
            fecha_mediana_iso=f_med.isoformat(), fecha_p80_iso=f_p80.isoformat(),
            fecha_p90_iso=f_p90.isoformat(), fecha_max_iso=f_max.isoformat(),
            delta_p80_vs_base=0.0, histograma=_construir_histograma(ord_t, 12),
        )

    @classmethod
    def ejecutar(cls, snapshot: EstadoPlantaSnapshot, raw_params: dict[str, Any] | ParametrosSimulacion) -> ResultadoSimulacion:
        params, semilla = cls.normalizar_parametros(raw_params, snapshot)
        esc_base = cls._simular_escenario("normal", "Escenario Base (Operación Normal)", "Condiciones actuales de planta, ritmo histórico e incidencias estándar.", params, snapshot, semilla, params.prioridad, 1.0, 1.0, params.prob_incidencia_diaria, 1.0)
        esc_sat = cls._simular_escenario("saturacion", "Saturación / Cuello de Botella", "+35% carga en cola, -15% de ritmo y mayor riesgo operativo.", params, snapshot, semilla, params.prioridad, 0.85, 1.35, min(0.65, params.prob_incidencia_diaria * 1.9 + 0.08), 1.15)
        esc_ref = cls._simular_escenario("refuerzo", "Ajuste de Capacidad (+25%)", "Refuerzo en etapa crítica (+25% capacidad y menor incidencia).", params, snapshot, semilla, params.prioridad, 1.25, 1.0, params.prob_incidencia_diaria * 0.70, 0.90)
        esc_exp = cls._simular_escenario("express", "Prioridad Urgente / Flujo Directo", "Ingresa al frente de la línea sin esperar pedidos pendientes de cortar.", params, snapshot, semilla, "urgente", 1.0, 1.0, params.prob_incidencia_diaria, 1.0)

        escenarios = [esc_base, esc_sat, esc_ref, esc_exp]
        for e in escenarios:
            e.delta_p80_vs_base = round(e.p80_dias - esc_base.p80_dias, 1)

        resumen = (
            f"Para {params.cantidad_pares:,} pares en prioridad {params.prioridad.upper()} "
            f"(capacidad base {params.capacidad_diaria_base:.1f} p/día y cola inicial {params.cola_actual_pares:,} p): "
            f"entrega mediana en {esc_base.mediana_dias:.1f} días hábiles ({esc_base.fecha_mediana}), "
            f"fecha recomendada P80 en {esc_base.p80_dias:.1f} días ({esc_base.fecha_p80}) "
            f"y conservadora P90 en {esc_base.p90_dias:.1f} días ({esc_base.fecha_p90})."
        )
        return ResultadoSimulacion(
            id_simulacion=uuid.uuid4().hex[:10], creado_en=datetime.datetime.now().strftime("%d/%m/%Y %H:%M"),
            semilla_utilizada=semilla, parametros=params, estado_planta=snapshot,
            escenario_principal=esc_base, escenarios=escenarios, resumen_ejecutivo=resumen,
        )


def obtener_estado_planta(engine, anio: int | None = None) -> dict[str, Any]:
    return RepositorioDatosFabrica.obtener_estado_planta(engine, anio=anio).to_dict()


def ejecutar_simulacion(engine, payload: dict[str, Any] | ParametrosSimulacion | None = None) -> dict[str, Any]:
    datos_in = payload.to_dict() if isinstance(payload, ParametrosSimulacion) else dict(payload or {})
    anio = datos_in.get("anio_referencia")
    snapshot = RepositorioDatosFabrica.obtener_estado_planta(engine, anio=int(anio) if anio and str(anio).isdigit() else None)
    return MotorSimulacionCalzado.ejecutar(snapshot, datos_in).to_dict()
