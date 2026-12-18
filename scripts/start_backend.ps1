$ErrorActionPreference = 'Stop'
Set-Location (Split-Path -Parent $PSScriptRoot)
if (!(Test-Path '.env')) { Copy-Item '.env.example' '.env'; Write-Host 'Created .env. Edit SECRET_KEY and DATABASE_URL, then run again.' -ForegroundColor Yellow; exit 1 }
py -m pip install -r requirements.txt
py -m flask --app app db upgrade
py app.py
