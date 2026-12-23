"""Text from scanned PDF pages with what Windows already has: its PDF renderer and its OCR (Windows.Data.Pdf,
Windows.Media.Ocr). Nothing is installed and nothing leaves the computer. It reads the languages whose Windows language
pack has text recognition. Windows PowerShell gives access to both, so no extra Python package is needed either."""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

IS_WIN = os.name == "nt"
PAGE_SECONDS = 20
# no double quotes in here: it is passed as one command line argument
SCRIPT = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding $false
$job = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($env:FLINTBOX_OCR_JOB)) | ConvertFrom-Json
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
$null = [Windows.Storage.Streams.InMemoryRandomAccessStream, Windows.Storage.Streams, ContentType = WindowsRuntime]
$null = [Windows.Data.Pdf.PdfDocument, Windows.Data.Pdf, ContentType = WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics, ContentType = WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
$ext = [System.WindowsRuntimeSystemExtensions].GetMethods()
$op = $ext | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' } | Select-Object -First 1
$act = $ext | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncAction' } | Select-Object -First 1
function Wait-Op($o, $type) { $t = $op.MakeGenericMethod($type).Invoke($null, @($o)); $t.Wait(); $t.Result }
function Wait-Act($o) { $act.Invoke($null, @($o)).Wait() }
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if (-not $engine) { throw 'no language with text recognition is installed in Windows' }
$file = Wait-Op ([Windows.Storage.StorageFile]::GetFileFromPathAsync($job.path)) ([Windows.Storage.StorageFile])
$pdf = Wait-Op ([Windows.Data.Pdf.PdfDocument]::LoadFromFileAsync($file)) ([Windows.Data.Pdf.PdfDocument])
foreach ($n in $job.pages) {
  $page = $pdf.GetPage([uint32]$n)
  $opt = New-Object Windows.Data.Pdf.PdfPageRenderOptions
  $long = [Math]::Max($page.Size.Width, $page.Size.Height)
  $scale = [Math]::Min(2.6, ([Windows.Media.Ocr.OcrEngine]::MaxImageDimension - 10) / $long)
  $opt.DestinationWidth = [uint32]($page.Size.Width * $scale)
  $s = New-Object Windows.Storage.Streams.InMemoryRandomAccessStream
  Wait-Act ($page.RenderToStreamAsync($s, $opt))
  $dec = Wait-Op ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($s)) ([Windows.Graphics.Imaging.BitmapDecoder])
  $bmp = Wait-Op ($dec.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
  $r = Wait-Op ($engine.RecognizeAsync($bmp)) ([Windows.Media.Ocr.OcrResult])
  $text = ($r.Lines | ForEach-Object { $_.Text }) -join [string][char]10
  [Console]::Out.WriteLine((@{ page = $n; text = $text } | ConvertTo-Json -Compress))
  $bmp.Dispose(); $s.Dispose(); $page.Dispose()
}
"""


def pdf_pages(path: Path, pages: list[int]) -> dict[int, str]:
    """{page number from 0: its text} for the given pages. RuntimeError says why it does not work here."""
    if not IS_WIN:
        raise RuntimeError("text recognition is only available on Windows")
    import base64
    job = base64.b64encode(json.dumps({"path": str(Path(path).resolve()), "pages": pages}).encode()).decode()
    exe = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    try:
        r = subprocess.run([str(exe), "-NoProfile", "-NonInteractive", "-Command", SCRIPT], capture_output=True,
                           stdin=subprocess.DEVNULL, timeout=60 + PAGE_SECONDS * len(pages),
                           env={**os.environ, "FLINTBOX_OCR_JOB": job}, creationflags=subprocess.CREATE_NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise RuntimeError(f"text recognition did not finish ({e.__class__.__name__})") from e
    out = {}
    for line in r.stdout.decode("utf-8", "replace").splitlines():
        try:
            d = json.loads(line)
            out[int(d["page"])] = str(d["text"] or "")
        except (ValueError, KeyError, TypeError):
            continue
    if not out:
        raise RuntimeError((r.stderr.decode("utf-8", "replace").strip().splitlines() or ["text recognition failed"])[0][:200])
    return out
