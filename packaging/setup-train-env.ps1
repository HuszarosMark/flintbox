# Installs Flintbox's training environments during setup. The package list comes from train-env.json, which
# packaging\build.ps1 writes from flintbox/train.py (install_spec), so setup and the in-app buttons install the same.
#   -Windows          the Windows environment (~/.flintbox/train-env) with the uv that ships in tools\uv (the default)
#   -Wsl              the WSL environment: Flintbox's own Ubuntu distribution ("FlintboxTrain", created at
#                     -WslLocation if missing) with uv, Python 3.12, PyTorch and the libraries in its Linux home
#   -WslLocation DIR  where the WSL distribution's disk goes (e.g. D:\Flintbox\WSL)
#   -Builder          also install the Qwen 3.5 kernels (flash-linear-attention, triton-windows) on Windows
# Exit code 0 = ready, 1 = failed (Flintbox Model Builder can retry with its buttons).
param([switch]$Builder, [switch]$Windows, [switch]$Wsl, [string]$WslLocation = "")
$doWindows = $Windows -or -not $Wsl
$ErrorActionPreference = "Stop"
$tools = $PSScriptRoot
$uv = Join-Path $tools "uv\uv.exe"
$spec = Get-Content (Join-Path $tools "train-env.json") -Raw | ConvertFrom-Json
$flintboxHome = if ($env:FLINTBOX_HOME) { $env:FLINTBOX_HOME } else { Join-Path $env:USERPROFILE ".flintbox" }
$envDir = Join-Path $flintboxHome "train-env"
$py = Join-Path $envDir "Scripts\python.exe"
$logDir = Join-Path $flintboxHome "logs"
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$log = Join-Path $logDir "setup-train-env.log"
Start-Transcript -Path $log -Append | Out-Null
$Host.UI.RawUI.WindowTitle = "Flintbox setup - training environment (~6 GB download)"

function Step($text) { Write-Host ""; Write-Host "== $text" -ForegroundColor Cyan }
function PyOk($code) {  # True when the environment's Python runs $code without error
    if (-not (Test-Path $py)) { return $false }
    $old = $ErrorActionPreference; $ErrorActionPreference = "Continue"
    try { & $py -c $code 2>&1 | Out-Null; return ($LASTEXITCODE -eq 0) } finally { $ErrorActionPreference = $old }
}
function Run($exe, [string[]]$argv) {
    & $exe @argv
    if ($LASTEXITCODE -ne 0) { throw "$(Split-Path $exe -Leaf) $($argv[0..1] -join ' ') failed with exit code $LASTEXITCODE" }
}

function WslText([string[]]$argv) {  # wsl.exe writes its own messages in UTF-16
    $old = [Console]::OutputEncoding; [Console]::OutputEncoding = [Text.Encoding]::Unicode
    try { return (& wsl.exe @argv 2>&1 | Out-String) -replace "`0", "" } finally { [Console]::OutputEncoding = $old }
}
function InWsl($distro, $script) {
    # Windows PowerShell 5.1 passes embedded double quotes to native programs unescaped: escape them for the C runtime
    $arg = if ($PSVersionTable.PSVersion.Major -lt 7) { $script -replace '"', '\"' } else { $script }
    & wsl.exe -d $distro --exec sh -c $arg
    if ($LASTEXITCODE -ne 0) { throw "in WSL ($distro): '$($script.Substring(0, [Math]::Min(60, $script.Length)))...' failed with exit code $LASTEXITCODE" }
}

