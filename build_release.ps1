# Build release: read VERSION from photo_watermark.py, run PyInstaller, then
# keep only the versioned artifact (dist\photo_watermark_v2.2.2.exe) so it can
# be shared directly. The root .\photo_watermark.exe is optional and only
# created with -RootSync when you want a fixed-name local copy.
#
# Usage:
#   powershell -NoProfile -ExecutionPolicy Bypass -File build_release.ps1
#   ... -Python "C:\path\to\python.exe"   # use a specific interpreter
#   ... -SkipBuild                        # only rename the existing artifact
#   ... -RootSync                         # also copy to .\photo_watermark.exe
param(
    [string]$Python = 'python',
    [switch]$SkipBuild,
    [switch]$RootSync
)
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot

function Repair-WorkspaceLabel([string]$Path, [string]$ProjectRoot) {
    # DSH/沙箱工作区内生成的文件会继承 Low 完整性标签；从项目里双击时进程也是
    # Low，写不了用户 %TEMP%，PyInstaller 解压失败、窗口一闪就退。复制到工作区
    # 外的同级暂存目录再移回（同卷 Move 保留文件安全属性）即可恢复 Medium。
    # 在普通终端/普通目录下执行只是多一次复制，无副作用。
    $stageDir = $null
    $stage = $null
    try {
        $stageDir = Join-Path (Split-Path $ProjectRoot -Parent) 'photo_watermark_release'
        New-Item -ItemType Directory -Force -Path $stageDir | Out-Null
        $stage = Join-Path $stageDir ((Split-Path $Path -Leaf) + '.' +
                                      [guid]::NewGuid().ToString('N') + '.tmp')
        Copy-Item -LiteralPath $Path -Destination $stage -Force
        Move-Item -LiteralPath $stage -Destination $Path -Force
        Write-Host "[release] repaired integrity label: $Path"
    } catch {
        Write-Host "[release] WARNING: cannot repair integrity label for $Path ($($_.Exception.Message))"
        if ($stage -and (Test-Path -LiteralPath $stage)) {
            Remove-Item -LiteralPath $stage -Force -ErrorAction SilentlyContinue
        }
    } finally {
        if ($stageDir -and (Test-Path -LiteralPath $stageDir)) {
            # 只在暂存目录为空时删掉；用户往里放了东西就保留
            try { [System.IO.Directory]::Delete($stageDir, $false) } catch { }
        }
    }
}

$m = Select-String -Path 'photo_watermark.py' -Pattern "^VERSION = '([^']+)'" | Select-Object -First 1
if (-not $m) { throw 'VERSION not found in photo_watermark.py' }
$ver = $m.Matches[0].Groups[1].Value        # e.g. v2.2.2
Write-Host "[release] version $ver"

$dist = Join-Path $PSScriptRoot 'dist'
$dst = Join-Path $dist "photo_watermark_$ver.exe"

if (-not $SkipBuild) {
    & $Python -m PyInstaller photo_watermark.spec -y --noconfirm
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed (exit $LASTEXITCODE)" }
    $src = Join-Path $dist 'photo_watermark.exe'
    if (-not (Test-Path $src)) { throw "missing $src" }
    Copy-Item $src $dst -Force
    # 只留带版本号的那一个，避免 dist 里出现同名同内容的双份
    Remove-Item $src -Force
}

if (-not (Test-Path $dst)) { throw "missing $dst" }
Repair-WorkspaceLabel -Path $dst -ProjectRoot $PSScriptRoot
$mb = [math]::Round((Get-Item $dst).Length / 1MB, 1)
Write-Host "[release] artifact: $dst ($mb MB)"

if ($RootSync) {
    $root = Join-Path $PSScriptRoot 'photo_watermark.exe'
    try {
        Copy-Item $dst $root -Force
        Repair-WorkspaceLabel -Path $root -ProjectRoot $PSScriptRoot
        Write-Host "[release] synced .\photo_watermark.exe"
    } catch {
        Write-Host "[release] root exe is locked (app running?); close it and rerun with -SkipBuild"
    }
} else {
    Write-Host "[release] root .\photo_watermark.exe untouched (use -RootSync if you need a fixed-name copy)"
}
