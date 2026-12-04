"""
Servicio de Cartera de Clientes, Notas de Venta y Remisiones (100% SQL).

Consulta directamente las vistas normalizadas en PostgreSQL:
    vw_cartera_clientes -> vw_estado_cuenta_notas -> pagos_cliente -> partidas_venta
"""

from __future__ import annotations

import datetime
from typing import Any

from sqlalchemy import text
from database.connection import engine


def _dias_nota_texto(fecha_emision: datetime.date | None, fecha_pago: datetime.date | None, estatus: str, hoy: datetime.date) -> dict[str, str]:
    """Calcula etiquetas de Días Emitida y Días de Pago para la vista de estado de cuenta."""
    if not fecha_emision:
        return {"dias_emitida_texto": "--", "dias_emitida_nota": "", "dias_pago_texto": "--", "dias_pago_nota": ""}

    pendiente = estatus in ("PENDIENTE", "ABONO PARCIAL")
    if pendiente:
        dias_em = max(0, (hoy - fecha_emision).days)
        return {
            "dias_emitida_texto": f"{dias_em} días",
            "dias_emitida_nota": "Activa" if dias_em <= 30 else "Vencida (>30d)",
            "dias_pago_texto": "Pendiente",
            "dias_pago_nota": "",
        }
    if fecha_pago:
        dias_pg = max(0, (fecha_pago - fecha_emision).days)
        return {
            "dias_emitida_texto": f"{dias_pg} días",
            "dias_emitida_nota": "Liquidada",
            "dias_pago_texto": f"{dias_pg} días",
            "dias_pago_nota": "A tiempo" if dias_pg <= 30 else "Fuera de plazo",
        }
    return {"dias_emitida_texto": "0 días", "dias_emitida_nota": "Liquidada", "dias_pago_texto": "Contado", "dias_pago_nota": ""}