try {
    $nvidia = (Get-Command nvidia-smi -ErrorAction SilentlyContinue) -or (Test-Path "$env:windir\System32\nvidia-smi.exe")
    $variant = if ($nvidia) { "cuda" } else { "cpu" }
  if ($doWindows) {
    Write-Host "Flintbox training environment -> $envDir"
    Write-Host "Variant: $variant $(if ($nvidia) { '(NVIDIA GPU found)' } else { '(no NVIDIA GPU found: CPU build)' })"

    $check = "import torch, transformers, peft, datasets" + $(if ($variant -eq "cuda") { ", bitsandbytes" } else { "" })
    if (PyOk $check) {
        Step "The training environment is already installed - nothing to download"
    } else {
        if ($variant -eq "cuda") {
            Write-Host "This downloads about 6 GB (PyTorch with CUDA and the training libraries) and takes 5-20 minutes."
        } else {
            Write-Host "This downloads about 1 GB (PyTorch for the CPU and the training libraries)."
        }
        if (-not (Test-Path $py)) {
            Step "Creating the environment (Python $($spec.python))"
            Run $uv @("venv", $envDir, "--python", $spec.python)
        }
        Step "Installing PyTorch ($variant) - the largest part of the download"
        Run $uv @("pip", "install", "--python", $py, "torch", "--index-url", $spec.torch_index.$variant)
        Step "Installing the training libraries"
        $pk = @($spec.packages) + $(if ($variant -eq "cuda") { @($spec.cuda_extra) } else { @() })
        Run $uv (@("pip", "install", "--python", $py) + $pk)
    }
    if ($Builder) {
        if (-not (PyOk "import fla")) {
            Step "Installing the Qwen 3.5 kernels for Flintbox Model Builder"
            Run $uv (@("pip", "install", "--python", $py) + @($spec.builder_extra))
        }
    }
    & $py -c "import torch; print('PyTorch', torch.__version__, '| CUDA:', torch.cuda.is_available())"
  }
  if ($Wsl) {
    $distro = $spec.wsl_distro
    Step "WSL training environment (distribution $distro)"
    if (-not (Get-Command wsl.exe -ErrorAction SilentlyContinue)) { throw "WSL is not available on this PC" }
    $list = (WslText @("-l", "-q")) -split "`r?`n" | ForEach-Object { $_.Trim() } | Where-Object { $_ }
    if ($list -notcontains $distro) {
        if (-not $WslLocation) { $WslLocation = Join-Path $flintboxHome "wsl" }
        New-Item -ItemType Directory -Force -Path $WslLocation | Out-Null
        Step "Installing $($spec.wsl_image) as '$distro' in $WslLocation (about 0.4 GB)"
        & wsl.exe --install $spec.wsl_image --name $distro --location $WslLocation --no-launch --web-download
        if ($LASTEXITCODE -ne 0) { throw "wsl --install failed (exit code $LASTEXITCODE). If WSL itself is missing, run 'wsl --install --no-distribution' as administrator and restart Windows." }
    } else { Write-Host "The distribution '$distro' is already there" }
    $wenv = "`$HOME/$($spec.wsl_env)"; $wuv = "`$HOME/.local/bin/uv"
    $wpk = @($spec.packages) + $(if ($variant -eq "cuda") { @($spec.cuda_extra) + @($spec.wsl_extra) } else { @() })
    Step "C compiler for the Triton kernels inside Linux"
    InWsl $distro $spec.wsl_build_tools
    Step "uv inside Linux"
    InWsl $distro "command -v curl >/dev/null 2>&1 && curl -LsSf https://astral.sh/uv/install.sh | sh || wget -qO- https://astral.sh/uv/install.sh | sh"
    Step "Python $($spec.python) and PyTorch ($variant) inside Linux - the largest part of the download"
    InWsl $distro "$wuv venv --allow-existing $wenv --python $($spec.python)"
    InWsl $distro "$wuv pip install --python $wenv/bin/python torch --index-url $($spec.torch_index.$variant)"
    Step "The training libraries inside Linux"
    InWsl $distro ("$wuv pip install --python $wenv/bin/python " + (($wpk | ForEach-Object { "'$_'" }) -join " "))
    InWsl $distro "$wenv/bin/python -c `"import torch; print('PyTorch', torch.__version__, '| CUDA:', torch.cuda.is_available())`""
  }
    Step "Done"
    Stop-Transcript | Out-Null
    exit 0
} catch {
    Write-Host ""
    Write-Host "FAILED: $_" -ForegroundColor Red
    Write-Host "Log: $log"
    Stop-Transcript | Out-Null
    exit 1
}
