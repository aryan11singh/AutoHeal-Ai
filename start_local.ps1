# Local-only native app, with optional CPU inference and private Ollama model.
param([switch]$Advanced, [switch]$LLM, [switch]$AllowLLMFallback, [switch]$OpenBrowser)
$ErrorActionPreference='Stop'
Set-Location -LiteralPath $PSScriptRoot
$python=Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (!(Test-Path -LiteralPath $python)) { throw 'Create the project venv and install requirements first.' }
& $python -c "import fastapi,uvicorn"
if ($LASTEXITCODE -ne 0) {throw 'Install requirements-asgi.txt in .venv first.'}
if (!(Test-Path -LiteralPath 'static\react\index.html')) {throw 'React build missing. Run npm ci and npm run build in frontend.'}
if (!$env:AUTOHEAL_PASSWORD) {
    $env:AUTOHEAL_PASSWORD=[System.Net.NetworkCredential]::new('',(Read-Host 'AutoHeal local operator password (6+ characters)' -AsSecureString)).Password
}
if ($env:AUTOHEAL_PASSWORD.Length -lt 6) {throw 'Local operator password must contain at least 6 characters.'}
$env:AUTOHEAL_DB=Join-Path $PSScriptRoot 'autoheal.db'
$env:AUTOHEAL_WEB_AUTH='1'
$env:AUTOHEAL_LOCAL_SHORT_PASSWORD='1'
if ($Advanced) {
    & $python -c "import torch,xgboost,safetensors,local_bert; print('Advanced runtime ready')"
    if ($LASTEXITCODE -ne 0) {throw 'Install CPU PyTorch and requirements-advanced.txt.'}
    $env:AUTOHEAL_ADVANCED_INFERENCE='1'
} else {$env:AUTOHEAL_ADVANCED_INFERENCE='0'}
$owned=$null
$browserJob=$null
function Test-LocalOllamaModel([int]$Port, [string]$Model) {
    # Bypass machine/browser proxy settings for this loopback-only probe.
    try {
        $request=[System.Net.HttpWebRequest]::Create("http://127.0.0.1:$Port/api/tags")
        $request.Proxy=$null
        $request.AllowAutoRedirect=$false
        $request.Timeout=2000
        $request.ReadWriteTimeout=2000
        $response=$request.GetResponse()
        try {
            $reader=[System.IO.StreamReader]::new($response.GetResponseStream())
            try {$data=$reader.ReadToEnd() | ConvertFrom-Json} finally {$reader.Dispose()}
            return [bool]($data.models | Where-Object {$_.name -eq $Model} | Select-Object -First 1)
        } finally {$response.Close()}
    } catch {return $false}
}
try {
    if ($LLM) {
      try {
        $ollama=Get-ChildItem -LiteralPath (Join-Path $PSScriptRoot '.local-runtime\ollama') -Filter ollama.exe -File -Recurse | Select-Object -First 1
        if (!$ollama) {throw 'Portable Ollama not installed.'}
        $env:OLLAMA_MODELS=Join-Path $PSScriptRoot '.local-runtime\ollama-models'
        $env:OLLAMA_NO_CLOUD='1'
        $env:AUTOHEAL_OLLAMA_MODEL='qwen2.5:0.5b-instruct'
        $port=11434
        if (!(Test-LocalOllamaModel $port $env:AUTOHEAL_OLLAMA_MODEL)) {
            # Do not stop a different service occupying the default Ollama port.
            $port=11435
        }
        $env:OLLAMA_HOST="127.0.0.1:$port"
        $env:AUTOHEAL_OLLAMA_URL="http://127.0.0.1:$port/api/chat"
        Write-Host "Checking private Ollama on port $port..."
        if (!(Test-LocalOllamaModel $port $env:AUTOHEAL_OLLAMA_MODEL)) {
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
            if (Test-LocalOllamaModel $port $env:AUTOHEAL_OLLAMA_MODEL) {$ready=$true;break}
            if ($owned -and $owned.HasExited) {break}
            Start-Sleep -Seconds 1
        }
        if (!$ready){throw 'Ollama service/model did not become ready. See .local-runtime/ollama-err.log.'}
        Write-Host "Local LLM ready on port $port."
      } catch {
        if (!$AllowLLMFallback) {throw}
        Write-Warning "Local LLM unavailable: $($_.Exception.Message) Starting dashboard with advanced ML and rule-based assistance."
        Remove-Item Env:AUTOHEAL_OLLAMA_MODEL -ErrorAction SilentlyContinue
        Remove-Item Env:AUTOHEAL_OLLAMA_URL -ErrorAction SilentlyContinue
        if ($owned -and !$owned.HasExited){Stop-Process -Id $owned.Id -ErrorAction SilentlyContinue}
        $owned=$null
      }
    } else {Remove-Item Env:AUTOHEAL_OLLAMA_MODEL -ErrorAction SilentlyContinue}
    Write-Host 'AutoHeal React console: http://127.0.0.1:5050/react/'
    if ($OpenBrowser) {
        $browserJob=Start-Job -ScriptBlock {
            for ($attempt=0; $attempt -lt 60; $attempt++) {
                try {
                    $probe=[System.Net.HttpWebRequest]::Create('http://127.0.0.1:5050/healthz?ready=1')
                    $probe.Proxy=$null
                    $probe.AllowAutoRedirect=$false
                    $probe.Timeout=1000
                    $res=$probe.GetResponse()
                    try {$ready=([int]$res.StatusCode -eq 200)} finally {$res.Close()}
                    if ($ready) {Start-Process 'http://127.0.0.1:5050/react/'; break}
                } catch {}
                Start-Sleep -Seconds 1
            }
        }
    }
    & $python -m uvicorn asgi:app --host 127.0.0.1 --port 5050 --workers 1 --no-proxy-headers
} finally {
    if ($browserJob) {Stop-Job $browserJob -ErrorAction SilentlyContinue; Remove-Job $browserJob -ErrorAction SilentlyContinue}
    if ($owned -and !$owned.HasExited){Stop-Process -Id $owned.Id -ErrorAction SilentlyContinue}
}

