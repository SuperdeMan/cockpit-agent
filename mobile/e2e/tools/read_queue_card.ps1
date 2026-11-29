# Windows PowerShell 5.1。对通过 stdin 传入的 OPPO 截图做本机 OCR，只保存队列卡附近的裁图。
param([Parameter(Mandatory)][string]$CropPath, [Parameter(Mandatory)][int]$ComposerTop)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
Add-Type -AssemblyName System.Drawing
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.SoftwareBitmap, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrResult, Windows.Foundation, ContentType=WindowsRuntime]
$null = [Windows.Globalization.Language, Windows.Globalization, ContentType=WindowsRuntime]

$asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetGenericArguments().Length -eq 1 -and
    $_.GetParameters().Length -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
} | Select-Object -First 1
function Await-Result($Operation, [type]$ResultType) {
    $task = $asTask.MakeGenericMethod($ResultType).Invoke($null, @($Operation))
    $task.Wait()
    return $task.Result
}

$raw = [Convert]::FromBase64String([Console]::In.ReadToEnd())
$stream = [IO.MemoryStream]::new($raw, $false)
$random = [System.IO.WindowsRuntimeStreamExtensions]::AsRandomAccessStream($stream)
$decoder = Await-Result ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($random)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bitmap = Await-Result ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage([Windows.Globalization.Language]::new('zh-Hans-CN'))
if (-not $engine) { throw 'The Windows Simplified Chinese OCR language is unavailable.' }
$result = Await-Result ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
$lines = @($result.Lines)
function Get-QueueText([string]$Text) {
    # 中文本机识别器偶尔将这两个形声字输出为偏旁和声旁。
    return (($Text -replace '\s','').Replace('氵肖','消').Replace('衤卜','补'))
}
$matching = @($lines | Where-Object { (Get-QueueText $_.Text) -match '条消息排队中|连上后自动补发' })
$compact = Get-QueueText ($matching.Text -join '')
$digits = [regex]::Match($compact, '(?<![0-9])([0-9]+)条消息排队中').Groups[1].Value
$instruction = $compact.Contains('连上后自动补发')

# OCR 命中时只留文字行。未命中时保留输入框上方的一小块，供本机复核，不导出整屏或 OCR 全文。
$w = $bitmap.PixelWidth
$h = $bitmap.PixelHeight
if ($matching.Count) {
    $words = @($matching | ForEach-Object { $_.Words })
    $left = [Math]::Max(0, [int](($words | ForEach-Object { $_.BoundingRect.X } | Measure-Object -Minimum).Minimum) - 10)
    $top = [Math]::Max(0, [int](($words | ForEach-Object { $_.BoundingRect.Y } | Measure-Object -Minimum).Minimum) - 8)
    $right = [Math]::Min($w, [int][Math]::Ceiling(($words | ForEach-Object { $_.BoundingRect.X + $_.BoundingRect.Width } | Measure-Object -Maximum).Maximum) + 10)
    $bottom = [Math]::Min($h, [int][Math]::Ceiling(($words | ForEach-Object { $_.BoundingRect.Y + $_.BoundingRect.Height } | Measure-Object -Maximum).Maximum) + 8)
} else {
    $left = 0; $right = $w
    $bottom = [Math]::Min($h, [Math]::Max(1, $ComposerTop))
    $top = [Math]::Max(0, $bottom - [int]($h * 0.27))
}
$imageStream = [IO.MemoryStream]::new($raw, $false)
$image = [Drawing.Bitmap]::new($imageStream)
$area = [Drawing.Rectangle]::FromLTRB($left, $top, $right, $bottom)
$crop = $image.Clone($area, $image.PixelFormat)
try {
    $crop.Save($CropPath, [Drawing.Imaging.ImageFormat]::Png)
} finally {
    $crop.Dispose(); $image.Dispose(); $imageStream.Dispose(); $bitmap.Dispose(); $random.Dispose(); $stream.Dispose()
}
[ordered]@{ queue_count_digits=$digits; resend_instruction=$instruction; recognized_lines=$lines.Count;
            crop_bounds=@($left,$top,$right,$bottom) } | ConvertTo-Json -Compress
