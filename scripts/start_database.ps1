$ErrorActionPreference='Stop'
if (!(Get-Command pg_isready -ErrorAction SilentlyContinue)) { throw 'pg_isready not found. Install PostgreSQL and add its bin directory to PATH.' }
$ready=$false
try { pg_isready -h 127.0.0.1 -p 5432 | Out-Null; if($LASTEXITCODE -eq 0){$ready=$true} } catch {}
if(!$ready){
  $service=Get-Service -Name 'postgresql*' -ErrorAction SilentlyContinue | Select-Object -First 1
  if($service){ if($service.Status -ne 'Running'){Start-Service -Name $service.Name; Start-Sleep -Seconds 3} }
}
pg_isready -h 127.0.0.1 -p 5432
if($LASTEXITCODE -ne 0){throw 'PostgreSQL is still unavailable. Check the Windows service, port and PostgreSQL logs.'}
Write-Host 'Local PostgreSQL is ready on 127.0.0.1:5432.' -ForegroundColor Green
