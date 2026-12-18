# Installs Flintbox's training environment (~/.flintbox/train-env) during setup, with the uv that ships in tools\uv.
# Run by the installer when the "Training environment" component is selected. The package list comes from
# train-env.json, which packaging\build.ps1 writes from flintbox/train.py (install_spec), so setup and the in-app
# "Install" button install exactly the same thing.
#   -Builder   also install the Qwen 3.5 kernels (flash-linear-attention, triton-windows) for Flintbox LLM Builder
# Exit code 0 = ready, 1 = failed (the programs can retry with their Install button).
param([switch]$Builder)
$ErrorActionPreference = "Stop"
$tools = $PSScriptRoot
$uv = Join-Path $tools "uv\uv.exe"
$spec = Get-Content (Join-Path $tools "train-env.json") -Raw | ConvertFrom-Json
$flintboxHome = if ($env:FLINTBOX_HOME) { $env:FLINTBOX_HOME } elseif ($env:FLINTBOX_HOME) { $env:FLINTBOX_HOME } else { Join-Path $env:USERPROFILE ".flintbox" }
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

try {
    $nvidia = (Get-Command nvidia-smi -ErrorAction SilentlyContinue) -or (Test-Path "$env:windir\System32\nvidia-smi.exe")
    $variant = if ($nvidia) { "cuda" } else { "cpu" }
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
            Step "Installing the Qwen 3.5 kernels for Flintbox LLM Builder"
            Run $uv (@("pip", "install", "--python", $py) + @($spec.builder_extra))
        }
    }
    & $py -c "import torch; print('PyTorch', torch.__version__, '| CUDA:', torch.cuda.is_available())"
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
