param(
    [string]$PythonVersion = "-3",
    [switch]$SkipInstall
)

$ErrorActionPreference = "Stop"
$ProjectDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$SourceScript = Join-Path $ProjectDir "..\..\app\add_pdf_bookmarks_from_toc.py"
$LocalScript = Join-Path $ProjectDir "add_pdf_bookmarks_from_toc.py"
$Requirements = Join-Path $ProjectDir "requirements-desktop.txt"

if (-not (Test-Path $SourceScript)) {
    throw "Cannot find $SourceScript"
}

Copy-Item -LiteralPath $SourceScript -Destination $LocalScript -Force

function Invoke-Python {
    param([string[]]$Arguments)
    & py $PythonVersion @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "Python command failed: py $PythonVersion $($Arguments -join ' ')"
    }
}

if (-not $SkipInstall) {
    Invoke-Python @("-m", "pip", "install", "-r", $Requirements)
}

Push-Location $ProjectDir
try {
    Invoke-Python @(
        "-m",
        "PyInstaller",
        "--clean",
        "--noconfirm",
        "--windowed",
        "--onefile",
        "--name",
        "PDFBookmarkAssistant",
        "--add-data",
        "add_pdf_bookmarks_from_toc.py;.",
        "--collect-all",
        "rapidocr_onnxruntime",
        "--collect-all",
        "onnxruntime",
        "--collect-all",
        "PIL",
        "--collect-all",
        "numpy",
        "--collect-all",
        "cv2",
        "--collect-all",
        "pyclipper",
        "--collect-all",
        "shapely",
        "--collect-all",
        "yaml",
        "--collect-all",
        "pymupdf",
        "pdf_bookmark_desktop.py"
    )
}
finally {
    Pop-Location
}

Write-Host ""
Write-Host "Build complete:"
Write-Host (Join-Path $ProjectDir "dist\PDFBookmarkAssistant.exe")
