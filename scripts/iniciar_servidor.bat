@echo off
setlocal
for %%I in ("%~dp0..") do set "PROJECT_DIR=%%~fI"
cd /d "%PROJECT_DIR%"
title Servidor - Calzado ARBG (Puerto 8002)
echo ============================================================
echo   INICIANDO CALZADO ARBG - ERP FABRIL (PUERTO 8002)
echo ============================================================
echo   BD: calzado_arbg (Esquema Normalizado 3FN)
echo   URL: http://127.0.0.1:8002
echo.
py -m uvicorn main:app --host 127.0.0.1 --port 8002
pause
