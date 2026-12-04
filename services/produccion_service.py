"""
Servicio de Producción Diaria, Personal y Radar Departamental (100% SQL).

Consulta directamente las tablas normalizadas en PostgreSQL:
    departamentos -> trabajadores -> produccion_diaria -> semanas_fabriles
"""

from __future__ import annotations

import datetime
from typing import Any

from sqlalchemy import text
from database.connection import engine


def listar_anios_disponibles() -> list[int]:
    """Devuelve los años presentes en semanas_fabriles / produccion_diaria."""
    with engine.connect() as conn:
        rows = conn.execute(text("SELECT DISTINCT anio FROM semanas_fabriles ORDER BY anio DESC")).fetchall()
    return [int(r[0]) for r in rows] or [datetime.date.today().year]


def obtener_catalogo_trabajadores() -> list[dict[str, Any]]:
    """Lista los trabajadores activos ordenados por flujo operativo de planta."""
    with engine.connect() as conn:
        rows = conn.execute(text("""
            SELECT t.id_trabajador, t.nombre, d.codigo
            FROM trabajadores t
            JOIN departamentos d ON d.id_departamento = t.id_departamento_principal
            WHERE t.estatus = 'A'
            ORDER BY d.orden_operativo ASC, t.id_trabajador ASC
        """)).fetchall()
    return [{"idtrabajador": r[0], "nombre": r[1], "departamento": r[2]} for r in rows]


def _cargar_registros_sql(anio: int) -> dict[str, Any]:
    """Consulta los registros atómicos diarios desde PostgreSQL."""
    dias_es = {0: "LUNES", 1: "MARTES", 2: "MIERCOLES", 3: "JUEVES", 4: "VIERNES", 5: "SABADO", 6: "DOMINGO"}
    orden_dia = {"JUEVES": 1, "VIERNES": 2, "SABADO": 3, "LUNES": 4, "MARTES": 5, "MIERCOLES": 6, "DOMINGO": 7}

    with engine.connect() as conn:
        rows = conn.execute(text("""
            SELECT
                pd.fecha,
                sf.anio,
                sf.semana_num,
                sf.semana_cod,
                sf.mes_num,
                UPPER(sf.mes_nombre) AS mes_nombre,
                d.codigo AS depto,
                d.orden_operativo,
                t.nombre AS trabajador,
                t.slug,
                COALESCE(pd.fraccion, t.fraccion_default) AS fraccion,
                pd.pares,
                pd.id_trabajador
            FROM produccion_diaria pd
            JOIN semanas_fabriles sf ON sf.id_semana = pd.id_semana
            JOIN departamentos d ON d.id_departamento = pd.id_departamento
            JOIN trabajadores t ON t.id_trabajador = pd.id_trabajador
            WHERE sf.anio = :anio
            ORDER BY pd.fecha ASC, d.orden_operativo ASC, t.id_trabajador ASC
        """), {"anio": int(anio)}).fetchall()

    registros = []
    semanas_map = {}
    meses_map = {}
    for r in rows:
        f_obj = r[0]
        dia_nom = dias_es.get(f_obj.weekday(), "DIA")
        sem_cod = str(r[3]).upper()
        mes_nom = str(r[5]).upper()
        semanas_map[sem_cod] = int(r[2])
        meses_map[int(r[4])] = mes_nom
        registros.append({
            "mes": mes_nom,
            "mes_num": int(r[4]),
            "anio": int(r[1]),
            "semana": sem_cod,
            "semana_num": int(r[2]),
            "dia": dia_nom,
            "orden_dia": orden_dia.get(dia_nom, 99),
            "dia_num": str(f_obj.day),
            "fecha": f_obj,
            "fecha_str": f_obj.strftime("%d/%m/%Y"),
            "depto": str(r[6]).upper(),
            "orden_operativo": int(r[7]),
            "trabajador": f"{r[8]} ({r[10]})" if r[10] and f"({r[10]})" not in r[8] else r[8],
            "base_trabajador": r[8],
            "slug": r[9],
            "fraccion": r[10],
            "pares": int(r[11]),
            "id_trabajador": int(r[12]),
        })

    semanas_ord = [k for k, _ in sorted(semanas_map.items(), key=lambda kv: kv[1])]
    meses_ord = [(m, meses_map[m]) for m in sorted(meses_map.keys())]
    return {"registros": registros, "semanas": semanas_ord, "meses": meses_ord}


