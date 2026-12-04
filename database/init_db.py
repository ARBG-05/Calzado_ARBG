# -*- coding: utf-8 -*-
"""
Script de inicialización y carga de datos de Calzado ARBG.
Ejecuta la migración 001_esquema_normalizado.sql sobre la BD calzado_arbg
y genera el catálogo de pedidos, lotes, tallas en 1FN, avances, producción diaria
y notas de venta/cobranza deterministas.
"""

from __future__ import annotations

import datetime
import hashlib
import os
import random
import secrets
import sys

from sqlalchemy import create_engine, text

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, PROJECT_ROOT)
from config import DATABASE_URL  # noqa: E402


def hash_password(password: str, salt: str | None = None) -> str:
    """Genera un hash PBKDF2-SHA256 con sal aleatoria."""
    salt_val = salt or secrets.token_hex(8)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt_val.encode("utf-8"), 100_000)
    return f"pbkdf2_sha256${salt_val}${dk.hex()}"


def asegurar_base_datos():
    """Crea la base calzado_arbg si aún no existe en el servidor PostgreSQL local."""
    base_url, db_name = DATABASE_URL.rsplit("/", 1)
    db_clean = db_name.split("?")[0]
    admin_eng = create_engine(f"{base_url}/postgres", isolation_level="AUTOCOMMIT")
    with admin_eng.connect() as conn:
        exists = conn.execute(
            text("SELECT 1 FROM pg_database WHERE datname = :n"), {"n": db_clean}
        ).fetchone()
        if not exists:
            conn.execute(text(f'CREATE DATABASE "{db_clean}"'))
            print(f"Base de datos '{db_clean}' creada.")
    admin_eng.dispose()


def aplicar_migracion(engine):
    """Ejecuta el script DDL 001_esquema_normalizado.sql en una transacción."""
    ddl_path = os.path.join(PROJECT_ROOT, "database", "migrations", "001_esquema_normalizado.sql")
    with open(ddl_path, "r", encoding="utf-8") as f:
        ddl_sql = f.read()
    with engine.begin() as conn:
        conn.exec_driver_sql(ddl_sql)
    print("Esquema normalizado (001_esquema_normalizado.sql) aplicado.")


