@echo off
setlocal
for %%I in ("%~dp0..") do set "PROJECT_DIR=%%~fI"
cd /d "%PROJECT_DIR%"
title Servidor - Calzado ARBG (Puerto 8002)
echo ============================================================
echo   INICIANDO CALZADO ARBG - ERP FABRIL (PUERTO 8002)
echo ============================================================
echo   BD: calzado_arbg (Esquema Normalizado 3FN)
echo   Local: http://127.0.0.1:8002  ^|  Red/VPN: http://^<IP^>:8002
echo.
py -m uvicorn main:app --host 0.0.0.0 --port 8002
pause
