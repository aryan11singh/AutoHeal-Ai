param([switch]$RealModels)
$ErrorActionPreference='Stop'
Set-Location -LiteralPath $PSScriptRoot
$python=Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (!(Test-Path -LiteralPath $python)){throw 'Project venv missing.'}
& $python -c "import fastapi,httpx,authlib,playwright"
if($LASTEXITCODE -ne 0){throw 'Install requirements-asgi.txt and requirements-browser.txt.'}
if($RealModels){$env:AUTOHEAL_TEST_ADVANCED='1'}else{$env:AUTOHEAL_TEST_ADVANCED='0'}
Push-Location frontend
try {npm run build;if($LASTEXITCODE -ne 0){throw 'React build failed.'};npm audit;if($LASTEXITCODE -ne 0){throw 'Frontend dependency audit failed.'}}
finally{Pop-Location}
& $python -m unittest discover -s tests -v
if($LASTEXITCODE -ne 0){throw 'Regression tests failed.'}
$env:AUTOHEAL_BROWSER_CHANNEL='chrome'
& $python react_acceptance.py
if($LASTEXITCODE -ne 0){throw 'React browser acceptance failed.'}
& $python web_auth_acceptance.py
if($LASTEXITCODE -ne 0){throw 'Web authentication browser acceptance failed.'}
& $python native_load_acceptance.py
if($LASTEXITCODE -ne 0){throw 'Native load acceptance failed.'}
if($RealModels){& $python local_model_acceptance.py;if($LASTEXITCODE -ne 0){throw 'Actual local model integration failed.'}}
Write-Host 'Local verification completed.'

