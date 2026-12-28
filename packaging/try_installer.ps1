# Tries the finished installer the way a user meets it: installs the previous release, works with it, updates it while it runs,
# starts every program with its window, asks each one for its version, tries the bundled tools, and removes everything again. Only on GitHub's build machine: it would replace an installed Flintbox.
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

function Start-Flintbox([string]$name, [string]$data, [int]$port) {
    $env:FLINTBOX_HOME, $env:FLINTBOX_PORT = $data, $port
    Start-Process (Join-Path $app "$name.exe") -PassThru
}

function Ask-Flintbox([string]$data, [int]$port, [string]$path, [string]$method = "GET", $body = $null) {
    $token = (Get-Content (Join-Path $data ".api-token") -Raw).Trim()
    $more = if ($body) { @{ Body = ($body | ConvertTo-Json); ContentType = "application/json" } } else { @{} }
    Invoke-RestMethod "http://127.0.0.1:$port$path" -Method $method -Headers @{ "x-flintbox-token" = $token } -TimeoutSec 10 @more
}

function Wait-Flintbox([string]$data, [int]$port) {
    $end = (Get-Date).AddSeconds(120)
    while ((Get-Date) -lt $end) {
        try { return Ask-Flintbox $data $port "/api/app" } catch { $script:why = $_.Exception.Message; Start-Sleep -Milliseconds 500 }
    }
}

# all programs, without the training environment (a download of 6 GB)
$options = "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/DIR=`"$app`"", "/COMPONENTS=core,rag,dataprep,modelbuilder,serve"
$failed = @()

# the release before this one, with a conversation and a changed setting, still running while the new one is installed
$old = gh release list --exclude-drafts --limit 10 --json tagName -q '.[].tagName' | Where-Object { $_ -ne "v$Version" } | Select-Object -First 1
gh release download $old -p "Flintbox-Setup-*.exe" -D (Join-Path $root "old")
if ($LASTEXITCODE) { throw "The previous release $old could not be downloaded" }
Run-Setup (Get-ChildItem (Join-Path $root "old") -Filter *.exe)[0].FullName ($options + "/LOG=`"$root\setup-old.log`"") 15
$kept = Join-Path $root "data-kept"
$p = Start-Flintbox "Flintbox" $kept 18100
$before = Wait-Flintbox $kept 18100
if (-not $before) { throw "$old does not start: $why" }
$chat = Ask-Flintbox $kept 18100 "/api/sessions" "POST" @{ workspace = "$root" }
Ask-Flintbox $kept 18100 "/api/data" "PUT" @{ daily = $false } | Out-Null

Run-Setup (Resolve-Path $Setup).Path ($options + "/LOG=`"$root\setup.log`"") 15
if ($p.HasExited) { "ok      Setup closed the running Flintbox $($before.version)" }
else { $failed += "update of a running program"; "FAILED  Flintbox $($before.version) still runs after the update"; Stop-Process -Id $p.Id -Force }
$p = Start-Flintbox "Flintbox" $kept 18140
$after = Wait-Flintbox $kept 18140
$there = try { (Ask-Flintbox $kept 18140 "/api/sessions/$($chat.id)").id -eq $chat.id } catch { $false }
$daily = try { (Ask-Flintbox $kept 18140 "/api/data").daily } catch { "no answer" }
if ($after.version -eq $Version -and $there -and $daily -eq $false) { "ok      update $($before.version) -> $($after.version): conversation and settings are there" }
else { $failed += "update"; "FAILED  update: version '$($after.version)', conversation there: $there, changed setting: $daily  $why" }
Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue

# the tools that come with it
foreach ($t in @("uv\uv.exe", "--version"), @("git\cmd\git.exe", "--version"), @("node\node.exe", "--version"), @("rg\rg.exe", "--version"), @("llama.cpp\llama-server.exe", "--version")) {
    $file = Join-Path $app "tools\$($t[0])"
    $said = if (Test-Path $file) { (& $file $t[1] 2>&1 | Select-Object -First 3) -join " " } else { "missing" }
    if ((Test-Path $file) -and $LASTEXITCODE -eq 0) { "ok      $($t[0]): $said" } else { $failed += $t[0]; "FAILED  $($t[0]): $said" }
}

$port = 18200
foreach ($name in "Flintbox", "Flintbox RAG", "Flintbox Data Prep", "Flintbox Model Builder", "Flintbox Serve") {
    $port += 40
    $data = Join-Path $root "data-$port"   # its own empty data folder, as at the first start
    $p = Start-Flintbox $name $data $port
    $answer = Wait-Flintbox $data $port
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
if (Test-Path (Join-Path $kept "config.json")) { "ok      the user's data is still there after removing the program" }
else { $failed += "removing"; "FAILED  removing the program deleted the user's data" }
if ($failed) { throw "These programs do not work after installing: $($failed -join ', ')" }