def obtener_cartera_integrada(conexion=None) -> dict[str, Any]:
    """Devuelve la cartera consolidada de clientes y sus notas calculadas en PostgreSQL."""
    hoy = datetime.date.today()
    close_conn = conexion is None
    conn = conexion if conexion is not None else engine.connect()
    try:
        cli_rows = conn.execute(text("""
            SELECT
                id_cliente, codigo_contable, nombre, ciudad, estado, direccion,
                codigo_postal, rfc, telefono, email, paqueteria, plazo_dias,
                id_vendedor, vendedor_codigo,
                total_notas, notas_pendientes, total_vendido, total_pagado,
                total_descuento, total_comision, saldo_pendiente,
                total_pedidos, total_pares
            FROM vw_cartera_clientes
            ORDER BY (saldo_pendiente > 0) DESC, total_vendido DESC, total_pares DESC, nombre ASC
        """)).fetchall()

        notas_rows = conn.execute(text("""
            SELECT
                id_nota, folio, id_cliente, fecha_emision, fecha_vencimiento,
                total_venta, total_pagado, ultima_fecha_pago, descuento_monto,
                comision_monto, saldo_pendiente, estatus_nota, observaciones, pares_total
            FROM vw_estado_cuenta_notas
            WHERE NOT cancelada
            ORDER BY fecha_emision DESC, folio DESC
        """)).fetchall()

        notas_por_cli: dict[int, list[dict[str, Any]]] = {}
        for nr in notas_rows:
            cid = int(nr[2])
            fe = nr[3]
            fv = nr[4]
            fp = nr[7]
            est = str(nr[11] or "PENDIENTE")
            saldo_v = float(nr[10] or 0)
            dias_info = _dias_nota_texto(fe, fp, est, hoy)
            notas_por_cli.setdefault(cid, []).append({
                "id_nota": int(nr[0]),
                "idventa": str(nr[1]),
                "idventa_db": str(nr[1]),
                "folio": str(nr[1]),
                "fecha_obj": fe,
                "fecha_str": fe.strftime("%d/%m/%Y") if fe else "--",
                "vencimiento_str": fv.strftime("%d/%m/%Y") if fv else "",
                "total": round(float(nr[5] or 0), 2),
                "pago": round(float(nr[6] or 0), 2),
                "fechapago_obj": fp,
                "fechapago_str": fp.strftime("%d/%m/%Y") if fp else "",
                "saldo": round(saldo_v, 2),
                "incluir_en_saldo": saldo_v > 0.05,
                "estatus": est,
                "observaciones": str(nr[12] or ""),
                "descuento_pct": round((float(nr[8] or 0) / float(nr[5])) * 100, 1) if float(nr[5] or 0) > 0 and float(nr[8] or 0) > 0 else 0.0,
                "descuento_monto": round(float(nr[8] or 0), 2),
                "comision": round(float(nr[9] or 0), 2),
                "fecha_comision_str": "",
                "cantidad": int(nr[13] or 0),
                **dias_info,
            })

        clientes = []
        for r in cli_rows:
            cid = int(r[0])
            vend = str(r[12] or "PA")
            clientes.append({
                "idcliente": cid,
                "idcliente_db": cid,
                "id_secuencia": cid,
                "codigo_serie": r[1],
                "vendedor": str(r[13] or ""),
                "vendedor_grupo": vend,
                "vendedores_filtro": vend,
                "nombre": r[2],
                "ubicacion": f"{r[3]}, {r[4]}",
                "ciudad": r[3],
                "estado": r[4],
                "direccion": r[5],
                "codigopostal": r[6],
                "rfc": r[7],
                "telefono": r[8],
                "email": r[9],
                "contacto": r[10],
                "plazo": int(r[11] or 30),
                "codigo": f"#{cid:02d} ({r[1]})",
                "total_notas": int(r[14] or 0),
                "notas_pendientes": int(r[15] or 0),
                "total_vendido": round(float(r[16] or 0), 2),
                "total_pagado": round(float(r[17] or 0), 2),
                "total_descuento": round(float(r[18] or 0), 2),
                "total_comision": round(float(r[19] or 0), 2),
                "saldo_pendiente": round(float(r[20] or 0), 2),
                "total_pedidos": int(r[21] or 0),
                "total_pares": int(r[22] or 0),
                "notas": notas_por_cli.get(cid, []),
                "en_cartera_bd": True,
            })

        # Pólizas recientes desde pagos_cliente
        pag_rows = conn.execute(text("""
            SELECT pc.fecha_pago, pc.monto, c.nombre, COALESCE(nv.folio, 'ANTICIPO'), pc.cuenta_destino
            FROM pagos_cliente pc
            JOIN clientes c ON c.id_cliente = pc.id_cliente
            LEFT JOIN notas_venta nv ON nv.id_nota = pc.id_nota
            ORDER BY pc.fecha_pago DESC, pc.id_pago DESC
            LIMIT 60
        """)).fetchall()
        polizas = [
            {
                "fecha_obj": pr[0],
                "fecha_str": pr[0].strftime("%d/%m/%Y") if pr[0] else "--",
                "monto": round(float(pr[1] or 0), 2),
                "aplica": round(float(pr[1] or 0), 2),
                "cliente": pr[2],
                "nota": pr[3],
                "cuenta": pr[4],
            }
            for pr in pag_rows
        ]

        tot_vend = round(sum(c["total_vendido"] for c in clientes), 2)
        tot_pag = round(sum(c["total_pagado"] for c in clientes), 2)
        tot_desc = round(sum(c["total_descuento"] for c in clientes), 2)
        tot_sal = round(sum(c["saldo_pendiente"] for c in clientes), 2)

        return {
            "clientes": clientes,
            "total_clientes": len(clientes),
            "total_pares_acumulados": sum(c["total_pares"] for c in clientes),
            "clientes_con_saldo": sum(1 for c in clientes if c["saldo_pendiente"] > 0.05),
            "resumen_general": {
                "ventas_2025": 0.0,
                "pagos_2025": 0.0,
                "total_vendido_cartera": tot_vend,
                "total_pagado_cartera": tot_pag,
                "total_descuentos_cartera": tot_desc,
                "saldo_pendiente_cartera": tot_sal,
                "fecha_corte": hoy.strftime("%d/%m/%Y"),
            },
            "ingresos_2026": {
                "polizas_recientes": polizas,
                "gastos_entregas": [],
                "total_ingresos": round(sum(p["monto"] for p in polizas), 2),
                "total_entregas": 0.0,
            },
        }
    finally:
        if close_conn:
            conn.close()
