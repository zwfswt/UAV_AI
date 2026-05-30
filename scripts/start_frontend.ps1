$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Frontend = Join-Path $Root "frontend"

Set-Location $Frontend

if (Test-Path "C:\Program Files\nodejs") {
  $env:Path = "C:\Program Files\nodejs;$env:Path"
}

if (-not (Test-Path "node_modules")) {
  npm install
}

npm run dev
