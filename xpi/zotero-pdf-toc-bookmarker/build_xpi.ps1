param(
    [string]$Version
)

$ErrorActionPreference = "Stop"
$ProjectDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$Manifest = Get-Content -LiteralPath (Join-Path $ProjectDir "manifest.json") -Raw -Encoding UTF8 | ConvertFrom-Json
if ($Version -and $Version -ne $Manifest.version) {
    throw "Set the version in manifest.json before building."
}
$Version = $Manifest.version
if ($Version -notmatch '^[0-9]+\.[0-9]+\.[0-9]+$') {
    throw "Expected a version such as 0.3.9 in manifest.json."
}

$Out = Join-Path (Split-Path -Parent $ProjectDir) ("pdf-toc-bookmarker-{0}.xpi" -f $Version)
$ZipOut = $Out + ".zip"
Add-Type -AssemblyName System.IO.Compression.FileSystem
$Files = @("bootstrap.js", "manifest.json", "README.md", "python/add_pdf_bookmarks_from_toc.py")
$Files += Get-ChildItem -LiteralPath (Join-Path $ProjectDir "chrome") -Recurse -File | ForEach-Object {
    $_.FullName.Substring($ProjectDir.Length + 1).Replace('\', '/')
}
$Zip = [System.IO.Compression.ZipFile]::Open($ZipOut, "Create")
try {
    foreach ($Name in $Files) {
        [System.IO.Compression.ZipFileExtensions]::CreateEntryFromFile($Zip, (Join-Path $ProjectDir $Name), $Name) | Out-Null
    }
}
finally {
    $Zip.Dispose()
}
Move-Item -LiteralPath $ZipOut -Destination $Out -Force

& py -3 -B (Join-Path $ProjectDir "make_update_manifest.py") --xpi $Out
if ($LASTEXITCODE -ne 0) {
    throw "Could not prepare the Zotero update manifest."
}

Write-Host $Out
