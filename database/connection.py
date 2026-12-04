"""Motor y pool SQLAlchemy conectado a la base de datos normalizada calzado_arbg."""

from sqlalchemy import create_engine
from config import DATABASE_URL

engine = create_engine(DATABASE_URL, pool_pre_ping=True)
