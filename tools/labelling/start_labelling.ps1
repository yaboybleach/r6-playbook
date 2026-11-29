# Start a labelling session: Label Studio (http://localhost:8080) and the SAM one-click outline
# backend (http://127.0.0.1:9090), both local only. Close this window (or Ctrl+C) to stop both.
#
#     powershell -ExecutionPolicy Bypass -File tools\labelling\start_labelling.ps1
#
# Add -Remote to let other devices (an iPhone on the home Wi-Fi or over Tailscale) open
# Label Studio at http://<this PC's address>:8080. The SAM backend stays local only.
#
# See docs/scene_labelling.md for the one-time project setup.

param([switch]$Remote)

$ErrorActionPreference = "Stop"
$root = Resolve-Path (Join-Path $PSScriptRoot "..\..")
$ls = "F:\dev\labelstudio-venv\Scripts\label-studio.exe"

$env:LABEL_STUDIO_LOCAL_FILES_SERVING_ENABLED = "true"
$env:LABEL_STUDIO_LOCAL_FILES_DOCUMENT_ROOT = "$root"
# Label Studio refuses model URLs on this PC (127.0.0.1). Drop only that from its block list
# so it can reach the SAM backend; LAN, link-local and other private ranges stay blocked.
$env:USE_DEFAULT_BANNED_SUBNETS = "false"
$env:USER_ADDITIONAL_BANNED_SUBNETS = "0.0.0.0/8,10.0.0.0/8,100.64.0.0/10,169.254.0.0/16,172.16.0.0/12,192.168.0.0/16,224.0.0.0/4,240.0.0.0/4,fc00::/7,fe80::/10"

$sam = Start-Process -FilePath "$root\.venv\Scripts\python.exe" `
    -ArgumentList "`"$root\tools\labelling\sam_backend.py`"" -WorkingDirectory "$root" `
    -PassThru -NoNewWindow
try {
    $bind = if ($Remote) { "0.0.0.0" } else { "127.0.0.1" }
    & $ls start --internal-host $bind --port 8080
}
finally {
    if ($sam -and -not $sam.HasExited) { Stop-Process -Id $sam.Id -Force }
}
