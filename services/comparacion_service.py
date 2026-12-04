"""
Servicio de Comparación Financiera Semanal (Salió vs. Entró) — 100% SQL.

Consulta la vista analítica vw_comparacion_semanal y el detalle de notas/pagos en BD.
"""

from __future__ import annotations

import datetime
from typing import Any

from sqlalchemy import text
from database.connection import engine


def _evaluar_semaforo(salio: float, entro: float) -> dict[str, Any]:
    dif = round(entro - salio, 2)
    if salio > 0:
        pct = round((entro / salio) * 100.0, 1)
        pct_barra = round(min(pct, 100.0), 1)
        if pct >= 100.0:
            return {
                "pct": pct, "pct_barra": pct_barra, "color": "green",
                "bg_color": "bg-emerald-50 border-emerald-400 text-emerald-800",
                "badge_color": "bg-emerald-500 text-white", "barra_color": "bg-emerald-600",
                "estado": "Meta Superada" if pct > 100.0 else "Meta Cubierta",
                "categoria": "cumplida", "diferencia": dif,
            }
        if pct >= 30.0:
            return {
                "pct": pct, "pct_barra": pct_barra, "color": "yellow",
                "bg_color": "bg-amber-50 border-amber-400 text-amber-800",
                "badge_color": "bg-amber-500 text-white", "barra_color": "bg-amber-500",
                "estado": "En Recuperación", "categoria": "parcial", "diferencia": dif,
            }
        return {
            "pct": pct, "pct_barra": pct_barra, "color": "red",
            "bg_color": "bg-red-50 border-red-400 text-red-800",
            "badge_color": "bg-red-600 text-white", "barra_color": "bg-red-600",
            "estado": "Ingreso Bajo", "categoria": "baja", "diferencia": dif,
        }
    if entro > 0:
        return {
            "pct": 100.0, "pct_barra": 100.0, "color": "green",
            "bg_color": "bg-emerald-50 border-emerald-400 text-emerald-800",
            "badge_color": "bg-emerald-600 text-white", "barra_color": "bg-emerald-600",
            "estado": "Solo Ingreso", "categoria": "cumplida", "diferencia": dif,
        }
    return {
        "pct": 0.0, "pct_barra": 0.0, "color": "red",
        "bg_color": "bg-gray-50 border-gray-300 text-gray-600",
        "badge_color": "bg-gray-500 text-white", "barra_color": "bg-gray-400",
        "estado": "Sin Movimiento", "categoria": "baja", "diferencia": 0.0,
    }


def _rango_jue_mie(jue: datetime.date, mie: datetime.date, cerrada: bool) -> str:
    meses_ab = {1: "Ene", 2: "Feb", 3: "Mar", 4: "Abr", 5: "May", 6: "Jun", 7: "Jul", 8: "Ago", 9: "Sep", 10: "Oct", 11: "Nov", 12: "Dic"}
    base = (
        f"Jue {jue.day} - Mié {mie.day} {meses_ab[mie.month]}"
        if jue.month == mie.month
        else f"Jue {jue.day} {meses_ab[jue.month]} - Mié {mie.day} {meses_ab[mie.month]}"
    )
    return base if cerrada else f"{base} (En curso)"