def poblar_datos_iniciales(engine):
    """Puebla datos iniciales deterministas (semilla 2026) para Calzado ARBG."""
    rng = random.Random(2026)
    hoy = datetime.date.today()

    with engine.begin() as conn:
        # 1. Usuarios iniciales del sistema
        usuarios = [
            ("Admin Superior", "Dirección General (Admin Superior)", hash_password("arbg_dir_2026", "saltsup1"), "admin_superior", True, True),
            ("Admin", "Administración (Admin)", hash_password("arbg_adm_2026", "saltadm1"), "admin", True, False),
            ("Usuario", "Operación Planta (Usuario)", hash_password("arbg_op_2026", "saltusr1"), "usuario", False, False),
        ]
        for u, nom, ph, rol, ea, eas in usuarios:
            conn.execute(text("""
                INSERT INTO usuarios_sistema (username, nombre_completo, password_hash, rol, es_admin, es_admin_superior)
                VALUES (:u, :nom, :ph, :rol, :ea, :eas)
            """), {"u": u, "nom": nom, "ph": ph, "rol": rol, "ea": ea, "eas": eas})

        # 2. Departamentos ordenados operativamente
        deptos = [
            (10, "CORTE", "Corte", 1, False, True, True, 1000),
            (20, "PRELIMINARES", "Preliminares", 2, False, True, False, 1000),
            (30, "BORDADO", "Bordado", 3, False, True, False, 1000),
            (40, "PESPUNTE", "Pespunte", 4, True, True, True, 1000),
            (50, "JARETA", "Jareta", 5, True, True, False, 1000),
            (60, "MONTADO", "Montado", 6, True, True, False, 1000),
            (70, "PREACABADO", "Preacabado", 7, False, True, False, 1000),
            (80, "ADORNO", "Adorno", 8, True, True, True, 1000),
            (90, "TERMINADO", "Terminado", 9, False, False, False, 1000),
        ]
        for row in deptos:
            conn.execute(text("""
                INSERT INTO departamentos (id_departamento, codigo, nombre, orden_operativo, es_etapa_troncal, avance_unidad, imprime_etiquetas, meta_semanal_pares)
                VALUES (:id, :cod, :nom, :ord, :tr, :au, :ie, :meta)
            """), {"id": row[0], "cod": row[1], "nom": row[2], "ord": row[3], "tr": row[4], "au": row[5], "ie": row[6], "meta": row[7]})

        # 3. Trabajadores ligados a departamentos
        trabajadores = [
            ("MARTÍN SALAZAR", "M. SALAZAR", 10, "Cortador Piel", None, "DESTAJO", 0),
            ("RICARDO MENDOZA", "R. MENDOZA", 10, "Cortador Forro", None, "DESTAJO", 0),
            ("SOFÍA NAVARRO", "S. NAVARRO", 10, "Auxiliar Corte", None, "SUELDO", 2400),
            ("LETICIA ROBLES", "L. ROBLES", 20, "Rebajado y Rayado", None, "DESTAJO", 0),
            ("OSCAR DELGADO", "O. DELGADO", 20, "Foleado y Straps", None, "DESTAJO", 0),
            ("VALERIA CAMPOS", "V. CAMPOS", 20, "Preliminares", None, "DESTAJO", 0),
            ("HECTOR FUENTES", "H. FUENTES", 30, "Bordador Completo", None, "DESTAJO", 0),
            ("PATRICIA MEDINA", "P. MEDINA", 30, "Bordado de Tubo", None, "DESTAJO", 0),
            ("CÉSAR VALDEZ (A)", "C. VALDEZ A", 40, "Encargado Pespunte", "A", "DESTAJO", 0),
            ("CÉSAR VALDEZ (B)", "C. VALDEZ B", 40, "Pespunte Tubo", "B", "DESTAJO", 0),
            ("ELENA SOTO (A)", "E. SOTO A", 40, "Pespunte Chinela", "A", "DESTAJO", 0),
            ("ELENA SOTO (C)", "E. SOTO C", 40, "Pespunte Remate", "C", "DESTAJO", 0),
            ("FERNANDO RÍOS (A)", "F. RÍOS A", 50, "Jareta Principal", "A", "DESTAJO", 0),
            ("FERNANDO RÍOS (B)", "F. RÍOS B", 50, "Compuesta", "B", "DESTAJO", 0),
            ("GABRIEL LUNA (C)", "G. LUNA C", 50, "Jareta Auxiliar", "C", "DESTAJO", 0),
            ("ARTURO MEJÍA", "A. MEJÍA", 60, "Montador Puntas", None, "DESTAJO", 0),
            ("MIGUEL PAREDES", "M. PAREDES", 60, "Montador Talón", None, "DESTAJO", 0),
            ("JORGE VILLALOBOS", "J. VILLALOBOS", 60, "Asentador Horma", None, "DESTAJO", 0),
            ("RAÚL SERRANO", "R. SERRANO", 70, "Pegado y Prensa", None, "DESTAJO", 0),
            ("CARLOS IBÁÑEZ", "C. IBÁÑEZ", 70, "Costura de Suela", None, "DESTAJO", 0),
            ("LAURA MONTES", "L. MONTES", 80, "Acabado y Brillo", None, "DESTAJO", 0),
            ("DIANA CARRILLO", "D. CARRILLO", 80, "Calidad y Adorno", None, "SUELDO", 2600),
            ("SERGIO JUÁREZ", "S. JUÁREZ", 80, "Empaque y Etiquetado", None, "SUELDO", 2350),
            ("NANCY AGUILAR", "N. AGUILAR", 90, "Almacén de Salida", None, "SUELDO", 2500),
        ]
        trab_ids = []
        for idx, (nom, nc, dep, pue, fr, tp, sue) in enumerate(trabajadores):
            slug = nom.lower().replace(" ", "_").replace("(", "").replace(")", "").replace("á", "a").replace("é", "e").replace("í", "i").replace("ó", "o").replace("ú", "u")
            f_ing = datetime.date(2026, 1, 5) + datetime.timedelta(days=rng.randint(0, 60))
            tid = conn.execute(text("""
                INSERT INTO trabajadores (nombre, nombre_corto, slug, id_departamento_principal, puesto, fraccion_default, tipo_pago, sueldo, fecha_ingreso, estatus)
                VALUES (:nom, :nc, :slug, :dep, :pue, :fr, :tp, :sue, :fi, 'A')
                RETURNING id_trabajador
            """), {"nom": nom, "nc": nc, "slug": slug, "dep": dep, "pue": pue, "fr": fr, "tp": tp, "sue": sue, "fi": f_ing}).scalar()
            trab_ids.append((tid, dep, fr))

        # 4. Tallas y Productos (normalizados sin c1..c10)
        tallas_data = [
            ("CABALLERO 25-30", 25.0, 11, True, "BOTA"),
            ("DAMA 22-27", 22.0, 11, True, "BOTA"),
            ("JUVENIL 21-25", 21.0, 9, True, "BOTÍN"),
        ]
        talla_ids = {}
        for desc, pi, npu, mp, tip in tallas_data:
            tid = conn.execute(text("""
                INSERT INTO tallas (descripcion, punto_inicial, num_puntos, medios_puntos, tipo)
                VALUES (:d, :pi, :np, :mp, :t) RETURNING id_talla
            """), {"d": desc, "pi": pi, "np": npu, "mp": mp, "t": tip}).scalar()
            talla_ids[desc] = (tid, pi, npu, mp)

        productos = [
            ("AR-101", "AR101", "VAQUERO NORTE", "NOBUCK", "CANELA", "PIEL", "CAFE", "CUERO", "RODEO", "B-A101", "CABALLERO 25-30", 620.0, 590.0),
            ("AR-102", "AR102", "CUMBRE REAL", "CRAZY", "TAN", "FRESNO", "MIEL", "BULL", "DENVER", "B-A104", "CABALLERO 25-30", 645.0, 615.0),
            ("AR-103", "AR103", "BARRANCA PRO", "GRASO", "NEGRO", "PIEL", "NEGRO", "TRACCIÓN", "BULL", "B-A108", "CABALLERO 25-30", 680.0, 650.0),
            ("AR-104", "AR104", "DESIERTO", "NOBUCK", "ARENA", "PIEL", "BEIGE", "MOKA", "RODEO", "LISO / SIN BORDADO", "CABALLERO 25-30", 590.0, 560.0),
            ("AR-105", "AR105", "MESETA RODEO", "FLOR ENTERA", "CHOCOLATE", "FRESNO", "CAFE", "CUERO", "DENVER", "B-A112", "CABALLERO 25-30", 710.0, 680.0),
            ("AR-106", "AR106", "CENTAURO", "CRAZY", "COGNAC", "PIEL", "CAFE", "WESLY", "RODEO", "B-A105", "CABALLERO 25-30", 660.0, 630.0),
            ("AR-107", "AR107", "VALLE VERDE", "NOBUCK", "TABACO", "PIEL", "CAFE", "BULL", "BULL", "B-A115", "DAMA 22-27", 575.0, 550.0),
            ("AR-108", "AR108", "AURORA BOREAL", "CHAROL", "VINO", "PIEL", "VINO", "CUERO", "ESTILIZADA", "B-A201", "DAMA 22-27", 610.0, 580.0),
            ("AR-109", "AR109", "MONTAÑA AZUL", "GAMUZA", "AZUL MARINO", "PIEL", "MARINO", "MOKA", "RODEO", "B-A204", "DAMA 22-27", 585.0, 560.0),
            ("AR-110", "AR110", "SENDERISMO", "GRASO", "CAFE", "SINTÉTICO", "CAFE", "HULE RUGGED", "WORK", "LISO / SIN BORDADO", "CABALLERO 25-30", 540.0, 515.0),
            ("AR-111", "AR111", "CAÑÓN REAL", "FLOR ENTERA", "NEGRO", "PIEL", "NEGRO", "CUERO", "DENVER", "B-A101", "CABALLERO 25-30", 695.0, 665.0),
            ("AR-112", "AR112", "POTRERO JR", "CRAZY", "MIEL", "PIEL", "MIEL", "MOKA", "INFANTIL", "B-A301", "JUVENIL 21-25", 470.0, 445.0),
            ("AR-113", "AR113", "ALTIPLANO", "NOBUCK", "CHOCOLATE", "FRESNO", "CAFE", "WESLY", "RODEO", "B-A104", "CABALLERO 25-30", 635.0, 605.0),
            ("AR-114", "AR114", "BRISA SUR", "GAMUZA", "ROSA PALO", "PIEL", "BEIGE", "MOKA", "ESTILIZADA", "B-A208", "DAMA 22-27", 565.0, 540.0),
            ("AR-115", "AR115", "RÍO BRAVO", "GRASO", "MIEL", "PIEL", "MIEL", "BULL", "BULL", "B-A108", "CABALLERO 25-30", 655.0, 625.0),
            ("AR-116", "AR116", "CUMBRE DAMA", "CRAZY", "CANELA", "PIEL", "CANELA", "CUERO", "ESTILIZADA", "B-A201", "DAMA 22-27", 595.0, 570.0),
            ("AR-117", "AR117", "HORIZONTE", "FLOR ENTERA", "TAN", "FRESNO", "TAN", "CUERO", "DENVER", "B-A112", "CABALLERO 25-30", 725.0, 690.0),
            ("AR-118", "AR118", "CAMPAMENTO", "NOBUCK", "GRIS", "PIEL", "GRIS", "MOKA", "INFANTIL", "LISO / SIN BORDADO", "JUVENIL 21-25", 455.0, 430.0),
        ]
        prod_info = []
        for p in productos:
            tid_t = talla_ids[p[10]][0]
            conn.execute(text("""
                INSERT INTO productos (id_producto, codigo_estilo, nombre_modelo, piel, color_piel, tubo, color_tubo, suela, horma, bordado, id_talla, precio_lista, precio_anterior)
                VALUES (:id, :cod, :nom, :piel, :cp, :tubo, :ct, :sue, :hor, :bor, :it, :pl, :pa)
            """), {"id": p[0], "cod": p[1], "nom": p[2], "piel": p[3], "cp": p[4], "tubo": p[5], "ct": p[6], "sue": p[7], "hor": p[8], "bor": p[9], "it": tid_t, "pl": p[11], "pa": p[12]})
            prod_info.append((p[0], tid_t, p[10], p[11]))

        # 5. Vendedores y Clientes
        vendedores = [
            ("PA", "C", "Zona Centro / Bajío"),
            ("PB", "S", "Zona Norte / Pacífico"),
            ("PC", "G", "Zona Occidente / Sureste"),
        ]
        for vid, cexc, vnom in vendedores:
            conn.execute(text("INSERT INTO vendedores (id_vendedor, codigo_serie, nombre) VALUES (:id, :ce, :nom)"),
                         {"id": vid, "ce": cexc, "nom": vnom})

        clientes = [
            ("112-01-001", "PA", "ZAPATERÍA EL ROBLE S.A.", "Av. Hidalgo 412", "León", "Guanajuato", "37000", "ZER200112AA1", "477-000-0101", "compras@elroble.mx", "Castores", 30),
            ("112-01-002", "PA", "CALZADO DEL CENTRO", "Calle Reforma 88", "Aguascalientes", "Aguascalientes", "20000", "CDC190503BB2", "449-000-0102", "ventas@calzadocentro.mx", "Tresguerras", 30),
            ("112-01-003", "PA", "BOTAS LA PRADERA", "Blvd. Juárez 215", "Querétaro", "Querétaro", "76000", "BLP210815CC3", "442-000-0103", "pedidos@lapradera.mx", "Paquetexpress", 21),
            ("112-01-004", "PA", "COMERCIALIZADORA BAJÍO", "Calle Morelos 501", "Irapuato", "Guanajuato", "36500", "CBA180320DD4", "462-000-0104", "contacto@bajio.mx", "Envío Directo", 15),
            ("112-01-005", "PA", "TIENDAS VAQUERAS DEL SUR", "Av. Madero 330", "Morelia", "Michoacán", "58000", "TVS220401EE5", "443-000-0105", "ordenes@vaquerassur.mx", "Castores", 30),
            ("112-02-006", "PB", "DISTRIBUIDORA NORTEÑA", "Av. Universidad 910", "Monterrey", "Nuevo León", "64000", "DNO170910FF6", "810-000-0106", "pagos@nortena.mx", "Tresguerras", 30),
            ("112-02-007", "PB", "RANCHO GRANDE BOOTS", "Calz. Colón 140", "Torreón", "Coahuila", "27000", "RGB201122GG7", "871-000-0107", "compras@ranchogrande.mx", "Paquetexpress", 45),
            ("112-02-008", "PB", "BOUTIQUE VAQUERA SONORA", "Blvd. Kino 720", "Hermosillo", "Sonora", "83000", "BVS230214HH8", "662-000-0108", "admin@vaquerasonora.mx", "Estafeta", 30),
            ("112-02-009", "PB", "CALZADO FRONTERA", "Av. Tecnológico 1200", "Chihuahua", "Chihuahua", "31000", "CFR191005II9", "614-000-0109", "pedidos@frontera.mx", "Castores", 30),
            ("112-02-010", "PB", "TALABARTERÍA DEL PACIFICO", "Calle Ángel Flores 64", "Culiacán", "Sinaloa", "80000", "TDP210618JJ0", "667-000-0110", "caja@pacifico.mx", "Paquetexpress", 30),
            ("112-02-011", "PB", "EXPORTADORA BRAVO S.A.", "Av. Paseo Triunfo 310", "Cd. Juárez", "Chihuahua", "32300", "EBD220709KK1", "656-000-0111", "import@exportadorabravo.mx", "Envío Directo", 45),
            ("112-03-012", "PC", "ZAPATERÍA JALISCO MODA", "Av. Vallarta 1540", "Guadalajara", "Jalisco", "44100", "ZJM181201LL2", "330-000-0112", "compras@jaliscomoda.mx", "Tresguerras", 30),
            ("112-03-013", "PC", "ALMACÉN LOS ALTOS", "Calle Hidalgo 92", "Tepatitlán", "Jalisco", "47600", "ALA200819MM3", "378-000-0113", "ventas@losaltos.mx", "Envío Directo", 15),
            ("112-03-014", "PC", "BOTINERÍA SAN LUIS", "Av. Carranza 640", "San Luis Potosí", "San Luis Potosí", "78000", "BSL210412NN4", "444-000-0114", "tienda@sanluis.mx", "Castores", 30),
            ("112-03-015", "PC", "GRUPO CALZAMEX S.A.", "Av. Juárez 204", "Puebla", "Puebla", "72000", "GCD190328OO5", "222-000-0115", "cuentas@calzamex.mx", "Tresguerras", 30),
            ("112-03-016", "PC", "ESTABLO Y CAMPO S.A.", "Calle 60 #480", "Mérida", "Yucatán", "97000", "ECS240110PP6", "999-000-0116", "gerencia@establocampo.mx", "Paquetexpress", 30),
        ]
        cli_ids = []
        for cc, iv, nom, dir_, ciu, est, cp, rfc, tel, em, paq, plz in clientes:
            cid = conn.execute(text("""
                INSERT INTO clientes (codigo_contable, id_vendedor, nombre, direccion, ciudad, estado, codigo_postal, rfc, telefono, email, paqueteria, plazo_dias, fecha_registro)
                VALUES (:cc, :iv, :nom, :dir, :ciu, :est, :cp, :rfc, :tel, :em, :paq, :plz, '2026-01-02')
                RETURNING id_cliente
            """), {"cc": cc, "iv": iv, "nom": nom, "dir": dir_, "ciu": ciu, "est": est, "cp": cp, "rfc": rfc, "tel": tel, "em": em, "paq": paq, "plz": plz}).scalar()
            cli_ids.append((cid, iv, plz))

        # 6. Semanas fabriles 2026 (Jueves -> Miércoles, cubriendo hasta fecha actual)
        meses_es = {
            1: "ENERO", 2: "FEBRERO", 3: "MARZO", 4: "ABRIL", 5: "MAYO", 6: "JUNIO",
            7: "JULIO", 8: "AGOSTO", 9: "SEPTIEMBRE", 10: "OCTUBRE", 11: "NOVIEMBRE", 12: "DICIEMBRE"
        }
        meses_cap = {k: v.capitalize() for k, v in meses_es.items()}
        semanas_meta = []
        jue_ini = datetime.date(2026, 1, 8)
        num_sem = 1
        while jue_ini <= hoy:
            mie_fin = jue_ini + datetime.timedelta(days=6)
            cerrada = mie_fin < hoy
            m_n = mie_fin.month
            sid = conn.execute(text("""
                INSERT INTO semanas_fabriles (anio, semana_num, semana_cod, mes_num, mes_nombre, fecha_inicio_jue, fecha_fin_mie, meta_semanal_pares, cerrada)
                VALUES (:an, :sn, :sc, :mn, :mnom, :ji, :mf, 1000, :cer)
                RETURNING id_semana
            """), {
                "an": 2026, "sn": num_sem, "sc": f"SEMANA {num_sem}",
                "mn": m_n, "mnom": meses_cap[m_n],
                "ji": jue_ini, "mf": mie_fin, "cer": cerrada
            }).scalar()
            semanas_meta.append((sid, num_sem, jue_ini, mie_fin, cerrada))
            jue_ini += datetime.timedelta(days=7)
            num_sem += 1

        # 7. Producción diaria atómica (~135 pares/día por etapa, JARETA ~122 p/día cuello realista)
        trab_por_dep = {}
        for tid, dep, fr in trab_ids:
            trab_por_dep.setdefault(dep, []).append((tid, fr))

        # Llenar los últimos 16 semanas completas + semana en curso con días hábiles L-V
        for sid, snum, ji, mf, cerrada in semanas_meta[-18:]:
            for off in range(7):
                f_dia = ji + datetime.timedelta(days=off)
                if f_dia > hoy or f_dia.weekday() >= 5:
                    continue
                for dep in [10, 20, 30, 40, 50, 60, 70, 80]:
                    ops = trab_por_dep.get(dep, [])
                    if not ops:
                        continue
                    # Objetivo diario por departamento
                    target_dia = {
                        10: rng.randint(130, 175),
                        20: rng.randint(155, 210),
                        30: rng.randint(60, 105),
                        40: rng.randint(115, 160),
                        50: rng.randint(95, 145),   # Jareta levemente menor -> cuello realista
                        60: rng.randint(115, 160),
                        70: rng.randint(120, 165),
                        80: rng.randint(115, 160),
                    }[dep]
                    restante = target_dia
                    for i_op, (tid, fr) in enumerate(ops):
                        if i_op == len(ops) - 1:
                            p_op = max(8, restante)
                        else:
                            p_op = max(8, int(round(target_dia / len(ops) * rng.uniform(0.8, 1.2))))
                            restante -= p_op
                        conn.execute(text("""
                            INSERT INTO produccion_diaria (fecha, id_semana, id_departamento, id_trabajador, fraccion, pares)
                            VALUES (:f, :sid, :dep, :tid, :fr, :prs)
                        """), {"f": f_dia, "sid": sid, "dep": dep, "tid": tid, "fr": fr, "prs": p_op})

        # 8. Pedidos, lotes, lote_tallas (1FN) y avances_lote
        def _construir_curva_tallas(total_p: int, pi: float, npu: int, mp: bool) -> list[tuple[str, int]]:
            paso = 0.5 if mp else 1.0
            puntos = [f"{pi + i * paso:g}" for i in range(npu)]
            pesos = [math_weight(i, npu) for i in range(npu)]
            suma_w = sum(pesos)
            asig = [max(0, int(round(total_p * w / suma_w))) for w in pesos]
            diff = total_p - sum(asig)
            mid = npu // 2
            asig[mid] = max(1, asig[mid] + diff)
            return [(pt, c) for pt, c in zip(puntos, asig) if c > 0]

        def math_weight(i, n):
            centro = (n - 1) / 2.0
            return max(0.25, 1.4 - abs(i - centro) / max(1.0, centro))

        lote_records = []  # (id_lote, num_orden, id_cliente, id_vendedor, id_prod, precio, cant, estatus, fecha_act)
        seq_prog = 26010
        lote_seq = 1
        num_orden_seq = 261001

        for p_idx in range(1, 52):
            cid, iv, _ = cli_ids[(p_idx - 1) % len(cli_ids)]
            # Repartir pedidos en las últimas semanas hasta hoy
            dias_atras = max(2, 125 - p_idx * 2 + rng.randint(-3, 4))
            f_ped = hoy - datetime.timedelta(days=dias_atras)
            f_ent = f_ped + datetime.timedelta(days=rng.choice([28, 35, 42, 49]))
            folio_ped = f"PED-{2026}-{p_idx:03d}"
            su_ped = f"OC-{1000 + p_idx}"
            id_ped = conn.execute(text("""
                INSERT INTO pedidos (folio, su_pedido, id_cliente, fecha_pedido, fecha_entrega_pactada, observaciones)
                VALUES (:fol, :sp, :cid, :fp, :fe, :obs)
                RETURNING id_pedido
            """), {"fol": folio_ped, "sp": su_ped, "cid": cid, "fp": f_ped, "fe": f_ent, "obs": "Pedido estándar de temporada 2026"}).scalar()

            n_lotes_ped = 2 if p_idx % 3 != 0 else 3
            for _ in range(n_lotes_ped):
                prod_id, id_talla, talla_desc, precio_l = rng.choice(prod_info)
                _, pi, npu, mp = talla_ids[talla_desc]
                cant = rng.choice([12, 18, 24, 30, 36, 48])

                # Decidir estatus realista según antigüedad del pedido
                if p_idx <= 16:
                    estatus = "FACTURADO" if p_idx <= 12 else "TERMINADO"
                    dep_actual = 90
                    f_ord = f_ped + datetime.timedelta(days=2)
                    f_act = min(hoy - datetime.timedelta(days=1), f_ord + datetime.timedelta(days=rng.randint(25, 48)))
                    prog_str = str(seq_prog + (p_idx // 2))
                    lote_n = lote_seq
                elif p_idx <= 43:
                    estatus = "EN_PROCESO"
                    # Cargar más lotes en Jareta (50) para simular cuello realista
                    dep_actual = rng.choices([10, 20, 30, 40, 50, 60, 70, 80], weights=[12, 12, 6, 12, 30, 12, 8, 8], k=1)[0]
                    f_ord = min(hoy - datetime.timedelta(days=1), f_ped + datetime.timedelta(days=3))
                    f_act = min(hoy, f_ord + datetime.timedelta(days=rng.randint(2, 18)))
                    if (hoy - f_act).days > 4 and dep_actual == 50:
                        f_act = hoy - datetime.timedelta(days=rng.randint(3, 6))
                    prog_str = str(seq_prog + 10 + (p_idx // 2))
                    lote_n = lote_seq
                else:
                    estatus = "PEDIDO"
                    dep_actual = None
                    f_ord = None
                    f_act = f_ped
                    prog_str = ""
                    lote_n = 0

                num_ord = f"AR{num_orden_seq}"
                num_orden_seq += 1
                lote_seq = 1 if lote_seq >= 8 else (lote_seq + 1)

                id_lote = conn.execute(text("""
                    INSERT INTO lotes_produccion (num_orden, id_pedido, id_producto, id_talla, programa, lote_num, cantidad_pares, id_departamento_actual, estatus, fecha_orden, fecha_actualizacion)
                    VALUES (:no, :ip, :ipr, :it, :pg, :ln, :cnt, :dep, :est, :fo, :fa)
                    RETURNING id_lote
                """), {"no": num_ord, "ip": id_ped, "ipr": prod_id, "it": id_talla, "pg": prog_str, "ln": lote_n, "cnt": cant, "dep": dep_actual, "est": estatus, "fo": f_ord, "fa": f_act}).scalar()

                # Insertar curva de tallas en 1FN
                for pto, prs_pto in _construir_curva_tallas(cant, pi, npu, mp):
                    conn.execute(text("INSERT INTO lote_tallas (id_lote, punto, pares) VALUES (:il, :pt, :pr)"),
                                 {"il": id_lote, "pt": pto, "pr": prs_pto})

                # Insertar avances históricos por departamento recorrido
                if dep_actual is not None and f_ord is not None:
                    etapas_rec = [d for d in [10, 20, 30, 40, 50, 60, 70, 80, 90] if d <= dep_actual]
                    cursor_f = f_ord
                    for idx_d, dep_id in enumerate(etapas_rec):
                        es_ultimo = (idx_d == len(etapas_rec) - 1)
                        dias_d = 1 if dep_id != 50 else rng.choice([1, 2, 3])
                        f_sal = None if (es_ultimo and estatus == "EN_PROCESO") else (cursor_f + datetime.timedelta(days=dias_d))
                        conn.execute(text("""
                            INSERT INTO avances_lote (id_lote, id_departamento, fecha_entrada, fecha_salida, dias_en_depto)
                            VALUES (:il, :dep, :fe, :fs, :dd)
                        """), {"il": id_lote, "dep": dep_id, "fe": cursor_f, "fs": f_sal, "dd": dias_d})
                        cursor_f = cursor_f + datetime.timedelta(days=dias_d)

                lote_records.append((id_lote, num_ord, cid, iv, prod_id, precio_l, cant, estatus, f_act))

        # 9. Notas de venta, partidas_venta y pagos_cliente coherentes por semana
        def _semana_para_fecha(f_dt: datetime.date) -> int:
            for sid, _, ji, mf, _ in semanas_meta:
                if ji <= f_dt <= mf:
                    return sid
            if f_dt < semanas_meta[0][2]:
                return semanas_meta[0][0]
            return semanas_meta[-1][0]

        lotes_fact = [lr for lr in lote_records if lr[7] in ("FACTURADO", "TERMINADO")]
        # Agrupar de a 2 o 3 lotes por nota para tener notas realistas
        nota_idx = 1
        pos_l = 0
        # También crear algunas notas recientes vinculadas a lotes en Adorno/salida para semanas actuales
        lotes_salida = lotes_fact + [lr for lr in lote_records if lr[7] == "EN_PROCESO" and lr[8] >= hoy - datetime.timedelta(days=25)][:12]
        while pos_l < len(lotes_salida):
            grupo = lotes_salida[pos_l:pos_l + rng.choice([1, 2, 2, 3])]
            pos_l += len(grupo)
            cid = grupo[0][2]
            iv = grupo[0][3]
            f_emi = max(x[8] for x in grupo)
            # Espaciar en las últimas semanas para que comparación semanal tenga datos variados
            if nota_idx <= len(semanas_meta):
                sem_tup = semanas_meta[-min(len(semanas_meta), max(1, (nota_idx % 12) + 1))]
                f_emi = min(hoy, sem_tup[2] + datetime.timedelta(days=rng.randint(0, 4)))
            sid = _semana_para_fecha(f_emi)
            f_venc = f_emi + datetime.timedelta(days=30)
            folio_n = f"VEN-{nota_idx:04d}" if nota_idx % 3 != 0 else f"K{26000 + nota_idx}"

            total_bruto = sum(round(x[6] * x[5], 2) for x in grupo)
            modo = nota_idx % 5
            desc_m = round(total_bruto * 0.04, 2) if modo == 1 else 0.0
            obs_n = "Descuento pronto pago 4%" if desc_m > 0 else ("Remisión en revisión" if modo == 4 else "")

            id_nota = conn.execute(text("""
                INSERT INTO notas_venta (folio, id_cliente, id_vendedor, id_semana, fecha_emision, fecha_vencimiento, descuento_monto, comision_monto, observaciones)
                VALUES (:fol, :cid, :iv, :sid, :fe, :fv, :dm, :cm, :obs)
                RETURNING id_nota
            """), {
                "fol": folio_n, "cid": cid, "iv": iv, "sid": sid,
                "fe": f_emi, "fv": f_venc, "dm": desc_m,
                "cm": round(total_bruto * 0.03, 2), "obs": obs_n
            }).scalar()

            for lr in grupo:
                conn.execute(text("""
                    INSERT INTO partidas_venta (id_nota, id_lote, cantidad_pares, precio_unitario)
                    VALUES (:inota, :ilote, :prs, :pu)
                """), {"inota": id_nota, "ilote": lr[0], "prs": lr[6], "pu": lr[5]})

            # Registrar pagos según modo (Pagada, Pagada c/desc, Abono parcial, Pendiente)
            neto = round(total_bruto - desc_m, 2)
            if modo in (0, 1):  # Pagada completa
                f_pag = min(hoy, f_emi + datetime.timedelta(days=rng.randint(3, 18)))
                sid_p = _semana_para_fecha(f_pag)
                conn.execute(text("""
                    INSERT INTO pagos_cliente (id_nota, id_cliente, id_semana, fecha_pago, monto, cuenta_destino, referencia)
                    VALUES (:inota, :cid, :sid, :fp, :m, :cta, :ref)
                """), {"inota": id_nota, "cid": cid, "sid": sid_p, "fp": f_pag, "m": neto, "cta": rng.choice(["BBVA 0194", "SANTANDER 8821", "EFECTIVO CAJA"]), "ref": f"SPEI-{1000+nota_idx}"})
            elif modo == 2:  # Dos abonos -> liquidada o parcial
                ab1 = round(neto * 0.55, 2)
                f_pag = min(hoy, f_emi + datetime.timedelta(days=rng.randint(2, 12)))
                sid_p = _semana_para_fecha(f_pag)
                conn.execute(text("""
                    INSERT INTO pagos_cliente (id_nota, id_cliente, id_semana, fecha_pago, monto, cuenta_destino, referencia)
                    VALUES (:inota, :cid, :sid, :fp, :m, :cta, :ref)
                """), {"inota": id_nota, "cid": cid, "sid": sid_p, "fp": f_pag, "m": ab1, "cta": "BBVA 0194", "ref": f"ABONO-{nota_idx}A"})
            elif modo == 3:  # Abono pequeño -> parcial
                ab1 = round(neto * 0.30, 2)
                f_pag = min(hoy, f_emi + datetime.timedelta(days=rng.randint(1, 9)))
                sid_p = _semana_para_fecha(f_pag)
                conn.execute(text("""
                    INSERT INTO pagos_cliente (id_nota, id_cliente, id_semana, fecha_pago, monto, cuenta_destino, referencia)
                    VALUES (:inota, :cid, :sid, :fp, :m, :cta, :ref)
                """), {"inota": id_nota, "cid": cid, "sid": sid_p, "fp": f_pag, "m": ab1, "cta": "BANORTE 4410", "ref": f"PARC-{nota_idx}"})
            # modo == 4 -> queda PENDIENTE (sin pagos)
            nota_idx += 1

        # 10. Reportes iniciales de soporte en BD
        reportes = [
            ("Idea / Mejora", "Simulación", "Dirección General", "Agregar filtro por rango de talla en resumen comercial."),
            ("Validación BD", "Clientes", "Administración", "Verificado cálculo automático de saldo mediante vistas SQL."),
        ]
        for tp, mod, usr, msg in reportes:
            conn.execute(text("""
                INSERT INTO reportes_soporte (tipo, modulo, usuario_reporta, mensaje)
                VALUES (:t, :m, :u, :msg)
            """), {"t": tp, "m": mod, "u": usr, "msg": msg})

    print("Datos iniciales poblados en calzado_arbg.")


if __name__ == "__main__":
    asegurar_base_datos()
    eng = create_engine(DATABASE_URL)
    aplicar_migracion(eng)
    poblar_datos_iniciales(eng)
    with eng.connect() as c:
        for t in ["usuarios_sistema", "departamentos", "trabajadores", "productos", "clientes", "pedidos", "lotes_produccion", "lote_tallas", "avances_lote", "produccion_diaria", "notas_venta", "partidas_venta", "pagos_cliente"]:
            cnt = c.execute(text(f"SELECT COUNT(*) FROM {t}")).scalar()
            print(f"  {t:22s}: {cnt:5d} filas")
