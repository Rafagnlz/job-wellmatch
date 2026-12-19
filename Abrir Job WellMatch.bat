@echo off
rem Abre Job WellMatch en el navegador. Doble clic en este archivo.
rem Mientras uses la app, deja esta ventana abierta; cierrala para apagarla.
title Job WellMatch - cierra esta ventana para apagarlo
cd /d "%~dp0"
echo.
echo   Abriendo Job WellMatch en tu navegador...
echo   Deja esta ventana abierta mientras lo usas. Para apagarlo, cierrala.
echo.
uv run --no-dev python -m job_scout.app
if errorlevel 1 (
  echo.
  echo   Algo fallo al abrir la app. Revisa el mensaje de arriba o ejecuta de nuevo el instalador.
  pause
)