def obtener_resumen_trabajadores(
    anio: int = 2026, q: str = None, depto: str = None, solo_activos: bool = True
) -> dict[str, Any]:
    """Devuelve trabajadores ordenados exactamente por flujo operativo usando llaves foráneas."""
    with engine.connect() as conn:
        deps_ord = conn.execute(text("""
            SELECT codigo, orden_operativo
            FROM departamentos
            WHERE orden_operativo <= 8
            ORDER BY orden_operativo ASC
        """)).fetchall()
    orden_dep_map = {r[0]: int(r[1]) for r in deps_ord}

    datos = _cargar_registros_sql(anio)
    registros = datos["registros"]

    por_trab: dict[str, dict[str, Any]] = {}
    deptos_presentes = set()
    for r in registros:
        base = r["base_trabajador"]
        dep = r["depto"]
        deptos_presentes.add(dep)
        if base not in por_trab:
            por_trab[base] = {
                "nombre": base,
                "slug": r["slug"],
                "departamentos": set(),
                "total_pares": 0,
                "jornadas": set(),
                "fracciones": set(),
                "orden_operacion": orden_dep_map.get(dep, 99),
            }
        it = por_trab[base]
        it["departamentos"].add(dep)
        it["orden_operacion"] = min(it["orden_operacion"], orden_dep_map.get(dep, 99))
        it["total_pares"] += r["pares"]
        it["jornadas"].add(r["fecha"])
        if r["fraccion"]:
            it["fracciones"].add(r["fraccion"])

    lista = []
    for base, it in por_trab.items():
        d_list = sorted(it["departamentos"], key=lambda x: (orden_dep_map.get(x, 99), x))
        n_dias = len(it["jornadas"])
        lista.append({
            "nombre": base,
            "slug": it["slug"],
            "departamentos": d_list,
            "deptos_str": ", ".join(d_list),
            "total_pares": it["total_pares"],
            "dias_trabajados": n_dias,
            "promedio_diario": round(it["total_pares"] / n_dias, 1) if n_dias > 0 else 0,
            "fracciones": sorted(it["fracciones"]),
            "activo": True,
            "orden_operacion": it["orden_operacion"],
        })

    lista.sort(key=lambda x: (x["orden_operacion"], x["nombre"]))

    if q:
        q_up = q.strip().upper()
        lista = [t for t in lista if q_up in t["nombre"].upper() or any(q_up in d for d in t["departamentos"])]
    if depto:
        d_up = depto.strip().upper()
        lista = [t for t in lista if d_up in t["departamentos"]]

    if depto:
        total_pares_mostrar = sum(r["pares"] for r in registros if r["depto"] == depto.strip().upper())
    elif q:
        total_pares_mostrar = sum(t["total_pares"] for t in lista)
    else:
        total_pares_mostrar = sum(r["pares"] for r in registros if r["depto"] == "ADORNO")

    return {
        "trabajadores": lista,
        "departamentos": sorted(deptos_presentes, key=lambda x: (orden_dep_map.get(x, 99), x)),
        "total_trabajadores": len(lista),
        "total_pares": total_pares_mostrar,
        "anios_disponibles": listar_anios_disponibles(),
        "ultimo_mes_activo": datos["meses"][-1][1] if datos["meses"] else "",
    }


