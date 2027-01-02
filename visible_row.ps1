# Interactive, opt-in OCR for explicitly selected rows. The console must stay open.
param([int]$OwnerId, [ValidateRange(1,3)][int]$Count=1)
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
if ($OwnerId -le 0 -or ![Console]::IsOutputRedirected) { exit 2 }
Add-Type -AssemblyName System.Drawing,System.Windows.Forms,System.Runtime.WindowsRuntime
$null=[Windows.Storage.Streams.InMemoryRandomAccessStream,Windows.Storage.Streams,ContentType=WindowsRuntime]
$null=[Windows.Graphics.Imaging.BitmapDecoder,Windows.Foundation,ContentType=WindowsRuntime]
$null=[Windows.Graphics.Imaging.SoftwareBitmap,Windows.Foundation,ContentType=WindowsRuntime]
$null=[Windows.Media.Ocr.OcrResult,Windows.Foundation,ContentType=WindowsRuntime]
$engine=[Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]::TryCreateFromUserProfileLanguages()
$method=[System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
} | Select-Object -First 1
function Read-Result($op,[Type]$type){
 $t=$method.MakeGenericMethod($type).Invoke($null,@($op))
 if(!$t.Wait(10000)){throw 'timeout'}
 return $t.Result
}
function Read-Lines($bmp,$scale,$boost){
 $mem=[Windows.Storage.Streams.InMemoryRandomAccessStream]::new()
 $stream=[System.IO.WindowsRuntimeStreamExtensions]::AsStreamForWrite($mem)
 $scaled=[Drawing.Bitmap]::new([int]($bmp.Width*$scale),[int]($bmp.Height*$scale))
 $g=[Drawing.Graphics]::FromImage($scaled)
 try{
  $g.InterpolationMode='HighQualityBicubic'
  if ($boost){
   $matrix=[Drawing.Imaging.ColorMatrix]::new()
   $matrix.Matrix00=2.8;$matrix.Matrix11=2.8;$matrix.Matrix22=2.8
   $matrix.Matrix40=-1.72;$matrix.Matrix41=-1.72;$matrix.Matrix42=-1.72
   $attr=[Drawing.Imaging.ImageAttributes]::new()
   $attr.SetColorMatrix($matrix)
   $g.DrawImage($bmp,[Drawing.Rectangle]::new(0,0,$scaled.Width,$scaled.Height),0,0,$bmp.Width,$bmp.Height,[Drawing.GraphicsUnit]::Pixel,$attr)
   $attr.Dispose()
  } else {$g.DrawImage($bmp,0,0,$scaled.Width,$scaled.Height)}
  $scaled.Save($stream,[Drawing.Imaging.ImageFormat]::Bmp)
  $stream.Flush()
  $mem.Seek(0)
  $decoder=Read-Result ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($mem)) ([Windows.Graphics.Imaging.BitmapDecoder])
  $soft=Read-Result ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
  try {
   $result=Read-Result ($engine.RecognizeAsync($soft)) ([Windows.Media.Ocr.OcrResult])
   foreach ($line in $result.Lines) {
    $text = $line.Text.Trim()
    if ($text) { Write-Output $text }
   }
  }finally{$soft.Dispose()}
 }finally{$g.Dispose();$scaled.Dispose();$stream.Dispose();$mem.Dispose()}
}
Add-Type -TypeDefinition @"
using System;
using System.Runtime.InteropServices;
public class BoundsCheck {
 [DllImport("user32.dll")] public static extern bool SetProcessDPIAware();
 [DllImport("user32.dll")] public static extern IntPtr WindowFromPoint(long point);
 [DllImport("user32.dll")] public static extern int GetWindowThreadProcessId(IntPtr w,out int pid);
 public static int Owner(int x,int y){int pid; GetWindowThreadProcessId(WindowFromPoint(((long)y<<32)|(uint)x),out pid);return pid;}
}
"@
$null=[BoundsCheck]::SetProcessDPIAware()
function Select-Region([int]$Index) {
$form=[Windows.Forms.Form]::new()
$form.FormBorderStyle='None'
$form.StartPosition='Manual'
$form.Bounds=[Windows.Forms.SystemInformation]::VirtualScreen
$form.BackColor=[Drawing.Color]::Black
$form.Opacity=0.18
$form.TopMost=$true
$form.KeyPreview=$true
$form.Cursor=[Windows.Forms.Cursors]::Cross
$script:point=$null
$script:box=$null
$form.Add_KeyDown({if($_.KeyCode -eq 'Escape'){$script:box=$null;$form.Close()}})
$form.Add_MouseDown({if($_.Button -eq 'Left'){$script:point=[Windows.Forms.Cursor]::Position}})
$form.Add_MouseMove({
 if($script:point){
  $pos=[Windows.Forms.Cursor]::Position
  $script:box=[Drawing.Rectangle]::new([Math]::Min($pos.X,$script:point.X),[Math]::Min($pos.Y,$script:point.Y),[Math]::Abs($pos.X-$script:point.X),[Math]::Abs($pos.Y-$script:point.Y))
  $form.Invalidate()
 }
})
$form.Add_Paint({if($script:box){$r=$script:box; $_.Graphics.DrawRectangle([Drawing.Pens]::White,($r.X-$form.Left),($r.Y-$form.Top),$r.Width,$r.Height)}})
$form.Add_MouseUp({$form.Close()})
$timer=[Windows.Forms.Timer]::new()
$timer.Interval=100000
$timer.Add_Tick({$script:box=$null;$form.Close()})
$answer=[Windows.Forms.MessageBox]::Show('Select exactly TWO lines: pinned Weixin chat title and preview. Exclude avatar and time. Esc cancels.',"WeChat Digest - $Index / $Count",'OKCancel','Information','Button1',[Windows.Forms.MessageBoxOptions]::DefaultDesktopOnly)
if($answer -ne 'OK'){Write-Output 'cancelled';exit 0}
$timer.Start()
$null=$form.ShowDialog()
$timer.Stop()
$timer.Dispose()
$form.Dispose()
$b=$script:box
if(!$b){Write-Output 'cancelled';exit 0}
if($b.Width -lt 32 -or $b.Height -lt 10 -or $b.Width -gt 800 -or $b.Height -gt 185){Write-Output 'invalid size';exit 0}
Start-Sleep -Milliseconds 350
return $b
}

