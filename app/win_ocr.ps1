param(
  [Parameter(Mandatory = $true)][ValidateSet('image', 'pdf')][string]$Mode,
  [Parameter(Mandatory = $true)][string]$Path,
  [Parameter(Mandatory = $true)][string]$Out,
  [int]$MaxPages = 30,
  [int]$MaxChars = 20000,
  [string]$Lang = '',
  [int]$RenderWidth = 1800
)

# Offline OCR helper for Windows 10/11 using the built-in Windows.Media.Ocr
# engine. For PDF files it renders pages with Windows.Data.Pdf first.
# The result is always written as UTF-8 JSON to -Out so console code pages
# never corrupt Chinese text.

$ErrorActionPreference = 'Stop'
$result = @{
  ok = $false
  text = ''
  error = ''
  engine = ''
  pages = 0
  total_pages = 0
}

function Write-Result {
  $json = $result | ConvertTo-Json -Depth 4 -Compress
  $enc = New-Object System.Text.UTF8Encoding($false)
  [System.IO.File]::WriteAllText($Out, $json, $enc)
}

function Await($op, [Type]$resultType) {
  $asTask = $script:asTaskGeneric.MakeGenericMethod($resultType)
  $task = $asTask.Invoke($null, @($op))
  $task.Wait(-1) | Out-Null
  return $task.Result
}

function AwaitAction($op) {
  $task = $script:asTaskAction.Invoke($null, @($op))
  $task.Wait(-1) | Out-Null
}

function New-Engine {
  $tags = @()
  foreach ($l in [Windows.Media.Ocr.OcrEngine]::AvailableRecognizerLanguages) { $tags += $l.LanguageTag }
  $candidates = @()
  if ($Lang -ne '') { $candidates += $Lang }
  $candidates += @('zh-Hans-CN', 'zh-Hans', 'zh-CN', 'zh-Hant-TW', 'zh-Hant', 'en-US')
  foreach ($prefix in @('zh-Hans', 'zh-CN', 'zh-Hant', 'en')) {
    foreach ($t in $tags) { if ($t.StartsWith($prefix, [System.StringComparison]::OrdinalIgnoreCase)) { $candidates += $t } }
  }
  $candidates += $tags
  $seen = @{}
  foreach ($tag in $candidates) {
    if ($seen.ContainsKey($tag.ToLowerInvariant())) { continue }
    $seen[$tag.ToLowerInvariant()] = $true
    if ($tags -notcontains $tag) { continue }
    try {
      $language = New-Object Windows.Globalization.Language($tag)
      $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($language)
      if ($null -ne $engine) { return $engine }
    } catch { }
  }
  return [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
}

function Get-OcrText($bitmap, $engine) {
  $r = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
  $lines = @()
  foreach ($line in $r.Lines) {
    $text = $line.Text
    if ($null -ne $text -and $text.Trim() -ne '') { $lines += $text }
  }
  return ($lines -join "`n")
}

function Load-Bitmap([string]$filePath) {
  $file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($filePath)) ([Windows.Storage.StorageFile])
  $stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
  try {
    $decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
    $max = [double][Windows.Media.Ocr.OcrEngine]::MaxImageDimension
    if ($max -le 0) { $max = 10000 }
    $w = [double]$decoder.PixelWidth
    $h = [double]$decoder.PixelHeight
    if ($w -le $max -and $h -le $max) {
      return Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
    }
    $scale = [Math]::Min($max / $w, $max / $h)
    $transform = New-Object Windows.Graphics.Imaging.BitmapTransform
    $transform.ScaledWidth = [uint32][Math]::Max(1, [Math]::Floor($w * $scale))
    $transform.ScaledHeight = [uint32][Math]::Max(1, [Math]::Floor($h * $scale))
    return Await ($decoder.GetSoftwareBitmapAsync(
      [Windows.Graphics.Imaging.BitmapPixelFormat]::Bgra8,
      [Windows.Graphics.Imaging.BitmapAlphaMode]::Premultiplied,
      $transform,
      [Windows.Graphics.Imaging.ExifOrientationMode]::RespectExifOrientation,
      [Windows.Graphics.Imaging.ColorManagementMode]::DoNotColorManage)) ([Windows.Graphics.Imaging.SoftwareBitmap])
  } finally {
    $stream.Dispose()
  }
}

