# Packages the addon into a zip Blender's Extensions system can install.
$ErrorActionPreference = "Stop"

$root = $PSScriptRoot
$distDir = Join-Path $root "dist"
$manifest = Get-Content (Join-Path $root "procedure_building\blender_manifest.toml") -Raw
$version = [regex]::Match($manifest, '(?m)^version\s*=\s*"([^"]+)"').Groups[1].Value
if (-not $version) { throw "No version in blender_manifest.toml" }
$zipPath = Join-Path $distDir "procedure_building-$version.zip"

New-Item -ItemType Directory -Force -Path $distDir | Out-Null
if (Test-Path $zipPath) { Remove-Item $zipPath -Force }

$files = @("blender_manifest.toml", "__init__.py", "properties.py", "footprint.py", "library.py", "generator.py", "swap.py", "export.py", "presets.py", "authoring.py", "viewport.py", "ui.py")
$tempDir = Join-Path $distDir "procedure_building"
if (Test-Path $tempDir) { Remove-Item $tempDir -Recurse -Force }
New-Item -ItemType Directory -Force -Path $tempDir | Out-Null

foreach ($f in $files) {
    Copy-Item (Join-Path $root "procedure_building\$f") (Join-Path $tempDir $f)
}
Copy-Item (Join-Path $root "LICENSE") (Join-Path $tempDir "LICENSE")

Compress-Archive -Path (Join-Path $tempDir "*") -DestinationPath $zipPath
Remove-Item $tempDir -Recurse -Force

Write-Host "Built $zipPath"
