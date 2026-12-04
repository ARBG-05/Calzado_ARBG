-- ============================================================================
-- MIGRACIÓN 001: ESQUEMA NORMALIZADO (3FN) — CALZADO ARBG
-- Diseño relacional limpio en Tercera Forma Normal (17 tablas y 3 vistas SQL).
-- ============================================================================

DROP VIEW IF EXISTS vw_comparacion_semanal CASCADE;
DROP VIEW IF EXISTS vw_cartera_clientes CASCADE;
DROP VIEW IF EXISTS vw_estado_cuenta_notas CASCADE;

DROP TABLE IF EXISTS reportes_soporte CASCADE;
DROP TABLE IF EXISTS pagos_cliente CASCADE;
DROP TABLE IF EXISTS partidas_venta CASCADE;
DROP TABLE IF EXISTS notas_venta CASCADE;
DROP TABLE IF EXISTS produccion_diaria CASCADE;
DROP TABLE IF EXISTS semanas_fabriles CASCADE;
DROP TABLE IF EXISTS avances_lote CASCADE;
DROP TABLE IF EXISTS lote_tallas CASCADE;
DROP TABLE IF EXISTS lotes_produccion CASCADE;
DROP TABLE IF EXISTS pedidos CASCADE;
DROP TABLE IF EXISTS clientes CASCADE;
DROP TABLE IF EXISTS vendedores CASCADE;
DROP TABLE IF EXISTS productos CASCADE;
DROP TABLE IF EXISTS tallas CASCADE;
DROP TABLE IF EXISTS trabajadores CASCADE;
DROP TABLE IF EXISTS departamentos CASCADE;
DROP TABLE IF EXISTS usuarios_sistema CASCADE;

