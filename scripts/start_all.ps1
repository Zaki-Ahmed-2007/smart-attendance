$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
if (!(Test-Path '.env')) { Copy-Item '.env.example' '.env'; throw 'Created .env. Configure SECRET_KEY and DATABASE_URL, then run again.' }
$envLines = Get-Content '.env' | Where-Object { $_ -match '^\s*[^#][^=]*=' }
foreach ($line in $envLines) { $parts=$line -split '=',2; [Environment]::SetEnvironmentVariable($parts[0].Trim(),$parts[1].Trim(),'Process') }
& (Join-Path $PSScriptRoot 'start_database.ps1')
py -m pip install -r requirements.txt
py -m flask --app app db upgrade
$backend = Start-Process -FilePath 'py' -ArgumentList 'app.py' -WorkingDirectory $root -PassThru -WindowStyle Minimized
$ready=$false
for($i=0;$i -lt 30;$i++){ Start-Sleep -Seconds 1; try { $h=Invoke-RestMethod 'http://127.0.0.1:5000/health' -TimeoutSec 2; if($h.status -eq 'ok'){$ready=$true;break} } catch {} }
if(!$ready){ if(!$backend.HasExited){Stop-Process -Id $backend.Id -Force}; throw 'Backend did not become healthy. Check PostgreSQL and application logs.' }
if (!(Get-Command ngrok -ErrorAction SilentlyContinue)) { Stop-Process -Id $backend.Id -Force; throw 'ngrok is not installed or not on PATH.' }
$ngrok=Start-Process -FilePath 'ngrok' -ArgumentList 'http 5000 --log stdout' -WorkingDirectory $root -PassThru -WindowStyle Minimized
$public=''
for($i=0;$i -lt 25;$i++){ Start-Sleep -Seconds 1; try{$t=Invoke-RestMethod 'http://127.0.0.1:4040/api/tunnels' -TimeoutSec 2; $public=($t.tunnels | Where-Object {$_.proto -eq 'https'} | Select-Object -First 1).public_url;if($public){break}}catch{} }
if(!$public){Stop-Process -Id $ngrok.Id -Force -ErrorAction SilentlyContinue;Stop-Process -Id $backend.Id -Force;throw 'ngrok tunnel did not become ready. Check ngrok authtoken and dashboard.'}
@{backend_pid=$backend.Id;ngrok_pid=$ngrok.Id;public_url=$public} | ConvertTo-Json | Set-Content '.runtime-pids.json'
Write-Host "Local URL : http://127.0.0.1:5000" -ForegroundColor Green
Write-Host "Public URL: $public" -ForegroundColor Green
Write-Host 'Camera access on phones requires the public HTTPS URL. Keep this computer and both services running.'
