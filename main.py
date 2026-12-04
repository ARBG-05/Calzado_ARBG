"""
Servidor Web FastAPI — Calzado ARBG (ERP Fabril de Producción y Cartera).

Opera al 100% sobre la base de datos relacional normalizada `calzado_arbg` en PostgreSQL:
- Arquitectura desacoplada 3FN con integridad referencial y vistas SQL analíticas.
- Autenticación con hash PBKDF2-SHA256 contra la tabla `usuarios_sistema` + cookie HMAC-SHA256.
- Módulos completos: Panel, Avances/Lotes, Trabajadores, Clientes/Remisiones, Comparación,
  Simulación Monte Carlo, Más Vendidos, Asistente IA y Soporte en BD.
"""

from __future__ import annotations

import datetime
import hashlib
import hmac
import os
import re
import urllib.parse

from fastapi import FastAPI, Query, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel
from sqlalchemy import text

from config import APP_PORT, FRONTEND_IMAGES_DIR, FRONTEND_TEMPLATES_DIR, SECRET_KEY_AUTH
from database.connection import engine
from services import (
    asistente_ia,
    cartera_service,
    comparacion_service,
    produccion_service,
    simulacion_produccion,
)

app = FastAPI(title="Calzado ARBG | ERP Fabril")
templates = Jinja2Templates(directory=FRONTEND_TEMPLATES_DIR)

COOKIE_SESSION_NAME = "arbg_session"
SESSION_MAX_AGE = 60 * 60 * 12
DIAS_META_AREA = 2


# ==============================================================================
# AUTENTICACIÓN CONTRA BD (usuarios_sistema) Y CONTROL DE PERFILES (RBAC)
# ==============================================================================

def _normalizar_user_key(raw_key: str) -> str:
    limpio = " ".join((raw_key or "").strip().lower().split())
    if limpio == "adminsuperior":
        return "admin superior"
    return limpio


def _verificar_password_pbkdf2(password_in: str, stored_hash: str) -> bool:
    try:
        alg, salt, dk_hex = stored_hash.split("$", 2)
        if alg != "pbkdf2_sha256":
            return False
        calc = hashlib.pbkdf2_hmac("sha256", password_in.encode("utf-8"), salt.encode("utf-8"), 100_000).hex()
        return hmac.compare_digest(calc, dk_hex)
    except Exception:
        return False


def _obtener_usuario_bd(user_key: str) -> dict | None:
    with engine.connect() as conn:
        rows = conn.execute(text("""
            SELECT username, nombre_completo, password_hash, rol, es_admin, es_admin_superior, activo
            FROM usuarios_sistema
            WHERE activo = TRUE
        """)).fetchall()
    for r in rows:
        if _normalizar_user_key(r[0]) == user_key:
            return {
                "username": r[0],
                "nombre_completo": r[1],
                "password_hash": r[2],
                "rol": r[3],
                "es_admin": bool(r[4]),
                "es_admin_superior": bool(r[5]),
            }
    return None


