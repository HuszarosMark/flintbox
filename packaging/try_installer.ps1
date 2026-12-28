# Tries the finished installer the way a user meets it: installs it without questions, starts every program with its window,
# asks each one for its version, and removes it again. Only on GitHub's build machine: it would replace an installed Flintbox.
param([Parameter(Mandatory)][string]$Setup, [Parameter(Mandatory)][string]$Version)
$ErrorActionPreference = "Stop"
if ($env:GITHUB_ACTIONS -ne "true") { throw "This installs and removes Flintbox: only for GitHub Actions" }
$root = Join-Path $env:RUNNER_TEMP "try-flintbox"
$app = Join-Path $root "app"
New-Item -ItemType Directory -Force $root | Out-Null

function Run-Setup([string]$file, [string[]]$options, [int]$minutes) {
    $p = Start-Process $file -ArgumentList $options -PassThru
    if (-not $p.WaitForExit($minutes * 60000)) { $p.Kill(); throw "$file did not end within $minutes minutes" }
    if ($p.ExitCode) { throw "$file ended with code $($p.ExitCode)" }
}

# all programs, without the training environment (a download of 6 GB)
Run-Setup (Resolve-Path $Setup).Path @("/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/DIR=`"$app`"", "/COMPONENTS=core,rag,dataprep,modelbuilder,serve", "/LOG=`"$root\setup.log`"") 15

$port, $failed = 18200, @()
foreach ($name in "Flintbox", "Flintbox RAG", "Flintbox Data Prep", "Flintbox Model Builder", "Flintbox Serve") {
    $port += 40
    $data = Join-Path $root "data-$port"   # its own empty data folder, as at the first start
    $env:FLINTBOX_HOME, $env:FLINTBOX_PORT = $data, $port
    $p = Start-Process (Join-Path $app "$name.exe") -PassThru
    $answer, $why, $end = $null, "", (Get-Date).AddSeconds(120)
    while (-not $answer -and (Get-Date) -lt $end) {
        Start-Sleep -Milliseconds 500
        try {
            $token = (Get-Content (Join-Path $data ".api-token") -Raw).Trim()
            $answer = Invoke-RestMethod "http://127.0.0.1:$port/api/app" -Headers @{ "x-flintbox-token" = $token } -TimeoutSec 5
        } catch { $why = $_.Exception.Message }
    }
    Start-Sleep -Seconds 5   # the window has loaded its page by now, or the program has given up
    $ended = $p.HasExited
    $log = Get-ChildItem (Join-Path $data "logs") -Filter *.log -ErrorAction SilentlyContinue   # Flintbox's own, not the browser's
    $errors = $log | Select-String -CaseSensitive -Pattern "Traceback|\bERROR\b" -Context 0, 12 | Select-Object -First 3
    if ($answer.version -eq $Version -and -not $ended -and -not $errors) { "ok      $name $($answer.version)" }
    else {
        $failed += $name
        "FAILED  $name  version: '$($answer.version)'  ended by itself: $ended  $why"
        $errors | ForEach-Object { "$_" }
    }
    if ($name -eq "Flintbox Serve") { Start-Process (Join-Path $app "$name.exe") "--stop" -Wait }
    Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue
}

Run-Setup (Join-Path $app "unins000.exe") @("/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART") 5
Start-Sleep -Seconds 5   # the uninstaller deletes itself last
$left = Get-ChildItem $app -Recurse -File -ErrorAction SilentlyContinue
if ($left) { "left after removing: $($left.Count) files, e.g. $($left[0].FullName)" }
if ($failed) { throw "These programs do not work after installing: $($failed -join ', ')" }
