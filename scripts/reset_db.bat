@echo off
setlocal
for %%I in ("%~dp0..") do set "PROJECT_DIR=%%~fI"
cd /d "%PROJECT_DIR%"
title Reiniciar BD - calzado_arbg
echo Aplicando 001_esquema_normalizado.sql y carga inicial...
py "%PROJECT_DIR%\database\init_db.py"
echo.
pause
