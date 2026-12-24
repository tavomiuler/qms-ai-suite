@echo off
chcp 65001 >nul
title QMS AI Document Factory - Multi-Agent Pipeline
color 1F
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -m streamlit run "app_fabrica.py" --server.port 8502
) else (
    python -m streamlit run "app_fabrica.py" --server.port 8502
)
pause