def obtener_comparacion_semanal(anio: int | None = None) -> dict[str, Any]:
    with engine.connect() as conn:
        anios_disp = [
            int(r[0])
            for r in conn.execute(text("SELECT DISTINCT anio FROM semanas_fabriles ORDER BY anio DESC")).fetchall()
        ]
        anio_sel = int(anio) if (anio and int(anio) in anios_disp) else (anios_disp[0] if anios_disp else datetime.date.today().year)

        rows_sem = conn.execute(text("""
            SELECT id_semana, semana_num, mes_num, mes_nombre, fecha_inicio_jue, fecha_fin_mie, cerrada,
                   notas_salidas, pares_salidos, monto_salio, depositos, monto_entro
            FROM vw_comparacion_semanal
            WHERE anio = :anio AND (pares_salidos > 0 OR monto_salio > 0 OR monto_entro > 0)
            ORDER BY semana_num ASC
        """), {"anio": anio_sel}).fetchall()

        # Detalle de notas salidas por semana
        sal_rows = conn.execute(text("""
            SELECT nv.id_semana, nv.fecha_emision, c.nombre, v.id_vendedor, nv.folio,
                   l.num_orden, pr.codigo_estilo || ' · ' || pr.piel || ' ' || pr.color_piel AS estilo,
                   pv.cantidad_pares, pv.importe
            FROM notas_venta nv
            JOIN clientes c ON c.id_cliente = nv.id_cliente
            JOIN vendedores v ON v.id_vendedor = nv.id_vendedor
            JOIN partidas_venta pv ON pv.id_nota = nv.id_nota
            JOIN lotes_produccion l ON l.id_lote = pv.id_lote
            JOIN productos pr ON pr.id_producto = l.id_producto
            JOIN semanas_fabriles sf ON sf.id_semana = nv.id_semana
            WHERE sf.anio = :anio AND NOT nv.cancelada
            ORDER BY nv.fecha_emision ASC, nv.folio ASC, pv.id_partida ASC
        """), {"anio": anio_sel}).fetchall()

        salidas_por_sem: dict[int, dict[tuple, dict]] = {}
        for sr in sal_rows:
            sid, f_em, cli, vend, fol, num_ord, est, prs, imp = sr
            f_txt = f_em.strftime("%d/%m/%Y") if f_em else "--"
            key = (f_em.isoformat() if f_em else "", cli, fol)
            grp_map = salidas_por_sem.setdefault(int(sid), {})
            if key not in grp_map:
                grp_map[key] = {
                    "fecha": f_txt, "cliente": cli, "vendedor": vend,
                    "nota": fol, "factura": "", "pares": 0, "monto": 0.0, "lotes": [],
                }
            grp = grp_map[key]
            grp["pares"] += int(prs or 0)
            grp["monto"] = round(grp["monto"] + float(imp or 0), 2)
            grp["lotes"].append({"lote": num_ord, "estilo": est, "pares": int(prs or 0), "monto": round(float(imp or 0), 2)})

        # Detalle de pagos recibidos por semana
        ing_rows = conn.execute(text("""
            SELECT pc.id_semana, pc.fecha_pago, c.nombre, COALESCE(nv.folio, pc.referencia), pc.cuenta_destino, pc.monto
            FROM pagos_cliente pc
            JOIN clientes c ON c.id_cliente = pc.id_cliente
            LEFT JOIN notas_venta nv ON nv.id_nota = pc.id_nota
            JOIN semanas_fabriles sf ON sf.id_semana = pc.id_semana
            WHERE sf.anio = :anio
            ORDER BY pc.fecha_pago ASC, pc.id_pago ASC
        """), {"anio": anio_sel}).fetchall()

        ingresos_por_sem: dict[int, list[dict]] = {}
        for ir in ing_rows:
            ingresos_por_sem.setdefault(int(ir[0]), []).append({
                "fecha": ir[1].strftime("%d/%m/%Y") if ir[1] else "—",
                "cliente": ir[2],
                "referencia": ir[3] or "—",
                "cuenta": ir[4] or "—",
                "monto": round(float(ir[5] or 0), 2),
            })

    semanas = []
    detalle_por_semana = {}
    for r in rows_sem:
        sid, snum, mnum, mnom, ji, mf, cerrada, n_sal, prs_sal, m_sal, dep, m_ent = r
        salio = round(float(m_sal or 0), 2)
        entro = round(float(m_ent or 0), 2)
        pares = int(prs_sal or 0)
        ev = _evaluar_semaforo(salio, entro)
        det_sal = list(salidas_por_sem.get(int(sid), {}).values())
        det_ing = ingresos_por_sem.get(int(sid), [])
        sem_obj = {
            "semana_num": int(snum),
            "semana_cod": f"S{snum}",
            "mes_num": int(mnum),
            "mes_nombre": mnom,
            "rango": _rango_jue_mie(ji, mf, bool(cerrada)),
            "pares": pares,
            "salio": salio,
            "salio_provisional": not bool(cerrada),
            "entro": entro,
            "depositos": int(dep or 0),
            "notas_salidas_count": len(det_sal),
            "pares_detalle": sum(x["pares"] for x in det_sal),
            "monto_detalle_sal": round(sum(x["monto"] for x in det_sal), 2),
            **ev,
        }
        semanas.append(sem_obj)
        detalle_por_semana[str(snum)] = {"resumen": sem_obj, "salidas": det_sal, "ingresos": det_ing}

    tot_sal = round(sum(s["salio"] for s in semanas), 2)
    tot_ent = round(sum(s["entro"] for s in semanas), 2)
    ev_glob = _evaluar_semaforo(tot_sal, tot_ent)

    meses_presentes = sorted({(s["mes_num"], s["mes_nombre"]) for s in semanas}, key=lambda x: x[0])
    resumen_mensual = []
    for mn, mnom in meses_presentes:
        sm = [s for s in semanas if s["mes_num"] == mn]
        ms = round(sum(s["salio"] for s in sm), 2)
        me = round(sum(s["entro"] for s in sm), 2)
        resumen_mensual.append({
            "mes_num": mn, "mes_nombre": mnom, "semanas_count": len(sm),
            "pares": sum(s["pares"] for s in sm), "salio": ms, "entro": me,
            **_evaluar_semaforo(ms, me),
        })

    return {
        "anio_actual": anio_sel,
        "anios_disponibles": anios_disp or [anio_sel],
        "tiene_ingresos": bool(ingresos_por_sem),
        "tiene_salidas": bool(salidas_por_sem),
        "semanas": semanas,
        "detalle_por_semana": detalle_por_semana,
        "resumen_mensual": resumen_mensual,
        "totales": {
            "salio": tot_sal, "entro": tot_ent, "diferencia": ev_glob["diferencia"],
            "pct": ev_glob["pct"], "pct_barra": ev_glob["pct_barra"],
            "color": ev_glob["color"], "barra_color": ev_glob["barra_color"],
            "badge_color": ev_glob["badge_color"], "estado": ev_glob["estado"],
            "pares": sum(s["pares"] for s in semanas),
            "depositos": sum(s["depositos"] for s in semanas),
            "semanas_totales": len(semanas),
            "semanas_cumplidas": sum(1 for s in semanas if s["categoria"] == "cumplida"),
            "semanas_parciales": sum(1 for s in semanas if s["categoria"] == "parcial"),
            "semanas_bajas": sum(1 for s in semanas if s["categoria"] == "baja"),
        },
        "disponible": bool(semanas),
    }
