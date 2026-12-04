"""Configuración del sistema ERP Calzado ARBG."""

import os
from dotenv import load_dotenv

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(BASE_DIR, ".env"))

DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql+psycopg://postgres:postgres@localhost:5432/calzado_arbg",
)
SECRET_KEY_AUTH = os.getenv("SECRET_KEY_AUTH", "calzado-arbg-dev-secret-key")
APP_PORT = int(os.getenv("APP_PORT", "8002"))

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-flash-latest")

FRONTEND_TEMPLATES_DIR = os.path.join(BASE_DIR, "frontend", "templates")
FRONTEND_IMAGES_DIR = os.path.join(BASE_DIR, "frontend", "imagenes")
