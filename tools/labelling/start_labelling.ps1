# Start a labelling session: Label Studio (http://localhost:8080) and the SAM one-click outline
# backend (http://localhost:9090), both local only. Close this window (or Ctrl+C) to stop both.
#
#     powershell -ExecutionPolicy Bypass -File tools\labelling\start_labelling.ps1
#
# See docs/scene_labelling.md for the one-time project setup.

$ErrorActionPreference = "Stop"
$root = Resolve-Path (Join-Path $PSScriptRoot "..\..")
$ls = "F:\dev\labelstudio-venv\Scripts\label-studio.exe"

$env:LABEL_STUDIO_LOCAL_FILES_SERVING_ENABLED = "true"
$env:LABEL_STUDIO_LOCAL_FILES_DOCUMENT_ROOT = "$root"

$sam = Start-Process -FilePath "$root\.venv\Scripts\python.exe" `
    -ArgumentList "`"$root\tools\labelling\sam_backend.py`"" -WorkingDirectory "$root" `
    -PassThru -NoNewWindow
try {
    & $ls start --internal-host 127.0.0.1 --port 8080
}
finally {
    if ($sam -and -not $sam.HasExited) { Stop-Process -Id $sam.Id -Force }
}
