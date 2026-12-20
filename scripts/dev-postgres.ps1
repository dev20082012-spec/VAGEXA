# Starts a synthetic-only PostgreSQL cluster on 127.0.0.1:5433 with trust authentication.
# The data directory is var/pgdata and is gitignored. Do not use this for official records.

$ErrorActionPreference = "Stop"
$bin = "C:\Program Files\PostgreSQL\18\bin"
$pg = Join-Path $PSScriptRoot "..\var\pgdata"
$log = Join-Path $PSScriptRoot "..\var\pg.log"
New-Item -ItemType Directory -Force -Path (Join-Path $PSScriptRoot "..\var") | Out-Null
if (-not (Test-Path (Join-Path $pg "PG_VERSION"))) {
  & "$bin\initdb.exe" -D $pg -U vagexa --auth=trust --encoding=UTF8 --locale=C
}

function Test-Port([int]$port) {
  $client = New-Object System.Net.Sockets.TcpClient
  try {
    $client.Connect("127.0.0.1", $port)
    return $true
  } catch {
    return $false
  } finally {
    $client.Dispose()
  }
}

if (-not (Test-Port 5433)) {
  & "$bin\pg_ctl.exe" -D $pg -l $log -o "-p 5433 -h 127.0.0.1" start
  if ($LASTEXITCODE -ne 0) { throw "PostgreSQL did not start on 127.0.0.1:5433." }
}

function Ensure-Database([string]$name) {
  $found = & "$bin\psql.exe" -h 127.0.0.1 -p 5433 -U vagexa -d postgres --no-password -tAc "SELECT 1 FROM pg_database WHERE datname = '$name'"
  if ($found.Trim() -ne "1") {
    & "$bin\psql.exe" -h 127.0.0.1 -p 5433 -U vagexa -d postgres --no-password -c "CREATE DATABASE $name"
    if ($LASTEXITCODE -ne 0) { throw "Could not create database $name." }
  }
}

Ensure-Database "vagexa"
Ensure-Database "vagexa_test"
Write-Output "PostgreSQL is ready on 127.0.0.1:5433"
