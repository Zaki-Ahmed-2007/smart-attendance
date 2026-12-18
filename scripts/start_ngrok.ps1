$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
if (!(Get-Command ngrok -ErrorAction SilentlyContinue)) { throw 'ngrok was not found. Install ngrok and configure its authtoken first.' }
Write-Host 'Starting HTTPS tunnel to local Flask app on port 5000...'
ngrok http 5000
