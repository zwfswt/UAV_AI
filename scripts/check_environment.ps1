$ErrorActionPreference = "Continue"

function Test-Command($Name) {
  $cmd = Get-Command $Name -ErrorAction SilentlyContinue
  if ($cmd) {
    Write-Host "[OK] $Name -> $($cmd.Source)"
  } else {
    Write-Host "[MISSING] $Name"
  }
}

Write-Host "UAV platform environment check"
if (Test-Path "C:\Program Files\nodejs") {
  $env:Path = "C:\Program Files\nodejs;$env:Path"
}
if (Test-Path "C:\Program Files\Docker\Docker\resources\bin") {
  $env:Path = "C:\Program Files\Docker\Docker\resources\bin;$env:Path"
}
Test-Command python
Test-Command node
Test-Command npm
Test-Command docker
Test-Command colmap
Test-Command InterfaceCOLMAP
Test-Command DensifyPointCloud
Test-Command ReconstructMesh
Test-Command TextureMesh
Test-Command pdal
Test-Command gdal_translate
Test-Command gdalinfo
Test-Command gdal2tiles.py
Test-Command nvidia-smi

$backendPort = Get-NetTCPConnection -LocalPort 8000 -ErrorAction SilentlyContinue
$frontendPort = Get-NetTCPConnection -LocalPort 5173 -ErrorAction SilentlyContinue

if ($backendPort) { Write-Host "[INFO] Port 8000 is in use" } else { Write-Host "[OK] Port 8000 is free" }
if ($frontendPort) { Write-Host "[INFO] Port 5173 is in use" } else { Write-Host "[OK] Port 5173 is free" }

$drive = Get-PSDrive -Name (Get-Location).Drive.Name
$freeGb = [math]::Round($drive.Free / 1GB, 2)
Write-Host "[INFO] Free disk space on $($drive.Name): $freeGb GB"