try {
  Add-Type -AssemblyName System.Runtime.WindowsRuntime
  $null = [Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
  $null = [Windows.Storage.StorageFolder, Windows.Storage, ContentType = WindowsRuntime]
  $null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
  $null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics, ContentType = WindowsRuntime]
  $null = [Windows.Graphics.Imaging.BitmapTransform, Windows.Graphics, ContentType = WindowsRuntime]
  $null = [Windows.Globalization.Language, Windows.Globalization, ContentType = WindowsRuntime]
  if ($Mode -eq 'pdf') {
    $null = [Windows.Data.Pdf.PdfDocument, Windows.Data.Pdf, ContentType = WindowsRuntime]
    $null = [Windows.Data.Pdf.PdfPageRenderOptions, Windows.Data.Pdf, ContentType = WindowsRuntime]
  }
  $script:asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
      $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
    })[0]
  $script:asTaskAction = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
      $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncAction'
    })[0]

  $engine = New-Engine
  if ($null -eq $engine) {
    throw 'No Windows OCR recognizer language is installed.'
  }
  $result.engine = $engine.RecognizerLanguage.LanguageTag

  if ($Mode -eq 'image') {
    $bitmap = Load-Bitmap $Path
    try {
      $result.text = Get-OcrText $bitmap $engine
      $result.pages = 1
      $result.total_pages = 1
      $result.ok = $true
    } finally {
      $bitmap.Dispose()
    }
  } else {
    $pdfFile = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($Path)) ([Windows.Storage.StorageFile])
    $pdf = Await ([Windows.Data.Pdf.PdfDocument]::LoadFromFileAsync($pdfFile)) ([Windows.Data.Pdf.PdfDocument])
    $result.total_pages = [int]$pdf.PageCount
    if ($pdf.PageCount -le 0) { throw 'PDF has no pages.' }

    $tempDir = Join-Path ([System.IO.Path]::GetTempPath()) ('itexe-ocr-' + [Guid]::NewGuid().ToString('N'))
    [System.IO.Directory]::CreateDirectory($tempDir) | Out-Null
    try {
      $folder = Await ([Windows.Storage.StorageFolder]::GetFolderFromPathAsync($tempDir)) ([Windows.Storage.StorageFolder])
      $builder = New-Object System.Text.StringBuilder
      $limit = [Math]::Max(1, $MaxPages)
      $target = [Math]::Max(1, $MaxChars)
      $processed = 0
      for ($i = 0; $i -lt $pdf.PageCount -and $i -lt $limit; $i++) {
        $page = $pdf.GetPage($i)
        $fileName = 'page-' + $i + '.png'
        $outFile = Await ($folder.CreateFileAsync($fileName, [Windows.Storage.CreationCollisionOption]::ReplaceExisting)) ([Windows.Storage.StorageFile])
        $stream = Await ($outFile.OpenAsync([Windows.Storage.FileAccessMode]::ReadWrite)) ([Windows.Storage.Streams.IRandomAccessStream])
        try {
          $opts = New-Object Windows.Data.Pdf.PdfPageRenderOptions
          $width = [uint32][Math]::Max(600, $RenderWidth)
          $height = [uint32][Math]::Max(1, [Math]::Round($width * $page.Size.Height / [Math]::Max(1.0, $page.Size.Width)))
          $maxDim = [uint32][Math]::Max(1, [Windows.Media.Ocr.OcrEngine]::MaxImageDimension)
          if ($width -gt $maxDim -or $height -gt $maxDim) {
            $scale = [Math]::Min($maxDim / [double]$width, $maxDim / [double]$height) * 0.98
            $width = [uint32][Math]::Max(1, [Math]::Floor($width * $scale))
            $height = [uint32][Math]::Max(1, [Math]::Floor($height * $scale))
          }
          $opts.DestinationWidth = $width
          $opts.DestinationHeight = $height
          AwaitAction ($page.RenderToStreamAsync($stream, $opts))
        } finally {
          $stream.Dispose()
        }
        $pagePath = Join-Path $tempDir $fileName
        $bitmap = Load-Bitmap $pagePath
        try {
          $text = Get-OcrText $bitmap $engine
        } finally {
          $bitmap.Dispose()
        }
        if ($text -ne '') {
          if ($builder.Length -gt 0) { [void]$builder.Append("`n`n") }
          [void]$builder.Append($text)
        }
        $processed = $i + 1
        try { [System.IO.File]::Delete($pagePath) } catch { }
        if ($builder.Length -ge $target) { break }
      }
      $result.pages = $processed
      $result.text = $builder.ToString()
      $result.ok = $true
    } finally {
      try { [System.IO.Directory]::Delete($tempDir, $true) } catch { }
    }
  }
} catch {
  $e = $_.Exception
  while ($null -ne $e.InnerException) { $e = $e.InnerException }
  $result.ok = $false
  $result.error = ($e.GetType().Name + ': ' + $e.Message)
}

try { Write-Result } catch { }
