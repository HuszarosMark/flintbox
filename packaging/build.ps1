# Builds the desktop app and the installer:  powershell -File packaging\build.ps1
# Needs: uv, gh (GitHub CLI, for checksums), Inno Setup 6 (winget install JRSoftware.InnoSetup)
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot)
$version = (Select-String -Path pyproject.toml -Pattern '^version = "(.+)"').Matches[0].Groups[1].Value
uv sync --quiet
uv run python packaging/make_icon.py | Out-Null
uv run pyinstaller packaging/flintbox.spec --noconfirm --distpath build/dist --workpath build/work
& "$PSScriptRoot\vendor.ps1"   # uv, MinGit, Node.js, ripgrep, llama.cpp, converters -> build\dist\Flintbox\tools
uv run python packaging/notices.py   # LICENSE.txt + THIRD-PARTY-NOTICES.txt -> build\dist\Flintbox
if ($LASTEXITCODE) { throw "notices.py failed" }
$iscc = @("$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe", "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) { throw "Inno Setup 6 not found (winget install JRSoftware.InnoSetup)" }
& $iscc "/DAppVersion=$version" packaging\flintbox.iss
uv run python packaging/vsix.py | Out-Null   # VS Code extension -> build\installer\flintbox-<version>.vsix
Write-Host "Installer: build\installer\Flintbox-Setup-$version.exe"
Write-Host "VS Code extension: build\installer\flintbox-$version.vsix"
