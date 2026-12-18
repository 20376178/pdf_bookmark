$ErrorActionPreference = "Stop"
$ProjectDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$Exe = Join-Path $ProjectDir "dist\PDFBookmarkAssistant.exe"

if (-not (Test-Path $Exe)) {
    throw "Cannot find $Exe. Run build_windows.ps1 first."
}

$InstallDir = Join-Path $env:LOCALAPPDATA "PDFBookmarkAssistant"
New-Item -ItemType Directory -Force -Path $InstallDir | Out-Null
$InstalledExe = Join-Path $InstallDir "PDFBookmarkAssistant.exe"
Copy-Item -LiteralPath $Exe -Destination $InstalledExe -Force

$Shell = New-Object -ComObject WScript.Shell
$DesktopDir = $Shell.SpecialFolders.Item("Desktop")
$ProgramsDir = $Shell.SpecialFolders.Item("Programs")
$ShortcutName = -join @(
    [char]0x0050, [char]0x0044, [char]0x0046,
    [char]0x4e66, [char]0x7b7e, [char]0x81ea, [char]0x52a8,
    [char]0x751f, [char]0x6210, [char]0x52a9, [char]0x624b
)
$LegacyShortcutNames = @(
    (-join @(
        [char]0x0050, [char]0x0044, [char]0x0046,
        [char]0x6d94, [char]0xfe3e, [char]0xe137, [char]0x9477,
        [char]0xe044, [char]0x59e9, [char]0x9422, [char]0x71b8,
        [char]0x579a, [char]0x9354, [char]0x2542, [char]0x589c
    ))
)
$DesktopShortcut = Join-Path $DesktopDir ($ShortcutName + ".lnk")
$StartShortcut = Join-Path $ProgramsDir ($ShortcutName + ".lnk")

foreach ($Folder in @($DesktopDir, $ProgramsDir)) {
    Get-ChildItem -LiteralPath $Folder -Filter "*.lnk" -Force -ErrorAction SilentlyContinue | ForEach-Object {
        try {
            $Existing = $Shell.CreateShortcut($_.FullName)
            $BaseName = [System.IO.Path]::GetFileNameWithoutExtension($_.Name)
            if ($Existing.TargetPath -eq $InstalledExe -or $LegacyShortcutNames -contains $BaseName) {
                Remove-Item -LiteralPath $_.FullName -Force
            }
        }
        catch {
        }
    }
}

foreach ($ShortcutPath in @($DesktopShortcut, $StartShortcut)) {
    $Shortcut = $Shell.CreateShortcut($ShortcutPath)
    $Shortcut.TargetPath = $InstalledExe
    $Shortcut.WorkingDirectory = $InstallDir
    $Shortcut.Description = "Bookmark Tool"
    $Shortcut.Save()
}

Write-Host "Installed to $InstalledExe"
Write-Host "Shortcuts created on Desktop and Start Menu."
