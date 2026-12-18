param(
    [string]$Version
)

$ErrorActionPreference = "Stop"
$ProjectDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$Manifest = Get-Content -LiteralPath (Join-Path $ProjectDir "manifest.json") -Raw -Encoding UTF8 | ConvertFrom-Json
if (-not $Version) {
    $Version = $Manifest.version
}

$Out = Join-Path (Split-Path -Parent $ProjectDir) ("pdf-toc-bookmarker-{0}.xpi" -f $Version)
$ZipOut = $Out + ".zip"
$Stage = Join-Path $ProjectDir ".xpi-stage"

if (Test-Path $Stage) {
    Remove-Item -LiteralPath $Stage -Recurse -Force
}
New-Item -ItemType Directory -Force -Path $Stage | Out-Null

Copy-Item -LiteralPath (Join-Path $ProjectDir "bootstrap.js") -Destination $Stage -Force
Copy-Item -LiteralPath (Join-Path $ProjectDir "manifest.json") -Destination $Stage -Force
Copy-Item -LiteralPath (Join-Path $ProjectDir "README.md") -Destination $Stage -Force
Copy-Item -LiteralPath (Join-Path $ProjectDir "chrome") -Destination $Stage -Recurse -Force
Copy-Item -LiteralPath (Join-Path $ProjectDir "python") -Destination $Stage -Recurse -Force

if (Test-Path $Out) {
    Remove-Item -LiteralPath $Out -Force
}
if (Test-Path $ZipOut) {
    Remove-Item -LiteralPath $ZipOut -Force
}
Compress-Archive -Path (Join-Path $Stage "*") -DestinationPath $ZipOut -Force
Move-Item -LiteralPath $ZipOut -Destination $Out -Force
Remove-Item -LiteralPath $Stage -Recurse -Force

Write-Host $Out
