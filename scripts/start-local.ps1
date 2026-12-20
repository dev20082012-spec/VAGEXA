# Starts the synthetic local stack: PostgreSQL, migrations, demo case, API, and web app.
# Reads .env. Does not print the bootstrap password. Do not use this for official records.

$ErrorActionPreference = "Stop"
$root = Resolve-Path (Join-Path $PSScriptRoot "..")
Set-Location $root

function Import-DotEnv([string]$path) {
  if (-not (Test-Path $path)) {
    throw "Copy .env.example to .env and set VAGEXA_BOOTSTRAP_PASSWORD before starting."
  }
  Get-Content $path | ForEach-Object {
    $line = $_.Trim()
    if (-not $line -or $line.StartsWith("#") -or $line -notmatch "=") { return }
    $name, $value = $line.Split("=", 2)
    Set-Item -Path "Env:$($name.Trim())" -Value $value
  }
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

Import-DotEnv (Join-Path $root ".env")
if (-not $env:VAGEXA_DATABASE_URL) {
  $env:VAGEXA_DATABASE_URL = "postgresql+psycopg://vagexa@127.0.0.1:5433/vagexa"
}
if (-not $env:VAGEXA_DATA_MODE) { $env:VAGEXA_DATA_MODE = "synthetic" }
if (-not $env:VAGEXA_COOKIE_SECURE) { $env:VAGEXA_COOKIE_SECURE = "false" }
if (-not $env:VAGEXA_CORS_ORIGINS) { $env:VAGEXA_CORS_ORIGINS = "http://127.0.0.1:5173" }
if (-not $env:VAGEXA_ENVIRONMENT) { $env:VAGEXA_ENVIRONMENT = "local" }
if (-not $env:VAGEXA_WORKER_INLINE) { $env:VAGEXA_WORKER_INLINE = "true" }

& (Join-Path $PSScriptRoot "dev-postgres.ps1")
if ($LASTEXITCODE -ne 0) { throw "PostgreSQL is not ready." }

Push-Location (Join-Path $root "backend")
python -m alembic upgrade head
if ($LASTEXITCODE -ne 0) { throw "Alembic upgrade failed." }

$existing = & "C:\Program Files\PostgreSQL\18\bin\psql.exe" -h 127.0.0.1 -p 5433 -U vagexa -d vagexa --no-password -tAc "SELECT 1 FROM users WHERE username = '$($env:VAGEXA_BOOTSTRAP_USERNAME)'"
if (-not $existing.Trim()) {
  python -m vagexa.bootstrap
  if ($LASTEXITCODE -ne 0) { throw "Bootstrap failed." }
}
python -m vagexa.demo_seed --username $env:VAGEXA_BOOTSTRAP_USERNAME
if ($LASTEXITCODE -ne 0) { throw "Demo seed failed." }
python -m vagexa.library_seed --username $env:VAGEXA_BOOTSTRAP_USERNAME
if ($LASTEXITCODE -ne 0) { throw "Practice library seed failed." }
python -m vagexa.ibm_seed --username $env:VAGEXA_BOOTSTRAP_USERNAME
if ($LASTEXITCODE -ne 0) { throw "IBM synthetic sample seed failed." }
Pop-Location

if (-not (Test-Port 8000)) {
  Start-Process -FilePath "python" -ArgumentList @(
    "-m", "uvicorn", "vagexa.api.main:create_app", "--factory",
    "--host", "127.0.0.1", "--port", "8000"
  ) -WorkingDirectory (Join-Path $root "backend") -WindowStyle Hidden
}

if (-not (Test-Port 5173)) {
  Start-Process -FilePath "npm.cmd" -ArgumentList @("run", "dev", "--", "--host", "127.0.0.1", "--port", "5173") `
    -WorkingDirectory (Join-Path $root "frontend") -WindowStyle Hidden
}

$deadline = (Get-Date).AddSeconds(40)
do {
  Start-Sleep -Seconds 1
  $apiUp = Test-Port 8000
  $webUp = Test-Port 5173
} while ((-not $apiUp -or -not $webUp) -and (Get-Date) -lt $deadline)

if (-not $apiUp -or -not $webUp) {
  throw "The API or the web app did not start. Check that Python and Node are installed."
}

Write-Output "VAGEXA is ready at http://127.0.0.1:5173"
Write-Output "Sign in as $($env:VAGEXA_BOOTSTRAP_USERNAME). The password is the value in .env."
