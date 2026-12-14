@echo off
REM ═══════════════════════════════════════════════════════════════
REM  S.E.R.A — Quick Start (Windows)
REM  Starts backend + frontend in separate windows
REM ═══════════════════════════════════════════════════════════════
title S.E.R.A Launcher

echo.
echo   ███████╗███████╗██████╗  █████╗
echo   ██╔════╝██╔════╝██╔══██╗██╔══██╗
echo   ███████╗█████╗  ██████╔╝███████║
echo   ╚════██║██╔══╝  ██╔══██╗██╔══██║
echo   ███████║███████╗██║  ██║██║  ██║
echo   ╚══════╝╚══════╝╚═╝  ╚═╝╚═╝  ╚═╝
echo.
echo   Synthetic Executive ^& Responsive Assistant
echo.

REM Activate venv if present (setup.sh creates backend\.venv)
set "PYEXE=python"
if exist "backend\.venv\Scripts\activate.bat" (
    call backend\.venv\Scripts\activate.bat
    set "PYEXE=backend\.venv\Scripts\python.exe"
)

REM Start Docker services in background
echo [1/3] Starting Docker services...
docker compose up -d

REM Start backend in a new window (loopback by default; set SERA_API_TOKEN
REM before exposing beyond this machine)
echo [2/3] Starting Python backend...
start "S.E.R.A Backend" cmd /k "%PYEXE% -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --reload"

REM Start frontend in a new window
echo [3/3] Starting Next.js frontend...
start "S.E.R.A Frontend" cmd /k "cd frontend && npm run dev"

echo.
echo   Backend  -> http://localhost:8000
echo   Frontend -> http://localhost:3000
echo   API Docs -> http://localhost:8000/docs
echo.
echo   Press any key to exit launcher (services keep running)
pause > nul
