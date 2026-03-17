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

REM Activate venv if present
if exist "venv\Scripts\activate.bat" (
    call venv\Scripts\activate.bat
)

REM Start Docker services in background
echo [1/3] Starting Docker services...
docker compose up -d

REM Start backend in a new window
echo [2/3] Starting Python backend...
start "S.E.R.A Backend" cmd /k "python -m uvicorn backend.main:app --host 0.0.0.0 --port 8000 --reload"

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