def obtener_radar_departamentos(anio: int = 2026, mes: str = None, semana: str = None) -> dict[str, Any]:
    """Calcula semáforo semanal de metas (1,000 pares), embudo secuencial y fracciones A/B/C."""
    datos = _cargar_registros_sql(anio)
    registros = datos["registros"]
    semanas = datos["semanas"]
    meses = datos["meses"]

    if not registros:
        return {
            "mes_activo": mes or "",
            "semana_activa": semana or "",
            "meta_semanal": 1000,
            "semaforo": [],
            "embudo": [],
            "fracciones": {},
            "semanas_disponibles": semanas,
            "semanas_mes": [],
            "meses_disponibles": meses,
            "total_pares_semana": 0,
        }

    if not mes and not semana:
        mes_activo = registros[-1]["mes"]
        semana_activa = registros[-1]["semana"]
    elif mes and not semana:
        mes_activo = mes.strip().upper()
        regs_m = [r for r in registros if r["mes"] == mes_activo]
        semana_activa = regs_m[-1]["semana"] if regs_m else registros[-1]["semana"]
    elif semana and not mes:
        semana_activa = semana.strip().upper()
        regs_s = [r for r in registros if r["semana"] == semana_activa]
        mes_activo = regs_s[-1]["mes"] if regs_s else registros[-1]["mes"]
    else:
        mes_activo = mes.strip().upper()
        semana_activa = semana.strip().upper()
        sems_m = [r["semana"] for r in registros if r["mes"] == mes_activo]
        if sems_m and semana_activa not in sems_m:
            semana_activa = sems_m[-1]

    meta_semanal = 1000
    regs_per = [r for r in registros if r["mes"] == mes_activo and r["semana"] == semana_activa]

    with engine.connect() as conn:
        sec_deptos = [
            r[0]
            for r in conn.execute(text("SELECT codigo FROM departamentos WHERE orden_operativo <= 8 ORDER BY orden_operativo")).fetchall()
        ]

    semaforo = []
    totales_depto = {}
    for d in sec_deptos:
        pares = sum(r["pares"] for r in regs_per if r["depto"] == d)
        totales_depto[d] = pares
        pct = round((pares / meta_semanal) * 100, 1)
        if pct >= 100:
            color, bg, badge, est = "green", "bg-emerald-50 border-emerald-400 text-emerald-800", "bg-emerald-500 text-white", "Meta Cumplida"
        elif pct >= 30:
            color, bg, badge, est = "yellow", "bg-amber-50 border-amber-400 text-amber-800", "bg-amber-500 text-white", "En Progreso"
        else:
            color, bg, badge, est = "red", "bg-red-50 border-red-400 text-red-800", "bg-red-600 text-white", "Cuello de Botella"
        semaforo.append({
            "departamento": d, "pares": pares, "meta": meta_semanal, "pct": pct,
            "color": color, "bg_color": bg, "badge_color": badge, "estado": est,
        })

    embudo = []
    max_p = max(totales_depto.values()) if totales_depto and max(totales_depto.values()) > 0 else 1
    prev_p, prev_d = None, None
    for d in sec_deptos:
        p = totales_depto[d]
        alerta = None
        dif = 0
        if prev_p is not None and p < prev_p:
            dif = prev_p - p
            alerta = f"Rezago / Cuello de botella: -{dif:,} pares vs {prev_d}"
        embudo.append({
            "departamento": d, "pares": p, "prev_depto": prev_d,
            "dif": dif, "alerta": alerta, "pct_barra": round((p / max_p) * 100, 1),
        })
        prev_p, prev_d = p, d

    desglose_fracciones = {}
    for d in ("PESPUNTE", "JARETA"):
        sub_d = [r for r in regs_per if r["depto"] == d]
        tot = sum(r["pares"] for r in sub_d)
        desglose_fracciones[d] = {"total": tot}
        for fr in ("A", "B", "C"):
            fv = sum(r["pares"] for r in sub_d if r["fraccion"] == fr)
            desglose_fracciones[d][fr] = {"pares": fv, "pct": round((fv / tot) * 100, 1) if tot > 0 else 0}

    semanas_mes = [s for s in semanas if any(r["mes"] == mes_activo and r["semana"] == s for r in registros)]
    return {
        "mes_activo": mes_activo,
        "semana_activa": semana_activa,
        "meta_semanal": meta_semanal,
        "semaforo": semaforo,
        "embudo": embudo,
        "fracciones": desglose_fracciones,
        "semanas_disponibles": semanas,
        "semanas_mes": semanas_mes,
        "meses_disponibles": meses,
        "total_pares_semana": totales_depto.get("ADORNO", 0),
    }


