# Flintbox launcher – installs the dependencies on first run (uv), then opens the UI.
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    Write-Host "uv is not installed: https://docs.astral.sh/uv/  (winget install astral-sh.uv)" -ForegroundColor Red
    exit 1
}
uv sync --quiet
uv run python -m flintbox @args
