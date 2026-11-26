@echo off
chcp 65001 >nul
cd /d "%~dp0"

rem 模型已缓存到本地，禁止每次加载都联网校验（网络不稳会导致 bge 加载失败回退哈希）
set HF_HUB_OFFLINE=1
set USE_TF=0
set USE_FLAX=0

echo ============================================
echo   VisitCopilot - Smart Visit Workbench
echo ============================================
echo.

python --version >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python not found. Please install Python 3.11+ first.
    pause
    exit /b 1
)

echo [1/2] Checking dependencies...
python -c "import streamlit, pydantic_settings, openai, loguru, streamlit_webrtc" >nul 2>&1
if errorlevel 1 (
    echo       Missing dependencies, installing...
    python -m pip install -r requirements.txt
)

echo [2/2] Starting app, browser will open at http://localhost:8501
echo       Press Ctrl+C in this window to stop.
echo.

python -m streamlit run app.py --server.port 8501

pause
