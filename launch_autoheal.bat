@echo off
setlocal
cd /d "%~dp0"
echo Starting AutoHeal AI with advanced models and local Ollama.
echo Set your private operator password when prompted.
echo Your default browser will open when the dashboard is ready.
echo Keep this window open while using the dashboard. Ctrl+C stops it.
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0start_local.ps1" -Advanced -LLM -AllowLLMFallback -OpenBrowser
if errorlevel 1 (
    echo AutoHeal did not finish successfully. Review the error above.
    pause
)
endlocal