def obtener_detalle_trabajador(
    identificador: str,
    anio: int = 2026,
    mes: str = None,
    semana: str = None,
    dia: str = None,
    depto: str = None,
) -> dict[str, Any]:
    """Devuelve estadísticas, serie Chart.js y tabla diaria desde produccion_diaria."""
    datos = _cargar_registros_sql(anio)
    todos = datos["registros"]
    clean_slug = identificador.strip().lower()
    clean_nom = identificador.replace("_", " ").strip().upper()

    regs_trab = [
        r for r in todos
        if r["slug"] == clean_slug or r["base_trabajador"].upper() == clean_nom or clean_nom in r["base_trabajador"].upper()
    ]
    deptos_anio = sorted(list({r["depto"] for r in regs_trab}))

    semanas_por_mes = {}
    sem_a_mes = {}
    for r in todos:
        semanas_por_mes.setdefault(r["mes"], []).append(r["semana"])
        sem_a_mes[r["semana"]] = r["mes"]
    for m in semanas_por_mes:
        semanas_por_mes[m] = sorted(set(semanas_por_mes[m]), key=lambda s: int(s.split()[-1]) if s.split()[-1].isdigit() else 999)

    mes_clean = mes.strip().upper() if mes and mes.strip() else ""
    sem_clean = semana.strip().upper() if semana and semana.strip() else ""
    if mes_clean and sem_clean and sem_clean not in semanas_por_mes.get(mes_clean, []):
        sem_clean = ""

    regs_per = regs_trab
    if mes_clean:
        regs_per = [r for r in regs_per if r["mes"] == mes_clean]
    if sem_clean:
        regs_per = [r for r in regs_per if r["semana"] == sem_clean]
    if dia and dia.strip():
        d_cl = dia.strip()
        regs_per = [r for r in regs_per if r["fecha"].isoformat() == d_cl or r["fecha_str"] == d_cl]

    pares_dep = {}
    for r in regs_per:
        pares_dep[r["depto"]] = pares_dep.get(r["depto"], 0) + r["pares"]
    deptos_disponibles = [{"depto": d, "pares": pares_dep.get(d, 0)} for d in sorted(deptos_anio, key=lambda x: (-pares_dep.get(x, 0), x))]

    depto_clean = depto.strip().upper() if depto and depto.strip() else ""
    regs_filt = [r for r in regs_per if r["depto"] == depto_clean] if depto_clean else regs_per

    tot_pares = sum(r["pares"] for r in regs_filt)
    tot_dias = len({r["fecha"] for r in regs_filt})
    prom_dia = round(tot_pares / tot_dias, 1) if tot_dias > 0 else 0

    record = {"dia": "N/A", "pares": 0, "detalle": ""}
    if regs_filt:
        agg = {}
        for r in regs_filt:
            k = (r["mes"], r["semana"], r["dia"], r["fecha_str"])
            agg[k] = agg.get(k, 0) + r["pares"]
        mk = max(agg.keys(), key=lambda x: agg[x])
        record = {"dia": mk[2], "pares": agg[mk], "detalle": f"{mk[3]} ({mk[0]} · {mk[1]})"}

    desg_dep = {}
    desg_fr = {}
    fechas_map = {}
    for r in regs_filt:
        desg_dep[r["depto"]] = desg_dep.get(r["depto"], 0) + r["pares"]
        if r["fraccion"]:
            desg_fr[r["fraccion"]] = desg_fr.get(r["fraccion"], 0) + r["pares"]
        fechas_map[r["fecha_str"]] = fechas_map.get(r["fecha_str"], 0) + r["pares"]

    nombre_dsp = regs_trab[0]["base_trabajador"] if regs_trab else clean_nom
    inicio_act = f"{regs_trab[0]['fecha_str']} · {regs_trab[0]['semana']}" if regs_trab else ""

    return {
        "trabajador": {
            "nombre": nombre_dsp,
            "departamentos": deptos_anio,
            "deptos_str": ", ".join(deptos_anio) or "Sin asignar",
        },
        "stats": {
            "total_pares": tot_pares,
            "total_pares_periodo": sum(r["pares"] for r in regs_per),
            "total_dias": tot_dias,
            "promedio_diario": prom_dia,
            "dia_record": record,
            "desglose_deptos": [{"depto": k, "pares": v, "pct": round(v / tot_pares * 100, 1) if tot_pares else 0} for k, v in sorted(desg_dep.items(), key=lambda x: -x[1])],
            "desglose_fracciones": [{"fraccion": k, "pares": v, "pct": round(v / tot_pares * 100, 1) if tot_pares else 0} for k, v in sorted(desg_fr.items())],
            "deptos_disponibles": deptos_disponibles,
            "tabla_diaria": list(reversed(regs_filt)),
            "chart_labels": list(fechas_map.keys()),
            "chart_values": list(fechas_map.values()),
            "anios_disponibles": listar_anios_disponibles(),
            "semanas_disponibles": semanas_por_mes.get(mes_clean, datos["semanas"]) if mes_clean else datos["semanas"],
            "semanas_todas": datos["semanas"],
            "semanas_por_mes": semanas_por_mes,
            "sem_a_mes": sem_a_mes,
            "meses_disponibles": datos["meses"],
            "mes_bloqueado": bool(sem_clean and not mes_clean),
            "mes_de_semana": sem_a_mes.get(sem_clean, "") if (sem_clean and not mes_clean) else "",
            "inicio_actividad": inicio_act,
            "filtros": {"anio": anio, "mes": mes_clean, "semana": sem_clean, "dia": dia or "", "depto": depto_clean},
        },
    }
