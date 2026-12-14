# Flintbox indító – első futáskor telepíti a függőségeket (uv), majd megnyitja a UI-t.
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    Write-Host "uv nincs telepítve: https://docs.astral.sh/uv/  (winget install astral-sh.uv)" -ForegroundColor Red
    exit 1
}
uv sync --quiet
uv run python -m flintbox @args