-- 1. USUARIOS Y CONTROL DE ACCESO (RBAC)
CREATE TABLE usuarios_sistema (
    id_usuario SERIAL PRIMARY KEY,
    username VARCHAR(40) NOT NULL UNIQUE,
    nombre_completo VARCHAR(100) NOT NULL,
    password_hash VARCHAR(180) NOT NULL,
    rol VARCHAR(20) NOT NULL CHECK (rol IN ('admin_superior', 'admin', 'usuario')),
    es_admin BOOLEAN NOT NULL DEFAULT FALSE,
    es_admin_superior BOOLEAN NOT NULL DEFAULT FALSE,
    activo BOOLEAN NOT NULL DEFAULT TRUE,
    creado_en TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- 2. CATÁLOGO DE DEPARTAMENTOS PRODUCTIVOS (orden operativo real)
CREATE TABLE departamentos (
    id_departamento INTEGER PRIMARY KEY,
    codigo VARCHAR(25) NOT NULL UNIQUE,
    nombre VARCHAR(60) NOT NULL,
    orden_operativo SMALLINT NOT NULL UNIQUE,
    es_etapa_troncal BOOLEAN NOT NULL DEFAULT FALSE,
    avance_unidad BOOLEAN NOT NULL DEFAULT TRUE,
    imprime_etiquetas BOOLEAN NOT NULL DEFAULT FALSE,
    meta_semanal_pares INTEGER NOT NULL DEFAULT 1000 CHECK (meta_semanal_pares > 0)
);

-- 3. CATÁLOGO DE TRABAJADORES DE PLANTA
CREATE TABLE trabajadores (
    id_trabajador SERIAL PRIMARY KEY,
    nombre VARCHAR(80) NOT NULL UNIQUE,
    nombre_corto VARCHAR(40) NOT NULL,
    slug VARCHAR(80) NOT NULL UNIQUE,
    id_departamento_principal INTEGER NOT NULL REFERENCES departamentos(id_departamento),
    puesto VARCHAR(60) NOT NULL DEFAULT 'Operador de Línea',
    fraccion_default CHAR(1) CHECK (fraccion_default IN ('A', 'B', 'C') OR fraccion_default IS NULL),
    tipo_pago VARCHAR(20) NOT NULL DEFAULT 'DESTAJO' CHECK (tipo_pago IN ('DESTAJO', 'SUELDO')),
    sueldo NUMERIC(10, 2) NOT NULL DEFAULT 0.00,
    fecha_ingreso DATE NOT NULL,
    estatus CHAR(1) NOT NULL DEFAULT 'A' CHECK (estatus IN ('A', 'B'))
);

-- 4. CATÁLOGO DE TALLAS
CREATE TABLE tallas (
    id_talla SERIAL PRIMARY KEY,
    descripcion VARCHAR(50) NOT NULL UNIQUE,
    punto_inicial NUMERIC(4, 1) NOT NULL,
    num_puntos SMALLINT NOT NULL CHECK (num_puntos BETWEEN 1 AND 20),
    medios_puntos BOOLEAN NOT NULL DEFAULT TRUE,
    tipo VARCHAR(30) NOT NULL DEFAULT 'BOTA'
);

-- 5. PRODUCTOS (reemplaza c1..c10 y cadenas concatenadas)
CREATE TABLE productos (
    id_producto VARCHAR(20) PRIMARY KEY,
    codigo_estilo VARCHAR(30) NOT NULL,
    nombre_modelo VARCHAR(80) NOT NULL,
    piel VARCHAR(40) NOT NULL,
    color_piel VARCHAR(40) NOT NULL,
    tubo VARCHAR(40) NOT NULL DEFAULT 'PIEL',
    color_tubo VARCHAR(40) NOT NULL DEFAULT 'NEGRO',
    suela VARCHAR(40) NOT NULL,
    horma VARCHAR(40) NOT NULL,
    bordado VARCHAR(40) NOT NULL DEFAULT 'LISO / SIN BORDADO',
    id_talla INTEGER NOT NULL REFERENCES tallas(id_talla),
    precio_lista NUMERIC(10, 2) NOT NULL CHECK (precio_lista > 0),
    precio_anterior NUMERIC(10, 2) NOT NULL DEFAULT 0.00,
    observaciones VARCHAR(200) NOT NULL DEFAULT ''
);

-- 6. VENDEDORES Y CLIENTES (separa código contable, ciudad, estado y vendedor FK)
CREATE TABLE vendedores (
    id_vendedor VARCHAR(10) PRIMARY KEY,
    codigo_serie CHAR(1) NOT NULL UNIQUE,
    nombre VARCHAR(80) NOT NULL,
    activo BOOLEAN NOT NULL DEFAULT TRUE
);

CREATE TABLE clientes (
    id_cliente SERIAL PRIMARY KEY,
    codigo_contable VARCHAR(30) NOT NULL UNIQUE,
    id_vendedor VARCHAR(10) NOT NULL REFERENCES vendedores(id_vendedor),
    nombre VARCHAR(120) NOT NULL,
    direccion VARCHAR(160) NOT NULL DEFAULT '',
    ciudad VARCHAR(80) NOT NULL,
    estado VARCHAR(60) NOT NULL,
    codigo_postal VARCHAR(10) NOT NULL DEFAULT '',
    rfc VARCHAR(15) NOT NULL DEFAULT '',
    telefono VARCHAR(25) NOT NULL DEFAULT '',
    email VARCHAR(100) NOT NULL DEFAULT '',
    paqueteria VARCHAR(80) NOT NULL DEFAULT 'ENVÍO DIRECTO',
    plazo_dias INTEGER NOT NULL DEFAULT 30 CHECK (plazo_dias >= 0),
    fecha_registro DATE NOT NULL,
    activo BOOLEAN NOT NULL DEFAULT TRUE
);

-- 7. PEDIDOS, LOTES Y CURVA DE TALLAS EN 1FN (elimina p1..p20)
CREATE TABLE pedidos (
    id_pedido SERIAL PRIMARY KEY,
    folio VARCHAR(25) NOT NULL UNIQUE,
    su_pedido VARCHAR(40) NOT NULL DEFAULT '',
    id_cliente INTEGER NOT NULL REFERENCES clientes(id_cliente),
    fecha_pedido DATE NOT NULL,
    fecha_entrega_pactada DATE NOT NULL,
    observaciones VARCHAR(250) NOT NULL DEFAULT ''
);

CREATE TABLE lotes_produccion (
    id_lote SERIAL PRIMARY KEY,
    num_orden VARCHAR(20) NOT NULL UNIQUE,
    id_pedido INTEGER NOT NULL REFERENCES pedidos(id_pedido),
    id_producto VARCHAR(20) NOT NULL REFERENCES productos(id_producto),
    id_talla INTEGER NOT NULL REFERENCES tallas(id_talla),
    programa VARCHAR(10) NOT NULL DEFAULT '',
    lote_num INTEGER NOT NULL DEFAULT 0,
    cantidad_pares INTEGER NOT NULL CHECK (cantidad_pares > 0),
    id_departamento_actual INTEGER REFERENCES departamentos(id_departamento),
    estatus VARCHAR(20) NOT NULL CHECK (estatus IN ('PEDIDO', 'EN_PROCESO', 'TERMINADO', 'FACTURADO', 'CANCELADO')),
    fecha_orden DATE,
    fecha_actualizacion DATE NOT NULL
);

CREATE TABLE lote_tallas (
    id_lote INTEGER NOT NULL REFERENCES lotes_produccion(id_lote) ON DELETE CASCADE,
    punto VARCHAR(8) NOT NULL,
    pares INTEGER NOT NULL CHECK (pares > 0),
    PRIMARY KEY (id_lote, punto)
);

-- 8. AVANCES HISTÓRICOS POR DEPARTAMENTO
CREATE TABLE avances_lote (
    id_avance SERIAL PRIMARY KEY,
    id_lote INTEGER NOT NULL REFERENCES lotes_produccion(id_lote) ON DELETE CASCADE,
    id_departamento INTEGER NOT NULL REFERENCES departamentos(id_departamento),
    fecha_entrada DATE NOT NULL,
    fecha_salida DATE,
    dias_en_depto SMALLINT NOT NULL DEFAULT 1 CHECK (dias_en_depto >= 0),
    UNIQUE (id_lote, id_departamento)
);

-- 9. SEMANAS FABRILES (Jueves -> Miércoles) Y PRODUCCIÓN DIARIA ATÓMICA
CREATE TABLE semanas_fabriles (
    id_semana SERIAL PRIMARY KEY,
    anio SMALLINT NOT NULL,
    semana_num SMALLINT NOT NULL,
    semana_cod VARCHAR(12) NOT NULL,
    mes_num SMALLINT NOT NULL CHECK (mes_num BETWEEN 1 AND 12),
    mes_nombre VARCHAR(20) NOT NULL,
    fecha_inicio_jue DATE NOT NULL,
    fecha_fin_mie DATE NOT NULL,
    meta_semanal_pares INTEGER NOT NULL DEFAULT 1000,
    cerrada BOOLEAN NOT NULL DEFAULT TRUE,
    UNIQUE (anio, semana_num)
);

CREATE TABLE produccion_diaria (
    id_registro SERIAL PRIMARY KEY,
    fecha DATE NOT NULL,
    id_semana INTEGER NOT NULL REFERENCES semanas_fabriles(id_semana),
    id_departamento INTEGER NOT NULL REFERENCES departamentos(id_departamento),
    id_trabajador INTEGER NOT NULL REFERENCES trabajadores(id_trabajador),
    fraccion CHAR(1) CHECK (fraccion IN ('A', 'B', 'C') OR fraccion IS NULL),
    pares INTEGER NOT NULL CHECK (pares > 0)
);

-- 10. VENTAS, PARTIDAS Y COBRANZA DE CLIENTES
CREATE TABLE notas_venta (
    id_nota SERIAL PRIMARY KEY,
    folio VARCHAR(30) NOT NULL UNIQUE,
    id_cliente INTEGER NOT NULL REFERENCES clientes(id_cliente),
    id_vendedor VARCHAR(10) NOT NULL REFERENCES vendedores(id_vendedor),
    id_semana INTEGER NOT NULL REFERENCES semanas_fabriles(id_semana),
    fecha_emision DATE NOT NULL,
    fecha_vencimiento DATE NOT NULL,
    descuento_monto NUMERIC(12, 2) NOT NULL DEFAULT 0.00,
    comision_monto NUMERIC(12, 2) NOT NULL DEFAULT 0.00,
    observaciones VARCHAR(200) NOT NULL DEFAULT '',
    cancelada BOOLEAN NOT NULL DEFAULT FALSE
);

CREATE TABLE partidas_venta (
    id_partida SERIAL PRIMARY KEY,
    id_nota INTEGER NOT NULL REFERENCES notas_venta(id_nota) ON DELETE CASCADE,
    id_lote INTEGER NOT NULL REFERENCES lotes_produccion(id_lote),
    cantidad_pares INTEGER NOT NULL CHECK (cantidad_pares > 0),
    precio_unitario NUMERIC(10, 2) NOT NULL CHECK (precio_unitario >= 0),
    importe NUMERIC(12, 2) GENERATED ALWAYS AS (cantidad_pares * precio_unitario) STORED
);

CREATE TABLE pagos_cliente (
    id_pago SERIAL PRIMARY KEY,
    id_nota INTEGER REFERENCES notas_venta(id_nota) ON DELETE SET NULL,
    id_cliente INTEGER NOT NULL REFERENCES clientes(id_cliente),
    id_semana INTEGER NOT NULL REFERENCES semanas_fabriles(id_semana),
    fecha_pago DATE NOT NULL,
    monto NUMERIC(12, 2) NOT NULL CHECK (monto > 0),
    cuenta_destino VARCHAR(40) NOT NULL DEFAULT 'BANCO BBVA',
    referencia VARCHAR(60) NOT NULL DEFAULT '',
    es_anticipo BOOLEAN NOT NULL DEFAULT FALSE
);

-- 11. REPORTES DE SOPORTE EN BD (reemplaza JSON local)
CREATE TABLE reportes_soporte (
    id_reporte SERIAL PRIMARY KEY,
    fecha_registro TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    tipo VARCHAR(40) NOT NULL,
    modulo VARCHAR(60) NOT NULL,
    usuario_reporta VARCHAR(80) NOT NULL,
    mensaje TEXT NOT NULL,
    estatus VARCHAR(20) NOT NULL DEFAULT 'REGISTRADO'
);

-- ÍNDICES ANALÍTICOS
CREATE INDEX idx_lotes_estatus ON lotes_produccion(estatus);
CREATE INDEX idx_lotes_pedido ON lotes_produccion(id_pedido);
CREATE INDEX idx_prod_diaria_fecha ON produccion_diaria(fecha);
CREATE INDEX idx_prod_diaria_trab ON produccion_diaria(id_trabajador);
CREATE INDEX idx_notas_cliente ON notas_venta(id_cliente);
CREATE INDEX idx_pagos_semana ON pagos_cliente(id_semana);

-- VISTAS ANALÍTICAS DE SOLO LECTURA
CREATE VIEW vw_estado_cuenta_notas AS
WITH tot_partidas AS (
    SELECT id_nota,
           COALESCE(SUM(cantidad_pares), 0) AS pares_total,
           COALESCE(SUM(importe), 0)::NUMERIC(12,2) AS total_venta
    FROM partidas_venta
    GROUP BY id_nota
),
tot_pagos AS (
    SELECT id_nota,
           COALESCE(SUM(monto), 0)::NUMERIC(12,2) AS total_pagado,
           MAX(fecha_pago) AS ultima_fecha_pago
    FROM pagos_cliente
    WHERE id_nota IS NOT NULL
    GROUP BY id_nota
)
SELECT
    nv.id_nota,
    nv.folio,
    nv.id_cliente,
    nv.id_vendedor,
    nv.id_semana,
    nv.fecha_emision,
    nv.fecha_vencimiento,
    nv.descuento_monto,
    nv.comision_monto,
    nv.observaciones,
    nv.cancelada,
    COALESCE(tp.pares_total, 0) AS pares_total,
    COALESCE(tp.total_venta, 0.00)::NUMERIC(12,2) AS total_venta,
    COALESCE(pg.total_pagado, 0.00)::NUMERIC(12,2) AS total_pagado,
    pg.ultima_fecha_pago,
    GREATEST(COALESCE(tp.total_venta, 0) - COALESCE(pg.total_pagado, 0) - nv.descuento_monto, 0)::NUMERIC(12,2) AS saldo_pendiente,
    CASE
        WHEN nv.cancelada THEN 'CANCELADA'
        WHEN GREATEST(COALESCE(tp.total_venta, 0) - COALESCE(pg.total_pagado, 0) - nv.descuento_monto, 0) <= 0.05
            THEN CASE WHEN nv.descuento_monto > 0 THEN 'PAGADA C/DESC' ELSE 'PAGADA' END
        WHEN COALESCE(pg.total_pagado, 0) > 0 THEN 'ABONO PARCIAL'
        ELSE 'PENDIENTE'
    END AS estatus_nota
FROM notas_venta nv
LEFT JOIN tot_partidas tp ON tp.id_nota = nv.id_nota
LEFT JOIN tot_pagos pg ON pg.id_nota = nv.id_nota;

CREATE VIEW vw_cartera_clientes AS
WITH resumen_notas AS (
    SELECT
        id_cliente,
        COUNT(*) AS total_notas,
        COUNT(*) FILTER (WHERE saldo_pendiente > 0.05 AND NOT cancelada) AS notas_pendientes,
        COALESCE(SUM(total_venta) FILTER (WHERE NOT cancelada), 0)::NUMERIC(12,2) AS total_vendido,
        COALESCE(SUM(total_pagado) FILTER (WHERE NOT cancelada), 0)::NUMERIC(12,2) AS total_pagado,
        COALESCE(SUM(descuento_monto) FILTER (WHERE NOT cancelada), 0)::NUMERIC(12,2) AS total_descuento,
        COALESCE(SUM(comision_monto) FILTER (WHERE NOT cancelada), 0)::NUMERIC(12,2) AS total_comision,
        COALESCE(SUM(saldo_pendiente) FILTER (WHERE NOT cancelada), 0)::NUMERIC(12,2) AS saldo_pendiente
    FROM vw_estado_cuenta_notas
    GROUP BY id_cliente
),
resumen_pedidos AS (
    SELECT
        p.id_cliente,
        COUNT(DISTINCT p.id_pedido) AS total_pedidos,
        COALESCE(SUM(l.cantidad_pares) FILTER (WHERE l.estatus != 'CANCELADO'), 0) AS total_pares
    FROM pedidos p
    LEFT JOIN lotes_produccion l ON l.id_pedido = p.id_pedido
    GROUP BY p.id_cliente
)
SELECT
    c.id_cliente,
    c.codigo_contable,
    c.nombre,
    c.ciudad,
    c.estado,
    c.direccion,
    c.codigo_postal,
    c.rfc,
    c.telefono,
    c.email,
    c.paqueteria,
    c.plazo_dias,
    v.id_vendedor,
    v.codigo_serie AS vendedor_codigo,
    COALESCE(rn.total_notas, 0) AS total_notas,
    COALESCE(rn.notas_pendientes, 0) AS notas_pendientes,
    COALESCE(rn.total_vendido, 0.00) AS total_vendido,
    COALESCE(rn.total_pagado, 0.00) AS total_pagado,
    COALESCE(rn.total_descuento, 0.00) AS total_descuento,
    COALESCE(rn.total_comision, 0.00) AS total_comision,
    COALESCE(rn.saldo_pendiente, 0.00) AS saldo_pendiente,
    COALESCE(rp.total_pedidos, 0) AS total_pedidos,
    COALESCE(rp.total_pares, 0) AS total_pares
FROM clientes c
JOIN vendedores v ON v.id_vendedor = c.id_vendedor
LEFT JOIN resumen_notas rn ON rn.id_cliente = c.id_cliente
LEFT JOIN resumen_pedidos rp ON rp.id_cliente = c.id_cliente;

CREATE VIEW vw_comparacion_semanal AS
WITH sal AS (
    SELECT
        nv.id_semana,
        COUNT(DISTINCT nv.id_nota) AS notas_salidas,
        COALESCE(SUM(pv.cantidad_pares), 0) AS pares_salidos,
        COALESCE(SUM(pv.importe), 0)::NUMERIC(12,2) AS monto_salio
    FROM notas_venta nv
    JOIN partidas_venta pv ON pv.id_nota = nv.id_nota
    WHERE NOT nv.cancelada
    GROUP BY nv.id_semana
),
ing AS (
    SELECT
        pc.id_semana,
        COUNT(*) AS depositos,
        COALESCE(SUM(pc.monto), 0)::NUMERIC(12,2) AS monto_entro
    FROM pagos_cliente pc
    GROUP BY pc.id_semana
)
SELECT
    sf.id_semana,
    sf.anio,
    sf.semana_num,
    sf.semana_cod,
    sf.mes_num,
    sf.mes_nombre,
    sf.fecha_inicio_jue,
    sf.fecha_fin_mie,
    sf.cerrada,
    COALESCE(sal.notas_salidas, 0) AS notas_salidas,
    COALESCE(sal.pares_salidos, 0) AS pares_salidos,
    COALESCE(sal.monto_salio, 0.00) AS monto_salio,
    COALESCE(ing.depositos, 0) AS depositos,
    COALESCE(ing.monto_entro, 0.00) AS monto_entro,
    (COALESCE(ing.monto_entro, 0.00) - COALESCE(sal.monto_salio, 0.00))::NUMERIC(12,2) AS diferencia
FROM semanas_fabriles sf
LEFT JOIN sal ON sal.id_semana = sf.id_semana
LEFT JOIN ing ON ing.id_semana = sf.id_semana;
