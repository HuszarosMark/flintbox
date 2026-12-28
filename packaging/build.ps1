# Builds the desktop app and the installer:  powershell -File packaging\build.ps1 [-Stage all|exes|package]
#   exes     the five programs (PyInstaller), the bundled tools and the licence notices -> build\dist\Flintbox
#   package  the installer and the VS Code extension from build\dist\Flintbox -> build\installer
#   all      both (default). The release workflow runs the stages apart, to sign the programs in between.
# Needs: uv, gh (GitHub CLI, for checksums), Inno Setup 6 (winget install JRSoftware.InnoSetup)
param([ValidateSet("all", "exes", "package")][string]$Stage = "all")
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot)
$version = (Select-String -Path pyproject.toml -Pattern '^version = "(.+)"').Matches[0].Groups[1].Value
if ($Stage -ne "package") {
    uv sync --quiet
    if ($LASTEXITCODE) { throw "uv sync failed" }
    uv run python packaging/make_icon.py | Out-Null
    if ($LASTEXITCODE) { throw "make_icon.py failed" }
    uv run pyinstaller packaging/flintbox.spec --noconfirm --distpath build/dist --workpath build/work
    if ($LASTEXITCODE) { throw "PyInstaller failed" }
    & "$PSScriptRoot\vendor.ps1"   # uv, MinGit, Node.js, ripgrep, llama.cpp, converters -> build\dist\Flintbox\tools
    uv run python packaging/notices.py   # LICENSE.txt + THIRD-PARTY-NOTICES.txt -> build\dist\Flintbox
    if ($LASTEXITCODE) { throw "notices.py failed" }
}
if ($Stage -ne "exes") {
    $iscc = @("$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe", "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe", "$env:ProgramFiles\Inno Setup 6\ISCC.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
    if (-not $iscc) { throw "Inno Setup 6 not found (winget install JRSoftware.InnoSetup)" }
    & $iscc "/DAppVersion=$version" packaging\flintbox.iss
    if ($LASTEXITCODE) { throw "Inno Setup failed" }
    uv run python packaging/vsix.py | Out-Null   # VS Code extension -> build\installer\flintbox-<version>.vsix
    if ($LASTEXITCODE) { throw "vsix.py failed" }
    Write-Host "Installer: build\installer\Flintbox-Setup-$version.exe"
    Write-Host "VS Code extension: build\installer\flintbox-$version.vsix"
}
