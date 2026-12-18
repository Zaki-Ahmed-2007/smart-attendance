$ErrorActionPreference = 'Continue'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
if (Test-Path '.runtime-pids.json') {
  $p=Get-Content '.runtime-pids.json' | ConvertFrom-Json
  foreach($id in @($p.ngrok_pid,$p.backend_pid)){ if($id){Stop-Process -Id $id -Force -ErrorAction SilentlyContinue} }
  Remove-Item '.runtime-pids.json' -Force
} else { Write-Host 'No saved startup process IDs. Stop ngrok and the Flask process manually if they are still running.' }
Write-Host 'Application processes stopped. PostgreSQL was left running; no database files were deleted.'