function Get-RegionOwner($b) {
 $owner=[BoundsCheck]::Owner($b.Left,$b.Top)
 if ($owner -le 0 -or (Get-Process -Id $owner -ErrorAction SilentlyContinue).ProcessName -ne 'Weixin') { return 0 }
 for ($x=$b.Left;$x -lt $b.Right+8;$x+=8) {
  for ($y=$b.Top;$y -lt $b.Bottom+8;$y+=8) {
   if ([BoundsCheck]::Owner([Math]::Min($x,$b.Right-1),[Math]::Min($y,$b.Bottom-1)) -ne $owner) { return 0 }
  }
 }
 return $owner
}
function Get-Preview($b, $ownerIdWeixin) {
 if ((Get-RegionOwner $b) -ne $ownerIdWeixin) { return }
 $bmp=[Drawing.Bitmap]::new($b.Width,$b.Height)
 try {
  $g=[Drawing.Graphics]::FromImage($bmp)
  try { $g.CopyFromScreen($b.Location,[Drawing.Point]::Empty,$b.Size) } finally { $g.Dispose() }
  if ((Get-RegionOwner $b) -ne $ownerIdWeixin) { return }
  $lines=@(Read-Lines $bmp 3 $false)
  # Check the same pixels before the next preview replaces them.
  $alternate=@(Read-Lines $bmp 2.4 $false)
  if ($lines.Count -ne 2) {
   $lines=$alternate
   # For short titles, the contrast pass at 3x can drop the title again.
   if ($lines.Count -eq 2) { $alternate=@(Read-Lines $bmp 2.45 $false) }
   else { $lines=@(Read-Lines $bmp 3 $true); $alternate=@() }
  } elseif ($alternate.Count -eq 2 -and $lines[1] -ceq $alternate[1] -and
            $lines[0] -cne $alternate[0] -and ($lines[0] -replace '\s','').Length -le 2) {
   # Recheck the entire pair, never stitch a title to a different body.
   $alternate=@(Read-Lines $bmp 2.45 $false)
  }
  if ($lines.Count -eq 2) {
   $confirmed=($alternate.Count -eq 2 -and $lines[0] -ceq $alternate[0] -and $lines[1] -ceq $alternate[1])
   return @{lines=$lines; confirmed=$confirmed}
  }
 } finally { $bmp.Dispose() }
}
$boxes=@()
for ($index=1; $index -le $Count; $index++) {
 $box=Select-Region $index
 foreach ($prior in $boxes) { if ($box.IntersectsWith($prior)) {exit 4} }
 $pidForBox=Get-RegionOwner $box
 if (!$pidForBox -or ($index -gt 1 -and $pidForBox -ne $ownerIdWeixin)) {exit 3}
 $ownerIdWeixin=$pidForBox
 $boxes+=$box
}
while (Get-Process -Id $OwnerId -ErrorAction SilentlyContinue) {
 $pairs=@()
 foreach ($box in $boxes) {
  $pair=Get-Preview $box $ownerIdWeixin
  if (!$pair) { $pair=@{lines=@(); confirmed=$false} }
  $pairs+=,$pair
 }
 $data=@{pairs=$pairs}
 [Console]::WriteLine((ConvertTo-Json -InputObject $data -Depth 5 -Compress))
 Start-Sleep -Milliseconds 1500
}
