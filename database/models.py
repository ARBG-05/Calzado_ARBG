"""Modelos ORM declarativos reflejando el esquema normalizado (3FN) de calzado_arbg."""

from sqlalchemy import Boolean, Column, Date, ForeignKey, Integer, Numeric, SmallInteger, String, Text
from sqlalchemy.orm import declarative_base

Base = declarative_base()


class UsuarioSistema(Base):
    __tablename__ = "usuarios_sistema"
    id_usuario = Column(Integer, primary_key=True)
    username = Column(String(40), unique=True, nullable=False)
    nombre_completo = Column(String(100), nullable=False)
    password_hash = Column(String(180), nullable=False)
    rol = Column(String(20), nullable=False)
    es_admin = Column(Boolean, nullable=False, default=False)
    es_admin_superior = Column(Boolean, nullable=False, default=False)
    activo = Column(Boolean, nullable=False, default=True)


class Departamento(Base):
    __tablename__ = "departamentos"
    id_departamento = Column(Integer, primary_key=True)
    codigo = Column(String(25), unique=True, nullable=False)
    nombre = Column(String(60), nullable=False)
    orden_operativo = Column(SmallInteger, unique=True, nullable=False)
    es_etapa_troncal = Column(Boolean, nullable=False, default=False)
    meta_semanal_pares = Column(Integer, nullable=False, default=1000)


class Trabajador(Base):
    __tablename__ = "trabajadores"
    id_trabajador = Column(Integer, primary_key=True)
    nombre = Column(String(80), unique=True, nullable=False)
    nombre_corto = Column(String(40), nullable=False)
    slug = Column(String(80), unique=True, nullable=False)
    id_departamento_principal = Column(Integer, ForeignKey("departamentos.id_departamento"), nullable=False)
    puesto = Column(String(60), nullable=False)
    fraccion_default = Column(String(1))
    estatus = Column(String(1), nullable=False, default="A")


class Producto(Base):
    __tablename__ = "productos"
    id_producto = Column(String(20), primary_key=True)
    codigo_estilo = Column(String(30), nullable=False)
    nombre_modelo = Column(String(80), nullable=False)
    piel = Column(String(40), nullable=False)
    color_piel = Column(String(40), nullable=False)
    tubo = Column(String(40), nullable=False)
    color_tubo = Column(String(40), nullable=False)
    suela = Column(String(40), nullable=False)
    horma = Column(String(40), nullable=False)
    bordado = Column(String(40), nullable=False)
    id_talla = Column(Integer, ForeignKey("tallas.id_talla"), nullable=False)
    precio_lista = Column(Numeric(10, 2), nullable=False)
    precio_anterior = Column(Numeric(10, 2), nullable=False)


class Cliente(Base):
    __tablename__ = "clientes"
    id_cliente = Column(Integer, primary_key=True)
    codigo_contable = Column(String(30), unique=True, nullable=False)
    id_vendedor = Column(String(10), ForeignKey("vendedores.id_vendedor"), nullable=False)
    nombre = Column(String(120), nullable=False)
    ciudad = Column(String(80), nullable=False)
    estado = Column(String(60), nullable=False)
    plazo_dias = Column(Integer, nullable=False, default=30)
    activo = Column(Boolean, nullable=False, default=True)


class ReporteSoporte(Base):
    __tablename__ = "reportes_soporte"
    id_reporte = Column(Integer, primary_key=True)
    tipo = Column(String(40), nullable=False)
    modulo = Column(String(60), nullable=False)
    usuario_reporta = Column(String(80), nullable=False)
    mensaje = Column(Text, nullable=False)
    estatus = Column(String(20), nullable=False, default="REGISTRADO")
