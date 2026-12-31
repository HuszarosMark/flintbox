"""Text from scanned PDF pages and pictures with what Windows already has: its PDF renderer, its picture decoders and its
OCR (Windows.Data.Pdf, Windows.Graphics.Imaging, Windows.Media.Ocr). Nothing is installed and nothing leaves the computer. It reads the languages whose Windows language
pack has text recognition. Windows PowerShell gives access to both, so no extra Python package is needed either."""
from __future__ import annotations

import contextlib
import json
import os
import subprocess
from collections.abc import Callable
from pathlib import Path

IS_WIN = os.name == "nt"
PAGE_SECONDS = 20
TIFF_PAGES = 50  # of one picture file
BATCH = 20  # pages for one PowerShell process: it cannot be stopped in the middle
# no double quotes in here: it is passed as one command line argument
COMMON = r"""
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
"""
SCRIPT = COMMON + r"""
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if (-not $engine) { throw 'no language with text recognition is installed in Windows' }
$file = Wait-Op ([Windows.Storage.StorageFile]::GetFileFromPathAsync($job.path)) ([Windows.Storage.StorageFile])
$pdf = Wait-Op ([Windows.Data.Pdf.PdfDocument]::LoadFromFileAsync($file)) ([Windows.Data.Pdf.PdfDocument])
foreach ($n in $job.pages) { try {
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
} catch { [Console]::Error.WriteLine($_.Exception.Message) } }
"""

# A picture upright (as the camera says), on white where it is transparent, small ones enlarged: the OCR needs letters of some size.
# With $job.jpeg also a small JPEG for a model that describes pictures.
PICTURES = COMMON + r"""
$null = [Windows.Graphics.Imaging.BitmapEncoder, Windows.Graphics, ContentType = WindowsRuntime]
$null = [Windows.Storage.Streams.DataReader, Windows.Storage.Streams, ContentType = WindowsRuntime]
Add-Type -AssemblyName System.Drawing
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if (-not $engine -and -not $job.jpeg) { throw 'no language with text recognition is installed in Windows' }
$most = [Windows.Media.Ocr.OcrEngine]::MaxImageDimension - 10
function Get-Decoder($stream) { Wait-Op ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync([System.IO.WindowsRuntimeStreamExtensions]::AsRandomAccessStream($stream))) ([Windows.Graphics.Imaging.BitmapDecoder]) }
function Get-Bitmap($dec, $long) {
  $t = New-Object Windows.Graphics.Imaging.BitmapTransform
  $scale = $long / [Math]::Max($dec.PixelWidth, $dec.PixelHeight)
  $t.ScaledWidth = [uint32][Math]::Max(1, $dec.PixelWidth * $scale); $t.ScaledHeight = [uint32][Math]::Max(1, $dec.PixelHeight * $scale)
  $t.InterpolationMode = 'Fant'
  Wait-Op ($dec.GetSoftwareBitmapAsync('Bgra8', 'Ignore', $t, 'RespectExifOrientation', 'ColorManageToSRgb')) ([Windows.Graphics.Imaging.SoftwareBitmap])
}
for ($i = 0; $i -lt $job.paths.Count; $i++) {
  $fs = $null; $white = $null; $r = @{ i = $i; text = ''; jpeg = '' }
  try {
    $fs = New-Object IO.FileStream $job.paths[$i], 'Open', 'Read', 'ReadWrite, Delete'
    $dec = Get-Decoder $fs
    $w = $dec.PixelWidth; $h = $dec.PixelHeight
    if ([Math]::Min($w, $h) -ge 50) {
      if ($dec.BitmapAlphaMode -ne 'Ignore' -and $job.paths[$i] -match '\.(png|gif)$' -and [long]$w * $h -lt 40000000) {
        $fs.Position = 0; $from = [Drawing.Image]::FromStream($fs)
        $to = New-Object Drawing.Bitmap ([int]$w), ([int]$h), ([Drawing.Imaging.PixelFormat]::Format24bppRgb); $g = [Drawing.Graphics]::FromImage($to)
        $g.Clear([Drawing.Color]::White); $g.DrawImage($from, 0, 0, [int]$w, [int]$h); $g.Dispose(); $from.Dispose()
        $white = New-Object IO.MemoryStream; $to.Save($white, [Drawing.Imaging.ImageFormat]::Bmp); $to.Dispose(); $white.Position = 0
        $dec = Get-Decoder $white
      }
      $long = [Math]::Max($w, $h)
      if ($engine) {
        $pages = 1; if ($job.paths[$i] -match '\.tiff?$') { $pages = $dec.FrameCount }  # a fax or a scan
        if ($pages -gt $job.pages) { $r.note = 'only the first ' + $job.pages + ' of ' + $pages + ' pages were read'; $pages = $job.pages }
        $r.text = @(for ($k = 0; $k -lt $pages; $k++) {
          $from = $dec; if ($k) { $from = Wait-Op ($dec.GetFrameAsync([uint32]$k)) ([Windows.Graphics.Imaging.BitmapFrame]) }
          $l = [Math]::Max($from.PixelWidth, $from.PixelHeight)
          $bmp = Get-Bitmap $from ([Math]::Min($most, [Math]::Max($l, [Math]::Min(2.6 * $l, 2340))))
          $t = ((Wait-Op ($engine.RecognizeAsync($bmp)) ([Windows.Media.Ocr.OcrResult])).Lines | ForEach-Object { $_.Text }) -join [string][char]10
          $bmp.Dispose()
          if ($pages -gt 1) { if ($t) { '[page ' + ($k + 1) + ']' + [char]10 + $t } } else { $t }
        }) -join [string][char]10
      }
      if ($job.jpeg) {
        $bmp = Get-Bitmap $dec ([Math]::Min(768, $long)); $s = New-Object Windows.Storage.Streams.InMemoryRandomAccessStream
        $enc = Wait-Op ([Windows.Graphics.Imaging.BitmapEncoder]::CreateAsync([Windows.Graphics.Imaging.BitmapEncoder]::JpegEncoderId, $s)) ([Windows.Graphics.Imaging.BitmapEncoder])
        $enc.SetSoftwareBitmap($bmp); Wait-Act ($enc.FlushAsync())
        $all = New-Object IO.MemoryStream; $s.Seek(0); $in = [System.IO.WindowsRuntimeStreamExtensions]::AsStreamForRead($s); $in.CopyTo($all)
        $r.jpeg = [Convert]::ToBase64String($all.ToArray()); $bmp.Dispose(); $s.Dispose()
      }
    }
  } catch { $e = $_.Exception; while ($e.InnerException) { $e = $e.InnerException }; $r = @{ i = $i; error = $e.Message } }
  finally { if ($white) { $white.Dispose() }; if ($fs) { $fs.Dispose() } }
  [Console]::Out.WriteLine(($r | ConvertTo-Json -Compress))
}
"""


