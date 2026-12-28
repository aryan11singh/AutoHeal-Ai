# Local-only native app, with optional CPU inference and private Ollama model.
param([switch]$Advanced, [switch]$LLM)
$ErrorActionPreference='Stop'
Set-Location -LiteralPath $PSScriptRoot
$python=Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (!(Test-Path -LiteralPath $python)) { throw 'Create the project venv and install requirements first.' }
& $python -c "import fastapi,uvicorn"
if ($LASTEXITCODE -ne 0) {throw 'Install requirements-asgi.txt in .venv first.'}
if (!(Test-Path -LiteralPath 'static\react\index.html')) {throw 'React build missing. Run npm ci and npm run build in frontend.'}
if (!$env:AUTOHEAL_PASSWORD) {
    $env:AUTOHEAL_PASSWORD=[System.Net.NetworkCredential]::new('',(Read-Host 'AutoHeal operator password (12+ characters)' -AsSecureString)).Password
}
if ($env:AUTOHEAL_PASSWORD.Length -lt 12) {throw 'Operator password must be at least 12 characters.'}
$env:AUTOHEAL_DB=Join-Path $PSScriptRoot 'autoheal.db'
if ($Advanced) {
    & $python -c "import torch,xgboost,safetensors,local_bert; print('Advanced runtime ready')"
    if ($LASTEXITCODE -ne 0) {throw 'Install CPU PyTorch and requirements-advanced.txt.'}
    $env:AUTOHEAL_ADVANCED_INFERENCE='1'
} else {$env:AUTOHEAL_ADVANCED_INFERENCE='0'}
$owned=$null
try {
    if ($LLM) {
        $ollama=Get-ChildItem -LiteralPath (Join-Path $PSScriptRoot '.local-runtime\ollama') -Filter ollama.exe -File -Recurse | Select-Object -First 1
        if (!$ollama) {throw 'Portable Ollama not installed.'}
        $env:OLLAMA_HOST='127.0.0.1:11434'
        $env:OLLAMA_MODELS=Join-Path $PSScriptRoot '.local-runtime\ollama-models'
        $env:OLLAMA_NO_CLOUD='1'
        $env:AUTOHEAL_OLLAMA_URL='http://127.0.0.1:11434/api/chat'
        $env:AUTOHEAL_OLLAMA_MODEL='qwen2.5:0.5b-instruct'
        try {$null=Invoke-RestMethod 'http://127.0.0.1:11434/api/version' -TimeoutSec 2} catch {
            $previousProfile=$env:USERPROFILE
            $previousHome=$env:HOME
            $ollamaHome=Join-Path $PSScriptRoot '.local-runtime\ollama-home'
            New-Item -ItemType Directory -Path $ollamaHome -Force | Out-Null
            try {
                $env:USERPROFILE=$ollamaHome
                $env:HOME=$ollamaHome
                $owned=Start-Process -FilePath $ollama.FullName -ArgumentList 'serve' -WindowStyle Hidden -PassThru -RedirectStandardOutput '.local-runtime\ollama-out.log' -RedirectStandardError '.local-runtime\ollama-err.log'
            } finally {
                $env:USERPROFILE=$previousProfile
                $env:HOME=$previousHome
            }
        }
        $ready=$false
        for($i=0;$i -lt 40;$i++){
            try {$null=Invoke-RestMethod 'http://127.0.0.1:11434/api/version' -TimeoutSec 2;$ready=$true;break} catch {Start-Sleep -Seconds 1}
        }
        if (!$ready){throw 'Ollama service did not become ready.'}
        & $ollama.FullName show $env:AUTOHEAL_OLLAMA_MODEL | Out-Null
        if($LASTEXITCODE -ne 0){throw 'Model not installed. Pull qwen2.5:0.5b-instruct first.'}
    } else {Remove-Item Env:AUTOHEAL_OLLAMA_MODEL -ErrorAction SilentlyContinue}
    Write-Host 'AutoHeal React console: http://127.0.0.1:5050/react/'
    & $python -m uvicorn asgi:app --host 127.0.0.1 --port 5050 --workers 1 --no-proxy-headers
} finally {
    if ($owned -and !$owned.HasExited){Stop-Process -Id $owned.Id -ErrorAction SilentlyContinue}
}
