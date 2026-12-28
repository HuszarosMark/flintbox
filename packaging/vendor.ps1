# Fetches the tools the installer ships (pinned versions, SHA-256 checked) into build\dist\Flintbox\tools.
# Downloads are cached in build\vendor-cache. Called by build.ps1 after PyInstaller.
#   uv         astral-sh/uv                  uv.exe, uvx.exe
#   MinGit     git-for-windows/git           git for plugin installs
#   Node.js    nodejs.org                    node, npm, npx for npx MCP servers
#   ripgrep    BurntSushi/ripgrep            rg.exe for the grep tool
#   llama.cpp  ggml-org/llama.cpp            llama-server, llama-quantize (Vulkan + CPU) and the GGUF converters
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot)

$V = @{
    uv     = "0.14.0"
    git    = "v2.56.1.windows.2"; mingit = "MinGit-2.56.1.2-64-bit.zip"
    node   = "v26.15.1"
    rg     = "16.0.0"
    llama  = "b13726"
}
$cache = "build\vendor-cache"
$tools = "build\dist\Flintbox\tools"
New-Item -ItemType Directory -Force -Path $cache | Out-Null
if (Test-Path $tools) { Remove-Item -Recurse -Force $tools }
New-Item -ItemType Directory -Force -Path $tools | Out-Null
$ProgressPreference = "SilentlyContinue"   # Invoke-WebRequest is 10x slower with the progress bar

function GhDigest($repo, $tag, $name) {
    $rel = gh api "repos/$repo/releases/tags/$tag" | Out-String | ConvertFrom-Json
    $d = ($rel.assets | Where-Object { $_.name -eq $name } | Select-Object -First 1).digest
    if ($d -match '^sha256:([0-9a-f]{64})$') { return $Matches[1] }
    throw "No SHA-256 digest published for $repo $tag $name"
}
function Fetch($url, $name, $sha) {
    $f = Join-Path $cache $name
    if (-not (Test-Path $f)) {
        Write-Host "  downloading $name"
        Invoke-WebRequest -Uri $url -OutFile "$f.part" -UseBasicParsing
        Move-Item "$f.part" $f
    }
    if ($sha) {
        $h = (Get-FileHash $f -Algorithm SHA256).Hash.ToLower()
        if ($h -ne $sha.ToLower()) { Remove-Item $f; throw "SHA-256 mismatch for $name" }
    }
    return $f
}
function Unzip($zip, $dest) { Expand-Archive -Path $zip -DestinationPath $dest -Force }

Write-Host "Bundled tools -> $tools"

# uv
$n = "uv-x86_64-pc-windows-msvc.zip"
$z = Fetch "https://github.com/astral-sh/uv/releases/download/$($V.uv)/$n" "uv-$($V.uv).zip" (GhDigest "astral-sh/uv" $V.uv $n)
Unzip $z "$tools\uv"
foreach ($l in "LICENSE-MIT", "LICENSE-APACHE") {   # the release zip has no licence files: take them from the same tag
    Copy-Item (Fetch "https://raw.githubusercontent.com/astral-sh/uv/$($V.uv)/$l" "uv-$($V.uv)-$l" $null) "$tools\uv\$l"
}

# MinGit
$z = Fetch "https://github.com/git-for-windows/git/releases/download/$($V.git)/$($V.mingit)" $V.mingit (GhDigest "git-for-windows/git" $V.git $V.mingit)
Unzip $z "$tools\git"

# Node.js (official SHASUMS256.txt)
$n = "node-$($V.node)-win-x64.zip"
$sums = (Invoke-WebRequest -Uri "https://nodejs.org/dist/$($V.node)/SHASUMS256.txt" -UseBasicParsing).Content
$sha = (($sums -split "`n") | Where-Object { $_ -match "  $([regex]::Escape($n))$" }) -replace '\s.*$', ''
if (-not $sha) { throw "No checksum for $n" }
$z = Fetch "https://nodejs.org/dist/$($V.node)/$n" $n $sha
Unzip $z "$cache\node-x"
Move-Item "$cache\node-x\node-$($V.node)-win-x64" "$tools\node"
Remove-Item -Recurse -Force "$cache\node-x"

# ripgrep
$n = "ripgrep-$($V.rg)-x86_64-pc-windows-msvc.zip"
$z = Fetch "https://github.com/BurntSushi/ripgrep/releases/download/$($V.rg)/$n" $n (GhDigest "BurntSushi/ripgrep" $V.rg $n)
Unzip $z "$cache\rg-x"
New-Item -ItemType Directory -Force -Path "$tools\rg" | Out-Null
Get-ChildItem "$cache\rg-x" -Recurse -Include rg.exe, COPYING, LICENSE-MIT, UNLICENSE | Copy-Item -Destination "$tools\rg"
Remove-Item -Recurse -Force "$cache\rg-x"

# llama.cpp binaries (Vulkan + CPU backends, any GPU vendor)
$n = "llama-$($V.llama)-bin-win-vulkan-x64.zip"
$z = Fetch "https://github.com/ggml-org/llama.cpp/releases/download/$($V.llama)/$n" $n (GhDigest "ggml-org/llama.cpp" $V.llama $n)
Unzip $z "$tools\llama.cpp"

# llama.cpp GGUF converters from the same build (source archive of the tag)
$z = Fetch "https://codeload.github.com/ggml-org/llama.cpp/zip/refs/tags/$($V.llama)" "llama.cpp-src-$($V.llama).zip" $null
Unzip $z "$cache\src-x"
$src = Get-ChildItem "$cache\src-x" -Directory | Select-Object -First 1
$conv = "$tools\llama.cpp-convert"
New-Item -ItemType Directory -Force -Path $conv | Out-Null
foreach ($f in "convert_hf_to_gguf.py", "convert_lora_to_gguf.py", "LICENSE") { Copy-Item (Join-Path $src.FullName $f) $conv }
foreach ($d in "gguf-py", "conversion") {
    if (Test-Path (Join-Path $src.FullName $d)) { Copy-Item -Recurse (Join-Path $src.FullName $d) $conv }
}
Copy-Item (Join-Path $src.FullName "LICENSE") "$tools\llama.cpp\LICENSE"   # the binary zip lacks llama.cpp's own licence
Remove-Item -Recurse -Force "$cache\src-x"
Set-Content -Path "$conv\VERSION" -Value $V.llama

# training environment setup (run by the installer)
Copy-Item "packaging\setup-train-env.ps1" $tools
uv run python -c "import json; from flintbox import train; print(json.dumps(train.install_spec(), indent=1))" | Set-Content -Encoding UTF8 "$tools\train-env.json"
if ($LASTEXITCODE) { throw "train-env.json could not be written" }

$mb = [math]::Round(((Get-ChildItem $tools -Recurse -File | Measure-Object Length -Sum).Sum / 1MB), 0)
Write-Host "Bundled tools: $mb MB unpacked"
