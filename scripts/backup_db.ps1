$ErrorActionPreference='Stop'
$root=Split-Path -Parent $PSScriptRoot;Set-Location $root
if(!(Test-Path '.env')){throw '.env missing'}
$dbUrl=(Get-Content '.env'|Where-Object{$_ -match '^DATABASE_URL='}|Select-Object -First 1) -replace '^DATABASE_URL=',''
if($dbUrl -notmatch '^postgresql\+psycopg://([^:]+):([^@]+)@([^:/]+)(?::(\d+))?/([^?]+)') {throw 'DATABASE_URL format not recognised; use a standard local PostgreSQL URL.'}
$user=$Matches[1];$pass=$Matches[2];$host=$Matches[3];$port=if($Matches[4]){$Matches[4]}else{'5432'};$database=$Matches[5]
$env:PGPASSWORD=$pass;$dir=Join-Path $root 'backups';New-Item -ItemType Directory -Force $dir|Out-Null;$file=Join-Path $dir ("smart_attendance_{0}.dump" -f (Get-Date -Format 'yyyyMMdd_HHmmss'))
pg_dump -Fc -h $host -p $port -U $user -d $database -f $file
Write-Host "Backup saved: $file"