def _crear_token_sesion(user_key: str) -> str:
    uk = _normalizar_user_key(user_key)
    firma = hmac.new(SECRET_KEY_AUTH.encode("utf-8"), uk.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{uk}:{firma}"


def _verificar_token_sesion(token: str) -> dict | None:
    if not token or ":" not in token:
        return None
    uk, firma = token.split(":", 1)
    uk = _normalizar_user_key(uk)
    esperada = hmac.new(SECRET_KEY_AUTH.encode("utf-8"), uk.encode("utf-8"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(firma, esperada):
        return None
    u = _obtener_usuario_bd(uk)
    if not u:
        return None
    u.pop("password_hash", None)
    return u


@app.middleware("http")
async def middleware_autenticacion(request: Request, call_next):
    path = request.url.path
    if path in (
        "/login", "/logout", "/favicon.ico", "/favicon-light.png",
        "/favicon-dark.png", "/apple-touch-icon.png", "/icon-192.png",
        "/icon-512.png", "/logo-arbg-light.png", "/logo-arbg-dark.png",
        "/manifest.json",
    ):
        return await call_next(request)

    token = request.cookies.get(COOKIE_SESSION_NAME, "")
    usuario = _verificar_token_sesion(token)
    if not usuario:
        if path.startswith("/api/"):
            return JSONResponse({"exito": False, "mensaje": "Sesión no iniciada."}, status_code=401)
        return RedirectResponse(url="/login", status_code=303)

    request.state.user = usuario
    if not usuario["es_admin"] and (path.startswith("/clientes") or path.startswith("/cliente/") or path.startswith("/api/remision")):
        return RedirectResponse(url="/", status_code=303)
    if not usuario.get("es_admin_superior"):
        if path.startswith("/api/simulacion"):
            return JSONResponse({"exito": False, "mensaje": "Acceso no autorizado."}, status_code=403)
        if path.startswith("/comparacion") or path.startswith("/simulacion"):
            return RedirectResponse(url="/", status_code=303)

    return await call_next(request)


@app.get("/login")
def vista_login(request: Request):
    token = request.cookies.get(COOKIE_SESSION_NAME, "")
    if _verificar_token_sesion(token) and request.query_params.get("logout") != "1":
        return RedirectResponse(url="/", status_code=303)
    return templates.TemplateResponse(request=request, name="login.html", context={"error": None, "username_prev": ""})


@app.post("/login")
async def procesar_login(request: Request):
    raw_body = (await request.body()).decode("utf-8", errors="ignore")
    form_data = urllib.parse.parse_qs(raw_body)
    username_in = (form_data.get("username", [""])[0] or "").strip()
    password_in = form_data.get("password", [""])[0] or ""

    uk = _normalizar_user_key(username_in)
    info = _obtener_usuario_bd(uk)
    if not info or not _verificar_password_pbkdf2(password_in, info["password_hash"]):
        return templates.TemplateResponse(
            request=request, name="login.html",
            context={"error": "Usuario o contraseña incorrectos.", "username_prev": username_in},
            status_code=401,
        )
    resp = RedirectResponse(url="/", status_code=303)
    resp.set_cookie(key=COOKIE_SESSION_NAME, value=_crear_token_sesion(uk), max_age=SESSION_MAX_AGE, path="/", samesite="lax")
    return resp


@app.get("/logout")
def cerrar_sesion():
    resp = RedirectResponse(url="/login?logout=1", status_code=303)
    resp.delete_cookie(key=COOKIE_SESSION_NAME, path="/")
    return resp


def _ruta_img(nombre: str) -> str:
    return os.path.join(FRONTEND_IMAGES_DIR, nombre)


_NO_CACHE_HEADERS = {"Cache-Control": "no-cache, no-store, must-revalidate"}


def _img_response(nombre: str, media_type: str = "image/png") -> FileResponse:
    return FileResponse(_ruta_img(nombre), media_type=media_type, headers=_NO_CACHE_HEADERS)


@app.get("/favicon-light.png")
def fav_l(): return _img_response("favicon-light.png")
@app.get("/favicon-dark.png")
def fav_d(): return _img_response("favicon-dark.png")
@app.get("/favicon.ico")
def fav_i(): return _img_response("favicon.ico", media_type="image/x-icon")
@app.get("/apple-touch-icon.png")
def fav_a(): return _img_response("apple-touch-icon.png")
@app.get("/icon-192.png")
def fav_192(): return _img_response("icon-192.png")
@app.get("/icon-512.png")
def fav_512(): return _img_response("icon-512.png")
@app.get("/logo-arbg-light.png")
def logo_light(): return _img_response("logo-arbg-light.png")
@app.get("/logo-arbg-dark.png")
def logo_dark(): return _img_response("logo-arbg-dark.png")


@app.get("/manifest.json")
def pwa_manifest():
    return JSONResponse({
        "name": "CALZADO ARBG | ERP Fabril",
        "short_name": "CALZADO ARBG",
        "start_url": "/",
        "display": "standalone",
        "background_color": "#0b192c",
        "theme_color": "#0b192c",
        "icons": [
            {"src": "/icon-192.png?v=arbg2", "sizes": "192x192", "type": "image/png"},
            {"src": "/icon-512.png?v=arbg2", "sizes": "512x512", "type": "image/png"},
        ],
    }, headers=_NO_CACHE_HEADERS)


# ==============================================================================
# UTILIDADES DE FECHAS Y SEMÁFORO DE LOTES
# ==============================================================================

def _calcular_dias_habiles(f_ini: datetime.date | None, f_fin: datetime.date | None) -> int:
    if not f_ini or not f_fin or f_fin <= f_ini:
        return 0
    total = 0
    cur = f_ini
    while cur < f_fin:
        cur += datetime.timedelta(days=1)
        if cur.weekday() < 5:
            total += 1
    return total


def _color_estado_lote(estatus: str, f_act: datetime.date | None, hoy: datetime.date) -> str:
    if estatus == "PEDIDO":
        return "bg-gray-100 text-gray-800 border border-gray-300"
    if estatus in ("TERMINADO", "FACTURADO"):
        return "bg-blue-100 text-blue-800 border border-blue-200"
    if estatus == "CANCELADO":
        return "bg-red-100 text-red-700 border border-red-300"
    dias = _calcular_dias_habiles(f_act, hoy)
    if dias > DIAS_META_AREA:
        return "bg-red-100 text-red-800 border border-red-300"
    if dias == DIAS_META_AREA:
        return "bg-amber-100 text-amber-800 border border-amber-300"
    return "bg-emerald-100 text-emerald-800 border border-emerald-200"


def _dias_totales_proceso(estatus: str, f_ord: datetime.date | None, f_act: datetime.date | None, hoy: datetime.date) -> dict:
    activo = estatus == "EN_PROCESO"
    if estatus == "PEDIDO":
        return {"es_activo_planta": False, "dias_proc_num": -1, "dias_proc_corto": "--", "dias_proc_largo": "--", "dias_proc_sub": "Sin iniciar", "color_dias_proceso": "text-gray-400"}
    if not f_ord:
        return {"es_activo_planta": activo, "dias_proc_num": 0, "dias_proc_corto": "0d", "dias_proc_largo": "0 días", "dias_proc_sub": "", "color_dias_proceso": "text-gray-500"}
    f_fin = hoy if activo else (f_act or hoy)
    dias = max(0, _calcular_dias_habiles(f_ord, f_fin))
    color = "text-red-700" if dias > 25 else ("text-amber-700" if dias > 15 else "text-emerald-700")
    return {
        "es_activo_planta": activo,
        "dias_proc_num": dias,
        "dias_proc_corto": f"{dias}d",
        "dias_proc_largo": f"{dias} días",
        "dias_proc_sub": "En planta" if activo else "Total en planta",
        "color_dias_proceso": color,
    }


def _semaforo_depto(dias: int, completado: bool):
    if dias > DIAS_META_AREA:
        return ("bg-red-600", "text-red-700", f"Concluido ({dias}d)" if completado else f"Atrasado ({dias}d)")
    if dias == DIAS_META_AREA:
        return ("bg-amber-500", "text-amber-700", f"En límite ({dias}d)" if completado else "En límite (2d)")
    return ("bg-emerald-500", "text-emerald-700", f"A tiempo ({max(dias, 1)}d)" if completado else ("En proceso (1d)" if dias == 1 else "Recién ingresado"))


# ==============================================================================
# MÓDULO A: PANEL PRINCIPAL, AVANCES Y DETALLE DE LOTE
# ==============================================================================

@app.get("/")
def root(request: Request):
    hoy = datetime.date.today()
    prox_lim = hoy + datetime.timedelta(days=7)

    with engine.connect() as conn:
        rows = conn.execute(text("""
            SELECT l.num_orden, l.programa, l.lote_num, c.nombre, pr.codigo_estilo,
                   l.cantidad_pares, COALESCE(d.codigo, l.estatus) AS proceso,
                   p.fecha_entrega_pactada, l.fecha_actualizacion, l.fecha_orden, l.estatus
            FROM lotes_produccion l
            JOIN pedidos p ON p.id_pedido = l.id_pedido
            JOIN clientes c ON c.id_cliente = p.id_cliente
            JOIN productos pr ON pr.id_producto = l.id_producto
            LEFT JOIN departamentos d ON d.id_departamento = l.id_departamento_actual
            WHERE l.estatus = 'EN_PROCESO'
            ORDER BY l.programa DESC, l.lote_num DESC
        """)).fetchall()

    lotes_activos = len(rows)
    pares_activos = sum(int(r[5] or 0) for r in rows)
    lotes_atrasados = sum(1 for r in rows if r[7] and r[7] < hoy)
    lotes_proximos = sum(1 for r in rows if r[7] and hoy <= r[7] <= prox_lim)

    lotes_recientes = []
    for r in rows[:5]:
        num, prog, lt, cli, est, cant, proc, f_ent, f_act, f_ord, estatus = r
        dsp = f"{prog}-{lt}" if prog and lt else num
        dif = (f_ent - hoy).days if f_ent else 99
        if dif < 0:
            d_str, es_atr, es_urg = f"Atrasado ({abs(dif)}d)", True, False
        elif dif == 0:
            d_str, es_atr, es_urg = "Entrega Hoy", False, True
        elif dif <= 7:
            d_str, es_atr, es_urg = f"En {dif} días", False, True
        else:
            d_str, es_atr, es_urg = f"En {dif} días", False, False
        lotes_recientes.append({
            "numorden": num, "display_id": dsp, "cliente": cli, "estilo": est,
            "cantidad": cant, "proceso": proc,
            "color_estado": _color_estado_lote(estatus, f_act, hoy),
            "fechaentrega_str": f_ent.strftime("%d/%m/%Y") if f_ent else "--",
            "dias_str": d_str, "es_atrasado": es_atr, "es_urgente": es_urg,
        })

    radar = produccion_service.obtener_radar_departamentos()
    adorno = next((s for s in radar.get("semaforo", []) if s["departamento"] == "ADORNO"), None)
    cuello = min(radar["semaforo"], key=lambda x: x["pares"]) if radar.get("semaforo") else {"departamento": "N/A", "pares": 0, "pct": 0.0}
    ad_pct = adorno["pct"] if adorno else 0.0

    kpis = {
        "lotes_activos": lotes_activos, "pares_activos": pares_activos,
        "lotes_atrasados": lotes_atrasados, "lotes_proximos": lotes_proximos,
        "adorno_pares": adorno["pares"] if adorno else 0,
        "meta_semanal": radar.get("meta_semanal", 1000),
        "adorno_pct": ad_pct,
        "adorno_pct_clamped": min(max(int(ad_pct), 0), 100),
        "semana_nombre": radar.get("semana_activa", "Semana Actual"),
        "mes_nombre": radar.get("mes_activo", ""),
        "cuello_depto": cuello["departamento"],
        "cuello_pares": cuello["pares"],
        "cuello_pct": cuello["pct"],
    }
    return templates.TemplateResponse(request=request, name="index.html", context={"kpis": kpis, "lotes_recientes": lotes_recientes})


@app.get("/avances")
def vista_avances(request: Request, q: str = Query(None), cliente_id: int = Query(None), filtro: str = Query(None)):
    hoy = datetime.date.today()
    es_atr = bool(filtro and filtro.strip().lower() == "atrasados")
    with engine.connect() as conn:
        rows = conn.execute(text("""
            SELECT l.num_orden, l.programa, l.lote_num, c.nombre, l.cantidad_pares,
                   COALESCE(d.codigo, l.estatus) AS proceso, p.folio AS idpedido,
                   l.id_lote, l.fecha_actualizacion, l.fecha_orden, c.id_cliente,
                   p.fecha_entrega_pactada, l.estatus
            FROM lotes_produccion l
            JOIN pedidos p ON p.id_pedido = l.id_pedido
            JOIN clientes c ON c.id_cliente = p.id_cliente
            LEFT JOIN departamentos d ON d.id_departamento = l.id_departamento_actual
            ORDER BY (l.estatus = 'EN_PROCESO') DESC, l.programa DESC, l.lote_num DESC
        """)).fetchall()
        deps = conn.execute(text("SELECT id_departamento, codigo FROM departamentos WHERE orden_operativo <= 8 ORDER BY orden_operativo")).fetchall()

    inv_dep = {d[1]: {"iddepartamento": int(d[0]), "nombre": d[1], "lotes": 0, "pares": 0} for d in deps}
    lotes_db = []
    for r in rows:
        num, prog, lt, cli, cant, proc, idped, idl, f_act, f_ord, cid, f_ent, est = r
        asig = bool(prog and lt)
        dsp = f"{prog}-{lt}" if asig else "Sin Asignar"
        d_info = _dias_totales_proceso(est, f_ord, f_act, hoy)
        if d_info["es_activo_planta"] and proc in inv_dep:
            inv_dep[proc]["lotes"] += 1
            inv_dep[proc]["pares"] += int(cant or 0)
        atrasado_ent = bool(d_info["es_activo_planta"] and f_ent and f_ent < hoy)
        lotes_db.append({
            "lote_id": num, "display_id": dsp, "cliente": cli, "idcliente": cid,
            "pares": int(cant or 0), "proceso": proc if est != "TERMINADO" and est != "FACTURADO" else est,
            "color_estado": _color_estado_lote(est, f_act, hoy),
            "idpedido": idped, "idproductopedido": num, "es_asignado": asig,
            **d_info,
            "fecha_entrega_str": f_ent.strftime("%d/%m/%Y") if f_ent else "--",
            "fecha_entrega_iso": f_ent.isoformat() if f_ent else "9999-12-31",
            "dias_atraso": (hoy - f_ent).days if (f_ent and f_ent < hoy) else 0,
            "es_atrasado_entrega": atrasado_ent,
        })

    conteo = {
        "todos": len(lotes_db),
        "en_proceso": sum(1 for x in lotes_db if x["es_activo_planta"]),
        "facturado": sum(1 for x in lotes_db if x["proceso"] == "FACTURADO"),
        "terminado": sum(1 for x in lotes_db if x["proceso"] == "TERMINADO"),
        "pedido": sum(1 for x in lotes_db if x["proceso"] == "PEDIDO"),
    }
    if es_atr:
        lotes_db = [x for x in lotes_db if x["es_atrasado_entrega"]]

    inv_list = sorted(inv_dep.values(), key=lambda x: x["iddepartamento"])
    cliente_retorno = None
    if getattr(request.state, "user", {}).get("es_admin") and cliente_id is not None:
        with engine.connect() as conn:
            nom = conn.execute(text("SELECT nombre FROM clientes WHERE id_cliente = :c"), {"c": cliente_id}).scalar()
        cliente_retorno = {"id": cliente_id, "nombre": nom or f"Cliente #{cliente_id}", "pedido": q or ""}

    return templates.TemplateResponse(
        request=request, name="avances.html",
        context={
            "lotes": lotes_db, "query": q or "", "cliente_retorno": cliente_retorno,
            "filtro_atrasados": es_atr,
            "total_pares_vista": sum(x["pares"] for x in lotes_db),
            "inventarios_depto": inv_list,
            "total_lotes_activos_planta": sum(x["lotes"] for x in inv_list),
            "total_pares_activos_planta": sum(x["pares"] for x in inv_list),
            "conteo_estados": conteo,
        },
    )


@app.get("/lote/{lote_id}")
def detalle_lote(request: Request, lote_id: str, cliente_id: int = Query(None), origen: str = Query(None)):
    hoy = datetime.date.today()
    with engine.connect() as conn:
        row = conn.execute(text("""
            SELECT l.id_lote, l.num_orden, c.nombre, pr.nombre_modelo || ' (' || pr.codigo_estilo || ')',
                   pr.piel, pr.color_piel, pr.suela, l.cantidad_pares, l.programa, l.lote_num,
                   l.fecha_orden, p.fecha_entrega_pactada, COALESCE(d.codigo, l.estatus) AS proc,
                   l.fecha_actualizacion, p.folio, p.id_pedido, c.id_cliente, l.estatus, l.id_departamento_actual
            FROM lotes_produccion l
            JOIN pedidos p ON p.id_pedido = l.id_pedido
            JOIN clientes c ON c.id_cliente = p.id_cliente
            JOIN productos pr ON pr.id_producto = l.id_producto
            LEFT JOIN departamentos d ON d.id_departamento = l.id_departamento_actual
            WHERE l.num_orden = :lid OR CAST(l.id_lote AS TEXT) = :lid
        """), {"lid": lote_id}).fetchone()

        if not row:
            return templates.TemplateResponse(request=request, name="detalle_lote.html", context={
                "detalle": {"lote_id": lote_id, "display_id": lote_id, "cliente": "No encontrado", "idpedido": "N/A", "proceso": "N/A", "color_estado": "bg-gray-100 text-gray-700", "estilo": "N/A", "total_pares": 0, "pares_pedido": 0, "numeracion": {}, "numeracion_chunks": [], "fecha_inicio": "--", "fecha_entrega": "--", "fecha_salida": "N/A", "es_asignado": False, "idproductopedido": "", **_dias_totales_proceso("PEDIDO", None, None, hoy)},
                "grafica": [], "productos_pedido": [], "cliente_retorno": None,
            })

        idl, num, cli, est_txt, _, _, _, cant, prog, lt, f_ord, f_ent, proc, f_act, ped_fol, id_ped, idcli, estatus, dep_act = row
        asig = bool(prog and lt)
        dsp = f"{prog}-{lt}" if asig else num

        # Curva normalizada desde lote_tallas (1FN)
        t_rows = conn.execute(text("SELECT punto, pares FROM lote_tallas WHERE id_lote = :il ORDER BY punto::NUMERIC ASC"), {"il": idl}).fetchall()
        numeracion = {r[0]: int(r[1]) for r in t_rows}
        items_n = list(numeracion.items())
        chunks = [items_n[i:i + 7] for i in range(0, len(items_n), 7)] if items_n else []

        # Avances reales desde avances_lote
        deptos = conn.execute(text("SELECT id_departamento, nombre FROM departamentos ORDER BY orden_operativo")).fetchall()
        av_rows = conn.execute(text("SELECT id_departamento, fecha_entrada, fecha_salida, dias_en_depto FROM avances_lote WHERE id_lote = :il"), {"il": idl}).fetchall()
        av_map = {int(r[0]): r for r in av_rows}

        target = 100 if estatus in ("TERMINADO", "FACTURADO") else (int(dep_act or 0) if estatus == "EN_PROCESO" else 0)
        grafica = []
        for did, dnom in deptos:
            av = av_map.get(int(did))
            if estatus == "CANCELADO":
                grafica.append({"nombre": dnom, "color_barra": "bg-red-200", "color_texto": "text-red-600", "estado": "Cancelado", "fecha": "", "porcentaje": 0})
            elif int(did) < target:
                dd = int(av[3]) if av else 1
                cb, ct, et = _semaforo_depto(dd, True)
                grafica.append({"nombre": dnom, "color_barra": cb, "color_texto": ct, "estado": et, "fecha": str(av[1]) if av else "", "porcentaje": 100})
            elif int(did) == target and target > 0:
                dias_c = _calcular_dias_habiles(av[1] if av else f_act, hoy)
                cb, ct, et = _semaforo_depto(dias_c, False)
                grafica.append({"nombre": dnom, "color_barra": cb, "color_texto": ct, "estado": et, "fecha": str(av[1]) if av else str(f_act), "porcentaje": 100 if dias_c > 2 else max(50, dias_c * 50)})
            else:
                grafica.append({"nombre": dnom, "color_barra": "bg-gray-200", "color_texto": "text-gray-400", "estado": "Pendiente", "fecha": "", "porcentaje": 0})

        hermanos = conn.execute(text("""
            SELECT l.num_orden, l.programa, l.lote_num, pr.codigo_estilo, l.cantidad_pares,
                   COALESCE(d.codigo, l.estatus), l.fecha_actualizacion, l.estatus
            FROM lotes_produccion l
            JOIN productos pr ON pr.id_producto = l.id_producto
            LEFT JOIN departamentos d ON d.id_departamento = l.id_departamento_actual
            WHERE l.id_pedido = :ip ORDER BY l.id_lote ASC
        """), {"ip": id_ped}).fetchall()

        prods_ped = []
        tot_ped = 0
        for h in hermanos:
            tot_ped += int(h[4] or 0)
            h_asig = bool(h[1] and h[2])
            prods_ped.append({
                "lote_id": h[0], "numorden": h[0], "idproductopedido": h[0],
                "display_id": f"{h[1]}-{h[2]}" if h_asig else "Sin Asignar",
                "estilo": h[3], "cantidad": h[4], "proceso": h[5],
                "color_estado": _color_estado_lote(h[7], h[6], hoy),
                "es_actual": (h[0] == num), "es_asignado": h_asig,
            })

    d_proc = _dias_totales_proceso(estatus, f_ord, f_act, hoy)
    detalle = {
        "lote_id": num, "display_id": dsp, "cliente": cli, "idpedido": ped_fol,
        "idproductopedido": num, "es_asignado": asig,
        "proceso": estatus if estatus in ("TERMINADO", "FACTURADO") else proc,
        "color_estado": _color_estado_lote(estatus, f_act, hoy),
        "estilo": est_txt, "total_pares": cant, "pares_pedido": tot_ped,
        "numeracion": numeracion, "numeracion_chunks": chunks,
        "fecha_inicio": str(f_ord) if f_ord else "Pendiente",
        "fecha_entrega": str(f_ent) if f_ent else "Sin fecha",
        "fecha_salida": str(f_act) if estatus in ("TERMINADO", "FACTURADO") else "Pendiente",
        **d_proc,
    }
    es_adm = bool(getattr(request.state, "user", {}).get("es_admin"))
    cli_ret = {"id": cliente_id, "nombre": cli} if (es_adm and cliente_id is not None) else None
    return templates.TemplateResponse(request=request, name="detalle_lote.html", context={
        "detalle": detalle, "grafica": grafica, "productos_pedido": prods_ped,
        "cliente_retorno": cli_ret, "origen_atrasados": (origen == "atrasados"),
    })


# ==============================================================================
# MÓDULOS B1, B3 Y SIMULACIÓN
# ==============================================================================

@app.get("/trabajadores")
def vista_trabajadores(request: Request, anio: int = Query(None), tab: str = Query("trabajadores"), q: str = Query(None), depto: str = Query(None), mes: str = Query(None), semana: str = Query(None)):
    if anio is None:
        anios = produccion_service.listar_anios_disponibles()
        anio = anios[0] if anios else datetime.date.today().year
    res_t = produccion_service.obtener_resumen_trabajadores(anio=anio, q=q, depto=depto)
    radar = produccion_service.obtener_radar_departamentos(anio=anio, mes=mes, semana=semana)
    return templates.TemplateResponse(request=request, name="trabajadores.html", context={
        "trabajadores": res_t["trabajadores"], "departamentos": res_t["departamentos"],
        "total_trabajadores": res_t["total_trabajadores"], "total_pares_global": res_t["total_pares"],
        "anios_disponibles": res_t["anios_disponibles"], "anio_actual": anio,
        "tab_activa": tab or "trabajadores", "radar": radar,
        "filtro_q": q or "", "filtro_depto": depto or "",
    })


@app.get("/trabajador/{idtrabajador}")
def vista_detalle_trabajador(request: Request, idtrabajador: str, anio: int = Query(None), mes: str = Query(None), semana: str = Query(None), dia: str = Query(None), depto: str = Query(None)):
    if anio is None:
        anios = produccion_service.listar_anios_disponibles()
        anio = anios[0] if anios else datetime.date.today().year
    det = produccion_service.obtener_detalle_trabajador(idtrabajador, anio=anio, mes=mes, semana=semana, dia=dia, depto=depto)
    return templates.TemplateResponse(request=request, name="detalle_trabajador.html", context={
        "trabajador": det["trabajador"], "stats": det["stats"], "identificador": idtrabajador,
    })


@app.get("/comparacion")
def vista_comparacion(request: Request, anio: str = Query(None)):
    anio_int = int(anio.strip()) if (anio and anio.strip().isdigit()) else None
    comp = comparacion_service.obtener_comparacion_semanal(anio=anio_int)
    return templates.TemplateResponse(request=request, name="comparacion.html", context={"comp": comp})


@app.get("/simulacion")
def vista_simulacion(request: Request):
    estado = simulacion_produccion.obtener_estado_planta(engine)
    sim_ini = simulacion_produccion.ejecutar_simulacion(engine, {"cantidad_pares": 500, "prioridad": "normal", "iteraciones": 2000, "semilla": 42})
    return templates.TemplateResponse(request=request, name="simulacion.html", context={"estado_planta": estado, "sim_inicial": sim_ini})


@app.post("/api/simulacion/ejecutar")
async def api_simulacion_ejecutar(request: Request):
    raw = await request.json()
    if not isinstance(raw, dict):
        raw = {}
    res = simulacion_produccion.ejecutar_simulacion(engine, {
        "cantidad_pares": raw.get("cantidad_pares", 500),
        "fecha_inicio": raw.get("fecha_inicio"),
        "prioridad": "normal", "capacidad_diaria_base": 0, "cola_actual_pares": -1,
        "dias_laborales_semana": 5, "iteraciones": 2000, "semilla": 42,
    })
    return JSONResponse({"exito": True, "resultado": res})


# ==============================================================================
# MÓDULO B2: CLIENTES, DETALLE Y REMISIÓN NORMALIZADA
# ==============================================================================

@app.get("/clientes")
def vista_clientes(request: Request, q: str = Query(None), vendedor: str = Query("todos"), anio: str = Query(None)):
    hoy_anio = datetime.date.today().year
    cartera = cartera_service.obtener_cartera_integrada()
    clientes = cartera["clientes"]
    if q and q.strip():
        qt = q.strip().lower()
        clientes = [c for c in clientes if qt in c["nombre"].lower() or qt in c["ciudad"].lower() or qt in c["codigo"].lower()]
    vend_up = (vendedor or "todos").upper()
    if vend_up in ("PA", "PB", "PC"):
        clientes = [c for c in clientes if c["vendedor_grupo"] == vend_up]
    return templates.TemplateResponse(request=request, name="clientes.html", context={
        "clientes": clientes,
        "total_clientes": cartera["total_clientes"],
        "total_pares_acumulados": sum(c["total_pares"] for c in clientes),
        "clientes_con_pedidos": sum(1 for c in clientes if c["total_pedidos"] > 0),
        "clientes_con_saldo": sum(1 for c in clientes if c["saldo_pendiente"] > 0.05),
        "conteo_vendedores": {v: sum(1 for c in cartera["clientes"] if c["vendedor_grupo"] == v) for v in ("PA", "PB", "PC")},
        "vendedor_activo": vend_up if vend_up in ("PA", "PB", "PC") else "todos",
        "anios_cartera": [hoy_anio],
        "anio_activo": str(hoy_anio),
        "resumen_general": cartera["resumen_general"],
        "ingresos_2026": cartera["ingresos_2026"],
        "query": q or "",
    })


def _numero_a_letras_mx(monto: float) -> str:
    unidades = ["", "UN", "DOS", "TRES", "CUATRO", "CINCO", "SEIS", "SIETE", "OCHO", "NUEVE"]
    esp = {10: "DIEZ", 11: "ONCE", 12: "DOCE", 13: "TRECE", 14: "CATORCE", 15: "QUINCE", 16: "DIECISÉIS", 17: "DIECISIETE", 18: "DIECIOCHO", 19: "DIECINUEVE", 20: "VEINTE", 21: "VEINTIÚN", 22: "VEINTIDÓS", 23: "VEINTITRÉS", 24: "VEINTICUATRO", 25: "VEINTICINCO", 26: "VEINTISÉIS", 27: "VEINTISIETE", 28: "VEINTIOCHO", 29: "VEINTINUEVE"}
    dec = ["", "DIEZ", "VEINTE", "TREINTA", "CUARENTA", "CINCUENTA", "SESENTA", "SETENTA", "OCHENTA", "NOVENTA"]
    cen = ["", "CIENTO", "DOSCIENTOS", "TRESCIENTOS", "CUATROCIENTOS", "QUINIENTOS", "SEISCIENTOS", "SETECIENTOS", "OCHOCIENTOS", "NOVECIENTOS"]
    def _mm(n: int) -> str:
        if n == 0: return ""
        if n == 100: return "CIEN"
        c, r = n // 100, n % 100
        parts = [cen[c]] if c > 0 else []
        if r in esp: parts.append(esp[r])
        elif r > 0:
            d, u = r // 10, r % 10
            if d > 0 and u > 0: parts.append(f"{dec[d]} Y {unidades[u]}")
            elif d > 0: parts.append(dec[d])
            else: parts.append(unidades[u])
        return " ".join(parts)
    val = abs(round(float(monto or 0), 2))
    ent, cts = int(val), int(round((val - int(val)) * 100))
    if ent == 0: letras = "CERO"
    else:
        m, rm = ent // 1_000_000, ent % 1_000_000
        k, u = rm // 1000, rm % 1000
        b = []
        if m == 1: b.append("UN MILLÓN")
        elif m > 1: b.append(f"{_mm(m)} MILLONES")
        if k == 1: b.append("MIL")
        elif k > 1: b.append(f"{_mm(k)} MIL")
        if u > 0: b.append(_mm(u))
        letras = " ".join(b)
    return f"{letras} PESOS {cts:02d}/100 M.N."


@app.get("/cliente/{idcliente}")
def vista_detalle_cliente(request: Request, idcliente: int):
    cartera = cartera_service.obtener_cartera_integrada()
    cli = next((c for c in cartera["clientes"] if c["idcliente"] == idcliente), None)
    anio_curso = datetime.date.today().year
    if not cli:
        return templates.TemplateResponse(request=request, name="detalle_cliente.html", context={
            "cliente": {"idcliente": idcliente, "nombre": "Cliente no encontrado"},
            "total_pares": 0, "total_pedidos": 0, "total_vendido": 0, "total_pagado": 0, "total_descuento": 0,
            "saldo_pendiente": 0, "notas_pendientes_count": 0, "estadisticas_tiempo": [],
            "anios_cliente": [anio_curso], "anio_inicial": str(anio_curso), "resumen_anios": {}, "ventas": [], "pedidos": [],
        })

    meses_es = {1: "Enero", 2: "Febrero", 3: "Marzo", 4: "Abril", 5: "Mayo", 6: "Junio", 7: "Julio", 8: "Agosto", 9: "Septiembre", 10: "Octubre", 11: "Noviembre", 12: "Diciembre"}
    with engine.connect() as conn:
        t_rows = conn.execute(text("""
            SELECT EXTRACT(YEAR FROM p.fecha_pedido)::INT AS a, EXTRACT(MONTH FROM p.fecha_pedido)::INT AS m,
                   SUM(l.cantidad_pares), COUNT(DISTINCT p.id_pedido)
            FROM pedidos p JOIN lotes_produccion l ON l.id_pedido = p.id_pedido
            WHERE p.id_cliente = :cid AND l.estatus != 'CANCELADO'
            GROUP BY a, m ORDER BY a DESC, m DESC
        """), {"cid": idcliente}).fetchall()
        p_rows = conn.execute(text("""
            SELECT p.folio, p.su_pedido, p.fecha_pedido, p.fecha_entrega_pactada, COALESCE(SUM(l.cantidad_pares), 0)
            FROM pedidos p LEFT JOIN lotes_produccion l ON l.id_pedido = p.id_pedido
            WHERE p.id_cliente = :cid GROUP BY p.id_pedido ORDER BY p.fecha_pedido DESC
        """), {"cid": idcliente}).fetchall()

    est_tiempo = []
    tot_pares = 0
    for r in t_rows:
        pr = int(r[2] or 0)
        tot_pares += pr
        est_tiempo.append({"anio": int(r[0]), "mes": int(r[1]), "mes_nombre": meses_es.get(int(r[1]), ""), "pares": pr, "pedidos_mes": int(r[3] or 0), "pct_anio": 0.0, "pct_barra_anio": 100, "es_mes_top": False})
    if est_tiempo:
        max_p = max(x["pares"] for x in est_tiempo) or 1
        for x in est_tiempo:
            x["pct_anio"] = round(x["pares"] / max(tot_pares, 1) * 100, 1)
            x["pct_barra_anio"] = int(round(x["pares"] / max_p * 100))
            x["es_mes_top"] = x["pares"] == max_p

    pedidos = [{"idpedido": r[0], "folio": r[0], "supedido": r[1], "anio": r[2].year, "fechapedido_str": r[2].strftime("%d/%m/%Y"), "fechaentrega_str": r[3].strftime("%d/%m/%Y"), "pares": int(r[4] or 0)} for r in p_rows]
    ventas = sorted(cli["notas"], key=lambda x: (0 if x["saldo"] > 0 and x["pago"] == 0 else (1 if x["saldo"] > 0 else 2), -(x["fecha_obj"].toordinal() if x["fecha_obj"] else 0)))
    mes_top = max(est_tiempo, key=lambda x: x["pares"]) if est_tiempo else None
    res_anios = {
        str(anio_curso): {
            "anio": str(anio_curso), "total_pares": tot_pares, "total_pedidos": len(pedidos),
            "total_vendido": cli["total_vendido"], "total_pagado": cli["total_pagado"],
            "total_descuento": cli["total_descuento"], "saldo_pendiente": cli["saldo_pendiente"],
            "total_notas": len(ventas), "notas_pendientes": cli["notas_pendientes"],
            "mes_top": f"{mes_top['mes_nombre']} ({mes_top['pares']:,} prs · {mes_top['pct_anio']}%)" if mes_top else "Sin compras",
        },
        "todos": {
            "anio": "General", "total_pares": tot_pares, "total_pedidos": len(pedidos),
            "total_vendido": cli["total_vendido"], "total_pagado": cli["total_pagado"],
            "total_descuento": cli["total_descuento"], "saldo_pendiente": cli["saldo_pendiente"],
            "total_notas": len(ventas), "notas_pendientes": cli["notas_pendientes"],
            "mes_top": f"{mes_top['mes_nombre']} {mes_top['anio']} ({mes_top['pares']:,} prs)" if mes_top else "Sin compras",
        },
    }
    return templates.TemplateResponse(request=request, name="detalle_cliente.html", context={
        "cliente": cli, "total_pares": tot_pares, "total_pedidos": len(pedidos),
        "total_vendido": cli["total_vendido"], "total_pagado": cli["total_pagado"],
        "total_descuento": cli["total_descuento"], "saldo_pendiente": cli["saldo_pendiente"],
        "notas_pendientes_count": cli["notas_pendientes"], "estadisticas_tiempo": est_tiempo,
        "anios_cliente": [anio_curso], "anio_inicial": str(anio_curso),
        "resumen_anios": res_anios, "ventas": ventas, "pedidos": pedidos,
    })


@app.get("/api/remision")
def api_obtener_remision(idcliente: int = Query(...), folio: str = Query(...)):
    cartera = cartera_service.obtener_cartera_integrada()
    cli = next((c for c in cartera["clientes"] if c["idcliente"] == idcliente), None)
    nota = next((n for n in (cli["notas"] if cli else []) if n["folio"].upper() == folio.strip().upper()), None)
    if not cli or not nota:
        return JSONResponse({"ok": False, "error": "Remisión no encontrada"}, status_code=404)

    with engine.connect() as conn:
        parts = conn.execute(text("""
            SELECT pv.cantidad_pares, pr.codigo_estilo || ' / ' || pr.piel || ' ' || pr.color_piel || ' / ' || pr.horma || ' / ' || pr.suela,
                   l.num_orden, l.programa, l.lote_num, pv.precio_unitario, pv.importe
            FROM partidas_venta pv
            JOIN lotes_produccion l ON l.id_lote = pv.id_lote
            JOIN productos pr ON pr.id_producto = l.id_producto
            WHERE pv.id_nota = :inota
            ORDER BY pv.id_partida ASC
        """), {"inota": nota["id_nota"]}).fetchall()

    partidas = [
        {
            "cantidad": int(r[0]), "concepto": r[1], "lote": f"{r[3]}{int(r[4]):03d}" if r[3] and r[4] else r[2],
            "lote_id": r[2], "programa_lote": f"{r[3]}-{r[4]}" if r[3] and r[4] else "",
            "precio_unitario": round(float(r[5]), 2), "importe": round(float(r[6]), 2),
        }
        for r in parts
    ]
    return JSONResponse({
        "ok": True, "folio": nota["folio"], "folio_original": nota["folio"], "idventa": nota["folio"],
        "fecha": nota["fecha_str"], "dias_emitida_texto": nota["dias_emitida_texto"], "dias_emitida_nota": nota["dias_emitida_nota"],
        "vencimiento": nota["vencimiento_str"], "fechapago": nota["fechapago_str"],
        "dias_pago_texto": nota["dias_pago_texto"], "dias_pago_nota": nota["dias_pago_nota"],
        "lugar": "LEÓN, GTO.", "condiciones": f"CRÉDITO {cli['plazo']} DÍAS",
        "cliente": {"idcliente": idcliente, "nombre": cli["nombre"], "direccion": cli["direccion"], "ciudad": cli["ciudad"], "estado": cli["estado"], "codigo": cli["codigo_serie"], "paqueteria": cli["contacto"]},
        "partidas": partidas, "pares_totales": sum(p["cantidad"] for p in partidas),
        "subtotal": nota["total"], "ajuste_nota": 0.0, "total": nota["total"],
        "total_letra": _numero_a_letras_mx(nota["total"]), "pago": nota["pago"],
        "descuento": nota["descuento_monto"], "saldo": nota["saldo"],
        "estatus": nota["estatus"], "observaciones": nota["observaciones"],
        "tiene_desglose_lotes": True,
    })


# ==============================================================================
# MÓDULO C, D Y E: PRODUCTOS MÁS VENDIDOS, ASISTENTE IA Y SOPORTE EN BD
# ==============================================================================

@app.get("/productos")
def vista_productos(request: Request, q: str = Query(None), tab: str = Query("todos"), anio: str = Query(None)):
    hoy_a = datetime.date.today().year
    q_low = q.strip().lower() if q and q.strip() else ""
    with engine.connect() as conn:
        rows = conn.execute(text("""
            SELECT pr.id_producto, pr.codigo_estilo, pr.nombre_modelo, pr.piel, pr.color_piel,
                   pr.tubo, pr.color_tubo, pr.suela, pr.horma, pr.bordado,
                   t.descripcion, p.id_pedido, l.id_lote, l.cantidad_pares
            FROM lotes_produccion l
            JOIN pedidos p ON p.id_pedido = l.id_pedido
            JOIN productos pr ON pr.id_producto = l.id_producto
            JOIN tallas t ON t.id_talla = pr.id_talla
            WHERE l.estatus != 'CANCELADO'
        """)).fetchall()
        curvas_rows = conn.execute(text("SELECT id_lote, punto, pares FROM lote_tallas")).fetchall()

    curva_lote_map: dict[int, dict[str, int]] = {}
    for il, pto, prs in curvas_rows:
        curva_lote_map.setdefault(int(il), {})[pto] = int(prs)

    ag_piel, ag_grab, ag_est, ag_conj = {}, {}, {}, {}
    tot_global = 0
    peds_global = set()

    def _acum(dic, clave, sub, idp, cant, curva, tal):
        if clave not in dic:
            dic[clave] = {"nombre": clave, "sub_set": set(), "talla_desc": tal, "total_pares": 0, "pedidos_set": set(), "curva": {}}
        it = dic[clave]
        it["total_pares"] += cant
        it["pedidos_set"].add(idp)
        if sub: it["sub_set"].add(sub)
        for pt, pr in curva.items():
            it["curva"][pt] = it["curva"].get(pt, 0) + pr

    for r in rows:
        pid, cod, mod, piel, cpiel, tubo, ctubo, suela, horma, bord, tdesc, idp, idl, cant = r
        txt = f"{pid} {cod} {mod} {piel} {cpiel} {bord} {horma}".lower()
        if q_low and q_low not in txt:
            continue
        cant = int(cant or 0)
        tot_global += cant
        peds_global.add(idp)
        c_lote = curva_lote_map.get(int(idl), {})
        _acum(ag_piel, piel, cpiel, idp, cant, c_lote, tdesc)
        _acum(ag_grab, bord, piel, idp, cant, c_lote, tdesc)
        _acum(ag_est, f"{cod} · {mod}", horma, idp, cant, c_lote, tdesc)
        _acum(ag_conj, f"{cod} {mod} · {piel} {cpiel}", f"Suela: {suela} | Bordado: {bord}", idp, cant, c_lote, tdesc)

    def _top10(dic, etiq):
        ords = sorted(dic.values(), key=lambda x: -x["total_pares"])[:10]
        max_c = ords[0]["total_pares"] if ords else 1
        out = []
        for idx, it in enumerate(ords, 1):
            pt = it["total_pares"]
            curva_ord = {k: it["curva"][k] for k in sorted(it["curva"].keys(), key=lambda z: float(z))}
            mv = max(curva_ord.values()) if curva_ord else 0
            p_det = [{"punto": k, "pares": v, "porcentaje": round(v / max(pt, 1) * 100, 1), "es_max": (v == mv and v > 0)} for k, v in curva_ord.items()]
            p_max = [k for k, v in curva_ord.items() if v == mv and v > 0]
            subs = sorted(it["sub_set"])[:3]
            out.append({
                "rank": idx, "nombre": it["nombre"],
                "subtitulo": f"{etiq}: {', '.join(subs)}" if (subs and etiq) else ", ".join(subs),
                "talla_desc": it["talla_desc"], "total_pares": pt, "total_pedidos": len(it["pedidos_set"]),
                "porcentaje": round(pt / max(tot_global, 1) * 100, 1),
                "porcentaje_relativo": round(pt / max(max_c, 1) * 100, 1),
                "curva": curva_ord, "puntos_detalle": p_det,
                "puntos_estrella": f"{' y '.join(p_max)} ({mv} prs)" if p_max else "",
            })
        return out

    tp, tg, te, tc = _top10(ag_piel, "Colores"), _top10(ag_grab, "Pieles"), _top10(ag_est, "Horma"), _top10(ag_conj, "")
    return templates.TemplateResponse(request=request, name="productos.html", context={
        "top_pieles": tp, "top_grabados": tg, "top_estilos": te, "top_conjuntos": tc,
        "totales": {"total_pares_acumulados": tot_global, "total_pedidos": len(peds_global), "lider_piel": tp[0] if tp else None, "lider_grabado": tg[0] if tg else None, "lider_estilo": te[0] if te else None, "lider_conjunto": tc[0] if tc else None},
        "anios_disponibles": [hoy_a], "filtros": {"q": q or "", "tab": tab or "todos", "anio": str(hoy_a)},
    })


class ConsultaAsistenteRequest(BaseModel):
    pregunta: str


@app.get("/asistente")
def vista_asistente(request: Request):
    return templates.TemplateResponse(request=request, name="asistente.html", context={})


@app.post("/api/asistente/consulta")
def api_asistente(request: Request, body: ConsultaAsistenteRequest):
    rest = not bool(getattr(request.state, "user", {}).get("es_admin", False))
    return asistente_ia.procesar_consulta_ia(body.pregunta, restringir_cobranza=rest)


class ReporteRequest(BaseModel):
    tipo: str = "Idea / Mejora"
    modulo: str = "General"
    usuario: str = ""
    mensaje: str


@app.post("/api/reportar")
def api_reportar(body: ReporteRequest):
    msg = (body.mensaje or "").strip()
    if not msg:
        return {"exito": False, "mensaje": "Escribe el detalle del reporte."}
    ahora = datetime.datetime.now().strftime("%d/%m/%Y %H:%M")
    with engine.begin() as conn:
        conn.execute(text("""
            INSERT INTO reportes_soporte (tipo, modulo, usuario_reporta, mensaje)
            VALUES (:t, :m, :u, :msg)
        """), {"t": body.tipo.strip(), "m": body.modulo.strip(), "u": (body.usuario or "Usuario en planta").strip(), "msg": msg})
    return {
        "exito": True, "enviado_correo": False,
        "reporte": {"fecha": ahora, "tipo": body.tipo, "modulo": body.modulo, "usuario": body.usuario or "Usuario en planta", "mensaje": msg},
        "mensaje": "Reporte guardado directamente en la tabla reportes_soporte de la base de datos.",
    }


@app.get("/api/reportes")
def api_reportes():
    with engine.connect() as conn:
        rows = conn.execute(text("SELECT fecha_registro, tipo, modulo, usuario_reporta, mensaje FROM reportes_soporte ORDER BY id_reporte DESC LIMIT 50")).fetchall()
    return [{"fecha": r[0].strftime("%d/%m/%Y %H:%M"), "tipo": r[1], "modulo": r[2], "usuario": r[3], "mensaje": r[4]} for r in rows]


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="127.0.0.1", port=APP_PORT, reload=False)
