"""
Módulo del Asistente Analítico IA (100% adaptado al esquema normalizado calzado_arbg).

Combina:
1. Barrera RBAC financiera para bloquear preguntas de saldos/cobranza al perfil Usuario.
2. Consultas analíticas deterministas locales (trabajadores, cartera, lotes atrasados,
   productos más vendidos y estado de planta) para funcionar sin depender de API keys externas.
3. Modo Text-to-SQL opcional con Gemini si se define GEMINI_API_KEY en el .env local.
"""

from __future__ import annotations

import datetime
import re
from decimal import Decimal
from typing import Any

from sqlalchemy import text
from config import GEMINI_API_KEY, GEMINI_MODEL
from database.connection import engine
from services import cartera_service, produccion_service

SCHEMA_CONTEXT = """
Esquema normalizado (PostgreSQL - calzado_arbg):
- departamentos(id_departamento, codigo, nombre, orden_operativo, es_etapa_troncal, meta_semanal_pares)
- trabajadores(id_trabajador, nombre, nombre_corto, slug, id_departamento_principal, puesto, fraccion_default, estatus)
- productos(id_producto, codigo_estilo, nombre_modelo, piel, color_piel, suela, horma, bordado, id_talla, precio_lista)
- clientes(id_cliente, codigo_contable, id_vendedor, nombre, ciudad, estado, plazo_dias)
- pedidos(id_pedido, folio, su_pedido, id_cliente, fecha_pedido, fecha_entrega_pactada)
- lotes_produccion(id_lote, num_orden, id_pedido, id_producto, programa, lote_num, cantidad_pares, id_departamento_actual, estatus, fecha_orden, fecha_actualizacion)
- lote_tallas(id_lote, punto, pares)
- avances_lote(id_lote, id_departamento, fecha_entrada, fecha_salida, dias_en_depto)
- produccion_diaria(id_registro, fecha, id_semana, id_departamento, id_trabajador, fraccion, pares)
- vw_estado_cuenta_notas(folio, id_cliente, fecha_emision, total_venta, total_pagado, descuento_monto, saldo_pendiente, estatus_nota)
- vw_cartera_clientes(id_cliente, codigo_contable, nombre, ciudad, estado, total_vendido, total_pagado, saldo_pendiente, total_pedidos, total_pares)
- vw_comparacion_semanal(anio, semana_num, semana_cod, mes_nombre, pares_salidos, monto_salio, depositos, monto_entro, diferencia)
"""

PALABRAS_RESTRINGIDAS_COBRANZA = (
    "saldo", "saldos", "debe", "deben", "deuda", "deudas", "cobrar", "cobranza",
    "pagado", "pagos", "pago", "abono", "abonos", "ingreso", "ingresos", "dinero",
    "pesos", "monto", "montos", "factura", "facturas", "estado de cuenta",
    "cartera", "descuento", "comision", "credito", "crédito", "adeudo", "precio", "cobro",
)


def _es_pregunta_cobranza(texto: str) -> bool:
    t = texto.lower().strip()
    if "$" in t:
        return True
    return any(re.search(rf"\b{re.escape(kw)}\b", t) for kw in PALABRAS_RESTRINGIDAS_COBRANZA)


def _es_sql_seguro(sql: str) -> bool:
    up = sql.upper().strip()
    if not (up.startswith("SELECT") or up.startswith("WITH")):
        return False
    prohibidas = ("INSERT ", "UPDATE ", "DELETE ", "DROP ", "ALTER ", "TRUNCATE ", "CREATE ", "GRANT ", "EXEC ", ";", "--")
    return not any(p in up for p in prohibidas)


def _serializar(val: Any) -> Any:
    if val is None:
        return ""
    if isinstance(val, (datetime.date, datetime.datetime)):
        return val.strftime("%d/%m/%Y")
    if isinstance(val, Decimal):
        return float(val)
    return str(val)


