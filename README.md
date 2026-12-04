# Calzado ARBG — Sistema ERP Fabril y Control de Producción

Aplicación web **FastAPI + PostgreSQL (3FN) + Tailwind CSS + Chart.js** para la gestión integral de una planta de fabricación de calzado: seguimiento de lotes por departamento, producción diaria por operador, análisis de cuellos de botella, simulación estocástica Monte Carlo, cartera de clientes, notas de remisión, comparativa financiera semanal y asistente analítico con control de acceso por roles (RBAC).

---

## Arquitectura del Proyecto

```text
Calzado_ARBG/
├── config.py                           # Variables de entorno y rutas de frontend
├── main.py                             # Servidor FastAPI, autenticación PBKDF2/HMAC y rutas web/API
├── requirements.txt                    # Dependencias de Python
├── database/
│   ├── connection.py                   # Motor y pool SQLAlchemy conectado a PostgreSQL
│   ├── models.py                       # Modelos ORM declarativos del esquema 3FN
│   ├── init_db.py                      # Script de migración y carga inicial en PostgreSQL
│   └── migrations/
│       └── 001_esquema_normalizado.sql # Esquema DDL normalizado (17 tablas + 3 vistas SQL)
├── services/
│   ├── produccion_service.py           # Producción diaria, radar departamental y rendimiento semanal
│   ├── cartera_service.py              # Cartera de clientes, estados de cuenta y cobranza
│   ├── comparacion_service.py          # Comparativa semanal salidas vs. ingresos
│   ├── simulacion_produccion.py        # Simulador Monte Carlo de capacidad y entregas
│   └── asistente_ia.py                 # Asistente analítico SQL y Text-to-SQL opcional
├── frontend/
│   ├── imagenes/                       # Logo oficial Calzado ARBG, favicons adaptativos e íconos PWA
│   └── templates/                      # 14 vistas Jinja2 + Tailwind CSS en paleta azul corporativa
└── scripts/
    ├── iniciar_servidor.bat            # Arranque rápido del servidor local (puerto 8002)
    └── reset_db.bat                    # Reinicio completo de esquema y datos iniciales
```

---

## Esquema de Base de Datos (`calzado_arbg`)

El modelo relacional se encuentra normalizado hasta **Tercera Forma Normal (3FN)**:

- **Catálogos base**: `usuarios_sistema`, `departamentos`, `trabajadores`, `tallas`, `productos`, `vendedores`, `clientes`.
- **Calendario y piso**: `semanas_fabriles`, `produccion_diaria`, `pedidos`, `lotes_produccion`, `lote_tallas` (curvas de puntos atómicas), `avances_lote`.
- **Comercial y soporte**: `notas_venta`, `partidas_venta`, `pagos_cliente`, `reportes_soporte`.
- **Vistas analíticas**: `vw_estado_cuenta_notas`, `vw_cartera_clientes`, `vw_comparacion_semanal`.

---

## Requisitos e Instalación Local

1. **Requisitos**: Python 3.10+ y PostgreSQL local en ejecución.
2. **Instalar dependencias**:
   ```bash
   pip install -r requirements.txt
   ```
3. **Configurar variables de entorno**:
   ```bash
   copy .env.example .env
   ```
   Edita `.env` con el usuario y contraseña de tu instancia PostgreSQL apuntando a la base `calzado_arbg`.
4. **Crear la base de datos, tablas y carga inicial**:
   ```bash
   python database/init_db.py
   ```
5. **Iniciar la aplicación**:
   ```bash
   python -m uvicorn main:app --host 127.0.0.1 --port 8002
   ```
   Abre `http://127.0.0.1:8002` en tu navegador.

---

## Perfiles de Acceso (RBAC)

| Perfil | Usuario | Contraseña | Alcance |
| :--- | :--- | :--- | :--- |
| **Dirección (Admin Superior)** | `Admin Superior` | `arbg_dir_2026` | Acceso total (incluye Simulación y Comparativa Financiera) |
| **Administración** | `Admin` | `arbg_adm_2026` | Producción, Avances, Cartera de Clientes y Remisiones |
| **Operación** | `Usuario` | `arbg_op_2026` | Módulos operativos de planta (restringe finanzas) |
