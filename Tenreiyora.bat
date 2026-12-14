@echo off
setlocal EnableExtensions DisableDelayedExpansion
cd /d "%~dp0" || goto :fail
title Tenreiyora
echo [Tenreiyora] Checking runtime...
set "PYTHON=python"
set "PYARGS="
python -c "import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)" >nul 2>&1
if not errorlevel 1 goto :node
set "PYTHON=py"
set "PYARGS=-3"
py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)" >nul 2>&1
if errorlevel 1 goto :no_python
:node
node -e "process.exit(Number(process.versions.node.split('.')[0]) >= 20 ? 0 : 1)" >nul 2>&1
if errorlevel 1 goto :no_node
where npm.cmd >nul 2>&1
if errorlevel 1 goto :no_node
if exist "node_modules\.bin\tsc.cmd" if exist "node_modules\.bin\esbuild.cmd" if exist "node_modules\marked\package.json" if exist "node_modules\dompurify\package.json" if exist "node_modules\katex\package.json" goto :build
echo [Tenreiyora] Installing frontend dependencies. Internet required on first run.
call npm.cmd install --no-audit --no-fund
if errorlevel 1 goto :fail
:build
echo [Tenreiyora] Building TypeScript...
call npm.cmd run build
if errorlevel 1 goto :fail
echo [Tenreiyora] Starting local Python server. Press Ctrl+C to stop.
%PYTHON% %PYARGS% backend\server.py
if errorlevel 1 goto :fail
exit /b 0
:no_python
echo ERROR: Python 3.10+ is required. https://www.python.org/downloads/windows/
goto :fail
:no_node
echo ERROR: Node.js 20+ with npm is required. https://nodejs.org/
:fail
echo [Tenreiyora] Startup failed.
pause
exit /b 1