def procesar_consulta_ia(pregunta: str, restringir_cobranza: bool = False) -> dict[str, Any]:
    preg = (pregunta or "").strip()
    if not preg:
        return {"exito": False, "pregunta": "", "respuesta": "Por favor ingresa una pregunta analítica.", "sql": "", "columnas": [], "filas": []}

    p_low = preg.lower()
    if restringir_cobranza and _es_pregunta_cobranza(p_low):
        return {
            "exito": False, "pregunta": preg,
            "respuesta": "Acceso restringido: tu perfil no cuenta con permisos para consultar saldos, cobranza ni montos financieros.",
            "sql": "", "columnas": [], "filas": [],
        }

    # 1. Consultas deterministas locales (operan 100% sin API externa)
    if any(k in p_low for k in ("trabajador", "operador", "personal", "produccion")):
        trabs = produccion_service.obtener_resumen_trabajadores()["trabajadores"]
        filas = [{"Trabajador": t["nombre"], "Departamentos": t["deptos_str"], "Pares": t["total_pares"], "Prom/Día": t["promedio_diario"]} for t in trabs[:12]]
        return {
            "exito": True, "pregunta": preg,
            "respuesta": f"Hay {len(trabs)} operadores activos en planta ordenados por secuencia operativa. El departamento líder en volumen se consulta en /trabajadores.",
            "sql": "", "columnas": ["Trabajador", "Departamentos", "Pares", "Prom/Día"], "filas": filas,
        }

    if any(k in p_low for k in ("saldo", "debe", "cobrar", "cobranza", "cliente", "cartera")):
        with engine.connect() as conn:
            cartera = cartera_service.obtener_cartera_integrada(conn)
        res = cartera["resumen_general"]
        con_sal = sorted([c for c in cartera["clientes"] if c["saldo_pendiente"] > 0], key=lambda x: -x["saldo_pendiente"])
        filas = [{"Cliente": c["nombre"], "Ciudad": f"{c['ciudad']}, {c['estado']}", "Pend.": c["notas_pendientes"], "Saldo": f"${c['saldo_pendiente']:,.2f}"} for c in con_sal[:15]]
        return {
            "exito": True, "pregunta": preg,
            "respuesta": f"Existen {len(con_sal)} clientes con saldo pendiente de {cartera['total_clientes']} activos. Saldo total por cobrar: ${res['saldo_pendiente_cartera']:,.2f}.",
            "sql": "", "columnas": ["Cliente", "Ciudad", "Pend.", "Saldo"], "filas": filas,
        }

    if any(k in p_low for k in ("atrasad", "retras", "lote", "cuello", "etapa", "planta")):
        with engine.connect() as conn:
            rows = conn.execute(text("""
                SELECT l.num_orden, c.nombre, pr.codigo_estilo, d.codigo, l.cantidad_pares, p.fecha_entrega_pactada
                FROM lotes_produccion l
                JOIN pedidos p ON p.id_pedido = l.id_pedido
                JOIN clientes c ON c.id_cliente = p.id_cliente
                JOIN productos pr ON pr.id_producto = l.id_producto
                LEFT JOIN departamentos d ON d.id_departamento = l.id_departamento_actual
                WHERE l.estatus = 'EN_PROCESO'
                ORDER BY p.fecha_entrega_pactada ASC
                LIMIT 15
            """)).fetchall()
        filas = [{"Orden": r[0], "Cliente": r[1], "Estilo": r[2], "Etapa": r[3] or "PEDIDO", "Pares": r[4], "Entrega": _serializar(r[5])} for r in rows]
        return {
            "exito": True, "pregunta": preg,
            "respuesta": f"Se muestran los {len(filas)} lotes activos en planta con fecha de entrega más próxima o vencida.",
            "sql": "", "columnas": ["Orden", "Cliente", "Estilo", "Etapa", "Pares", "Entrega"], "filas": filas,
        }

    if any(k in p_low for k in ("vendid", "producto", "estilo", "piel", "bota", "modelo")):
        with engine.connect() as conn:
            rows = conn.execute(text("""
                SELECT pr.codigo_estilo, pr.nombre_modelo, pr.piel, SUM(l.cantidad_pares) AS pares
                FROM lotes_produccion l
                JOIN productos pr ON pr.id_producto = l.id_producto
                WHERE l.estatus != 'CANCELADO'
                GROUP BY pr.codigo_estilo, pr.nombre_modelo, pr.piel
                ORDER BY pares DESC
                LIMIT 10
            """)).fetchall()
        filas = [{"Código": r[0], "Modelo": r[1], "Piel": r[2], "Pares": int(r[3] or 0)} for r in rows]
        top_txt = f"{filas[0]['Código']} ({filas[0]['Pares']} pares)" if filas else "sin datos"
        return {
            "exito": True, "pregunta": preg,
            "respuesta": f"Top de estilos más solicitados en planta; lidera {top_txt}.",
            "sql": "", "columnas": ["Código", "Modelo", "Piel", "Pares"], "filas": filas,
        }

    # 2. Gemini opcional si GEMINI_API_KEY fue configurada en el .env del usuario
    if GEMINI_API_KEY:
        try:
            from google import genai
            client = genai.Client(api_key=GEMINI_API_KEY)
            prompt = f"{SCHEMA_CONTEXT}\nGenera únicamente una consulta SELECT PostgreSQL de solo lectura para: {preg}"
            resp = client.models.generate_content(model=GEMINI_MODEL, contents=prompt)
            sql = re.sub(r"^```(?:sql)?|```$", "", (resp.text or "").strip(), flags=re.I).strip().rstrip(";")
            if _es_sql_seguro(sql) and not (restringir_cobranza and any(k in sql.upper() for k in ("VENTA", "PAGO", "SALDO", "CARTERA"))):
                with engine.connect() as conn:
                    res = conn.execute(text(sql))
                    cols = list(res.keys())
                    filas = [{c: _serializar(v) for c, v in zip(cols, row)} for row in res.fetchmany(50)]
                return {"exito": True, "pregunta": preg, "respuesta": f"Se encontraron {len(filas)} registros para tu consulta.", "sql": "", "columnas": cols, "filas": filas}
        except Exception:
            pass

    return {
        "exito": True, "pregunta": preg,
        "respuesta": "Motor analítico SQL local activo. Puedes consultar sobre: lotes atrasados, producción de trabajadores, saldos de clientes o estilos más vendidos.",
        "sql": "", "columnas": [], "filas": [],
    }
