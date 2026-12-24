@echo off
chcp 65001 >nul
title QMS AI Assistant - Hybrid RAG
color 1F
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -m streamlit run "app.py" --server.port 8501
) else (
    python -m streamlit run "app.py" --server.port 8501
)
pause
