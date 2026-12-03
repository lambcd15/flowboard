# Creates a "Flowboard" shortcut on your Desktop (and in the Start menu) that
# starts the app without a console window, using the Flowboard icon.
#
#   Run from the flowboard folder in PowerShell:
#       powershell -ExecutionPolicy Bypass -File tools\make_shortcut.ps1
#
# It uses the virtual environment in .venv if there is one, otherwise the
# pythonw.exe found on your PATH.

$root = Split-Path -Parent $PSScriptRoot
$venvPythonw = Join-Path $root ".venv\Scripts\pythonw.exe"
if (Test-Path $venvPythonw) {
    $pythonw = $venvPythonw
} else {
    $cmd = Get-Command pythonw.exe -ErrorAction SilentlyContinue
    if (-not $cmd) { Write-Error "Couldn't find pythonw.exe. Create the .venv first (see README)."; exit 1 }
    $pythonw = $cmd.Source
}

$icon = Join-Path $root "flowboard\resources\flowboard.ico"
$script = Join-Path $root "run_flowboard.py"
$shell = New-Object -ComObject WScript.Shell

$places = @(
    [Environment]::GetFolderPath("Desktop"),
    (Join-Path ([Environment]::GetFolderPath("ApplicationData")) "Microsoft\Windows\Start Menu\Programs")
)
foreach ($dir in $places) {
    $lnk = $shell.CreateShortcut((Join-Path $dir "Flowboard.lnk"))
    $lnk.TargetPath = $pythonw
    $lnk.Arguments = "`"$script`""
    $lnk.WorkingDirectory = $root
    $lnk.IconLocation = "$icon,0"
    $lnk.Description = "Flowboard - flowchart and Gantt planner"
    $lnk.Save()
    Write-Host "Made $($lnk.FullName)"
}
Write-Host "Done. You can also right-click the shortcut and choose 'Pin to taskbar'."