def pdf_pages(path: Path, pages: list[int], stopped: Callable[[], bool] = lambda: False) -> dict[int, str]:
    """{page number from 0: its text} for the given pages; pages that cannot be read are missing. RuntimeError says why it
    does not work here at all."""
    if not IS_WIN:
        raise RuntimeError("text recognition is only available on Windows")
    out, why = {}, ""
    for i in range(0, len(pages), BATCH):
        if stopped():
            break
        found, why = _batch(path, pages[i:i + BATCH])
        out |= found
        if not out:  # no page of the first 20: it does not work here
            raise RuntimeError(why or "text recognition failed")
    return out


def _run(script: str, job: dict, seconds: float) -> tuple[list[dict], str]:
    """(what the script wrote, its error)"""
    import base64
    exe = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    try:
        r = subprocess.run([str(exe), "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True,
                           stdin=subprocess.DEVNULL, timeout=seconds,
                           env={**os.environ, "FLINTBOX_OCR_JOB": base64.b64encode(json.dumps(job, ensure_ascii=False).encode("utf-8", "replace")).decode()},
                           creationflags=subprocess.CREATE_NO_WINDOW)
        raw, err = r.stdout, r.stderr.decode("utf-8", "replace").strip()
    except subprocess.TimeoutExpired as e:  # what it has read until then counts
        raw, err = e.stdout or b"", "text recognition did not finish in time"
    except OSError as e:
        raise RuntimeError(f"text recognition did not start ({e})") from e
    out = []
    for line in raw.decode("utf-8", "replace").splitlines():
        with contextlib.suppress(ValueError):
            if isinstance(d := json.loads(line), dict):
                out.append(d)
    return out, (err.splitlines() or [""])[0][:200]


def _batch(path: Path, pages: list[int]) -> tuple[dict[int, str], str]:
    found, why = _run(SCRIPT, {"path": str(Path(path).resolve()), "pages": pages}, 60 + PAGE_SECONDS * len(pages))
    return {int(d["page"]): str(d.get("text") or "") for d in found if "page" in d}, why


def pictures(paths: list[Path], jpeg: bool = False) -> list[dict]:
    """[{"text", "jpeg" (base64, at most 768 pixels wide or high)} or {"error"}] for each path. RuntimeError says why it does not
    work here at all. Not more than about 20 at a time: it cannot be stopped in the middle."""
    if not IS_WIN:
        raise RuntimeError("reading pictures is only available on Windows")
    out: list[dict] = []
    empty, works = 0, False
    while len(out) < len(paths):
        rest = paths[len(out):]
        found, why = _run(PICTURES, {"paths": [str(p) for p in rest], "jpeg": jpeg, "pages": TIFF_PAGES}, 60 + PAGE_SECONDS * len(rest))
        out += found
        works, empty = works or bool(found), 0 if found else empty + 1
        if len(found) < len(rest):  # it ended at this picture: the next ones get a new start
            if not works and (empty > 1 or len(paths) == 1):  # it does not work here at all
                raise RuntimeError(why or "text recognition failed")
            out.append({"error": why or "Windows gave up on it"})
    return out
