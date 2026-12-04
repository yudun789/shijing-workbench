param(
    [string]$RuntimeDir = (Join-Path $PSScriptRoot '..\..\拾璟工作台'),
    [switch]$Apply,
    [switch]$Force
)

$originalConsoleOutputEncoding = [Console]::OutputEncoding
$originalOutputEncoding = $OutputEncoding
try {
    [Console]::OutputEncoding = [Text.Encoding]::UTF8
    $OutputEncoding = [Text.Encoding]::UTF8
$ErrorActionPreference = 'Stop'
$repo = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$runtime = [IO.Path]::GetFullPath($RuntimeDir)
$source = Join-Path $repo '拾璟工作台'
if (-not (Test-Path -LiteralPath $runtime -PathType Container)) {
    throw "运行目录不存在：$runtime"
}
if (-not (Test-Path -LiteralPath $source -PathType Container)) {
    throw "仓库源码目录不存在：$source"
}

Push-Location -LiteralPath $repo
try {
    $status = @(git -c core.quotepath=false status --porcelain)
    if ($LASTEXITCODE -ne 0) { throw '无法检查 Git 工作区状态' }
    if ($status.Count -gt 0) { throw "Git 工作区不干净，同步已阻断：`n$($status -join "`n")" }
    $commit = (git rev-parse HEAD).Trim()
    if ($LASTEXITCODE -ne 0) { throw '无法读取 HEAD' }
    $tracked = @(git -c core.quotepath=false ls-files -- '拾璟工作台/')
    if ($LASTEXITCODE -ne 0) { throw '无法读取 Git 跟踪清单' }
} finally {
    Pop-Location
}

function Hash-File([string]$path) {
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { return $null }
    return (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash.ToLowerInvariant()
}

$manifestPath = Join-Path $runtime '.sync-manifest.json'
$previous = @{}
if (Test-Path -LiteralPath $manifestPath -PathType Leaf) {
    $manifest = Get-Content -LiteralPath $manifestPath -Raw -Encoding UTF8 | ConvertFrom-Json
    foreach ($property in $manifest.files.PSObject.Properties) {
        $previous[$property.Name] = [string]$property.Value
    }
}

$updates = @()
$new = @()
$unchanged = @()
$drift = @()
$trackedRelative = @{}
$expected = @{}
foreach ($gitPath in $tracked) {
    $relative = $gitPath.Substring('拾璟工作台/'.Length)
    $trackedRelative[$relative] = $true
    $from = Join-Path $source ($relative.Replace('/', [IO.Path]::DirectorySeparatorChar))
    $to = Join-Path $runtime ($relative.Replace('/', [IO.Path]::DirectorySeparatorChar))
    $sourceHash = Hash-File $from
    if (-not $sourceHash) { throw "Git 跟踪文件缺失：$from" }
    $expected[$relative] = $sourceHash
    $targetHash = Hash-File $to
    if ($previous.ContainsKey($relative) -and $targetHash -ne $previous[$relative]) {
        $drift += $relative
    }
    if (-not $targetHash) { $new += $relative }
    elseif ($targetHash -eq $sourceHash) { $unchanged += $relative }
    else { $updates += $relative }
}
foreach ($relative in $previous.Keys) {
    if ($trackedRelative.ContainsKey($relative)) { continue }
    $to = Join-Path $runtime ($relative.Replace('/', [IO.Path]::DirectorySeparatorChar))
    if ((Hash-File $to) -ne $previous[$relative]) { $drift += $relative }
}
$preserved = @(Get-ChildItem -LiteralPath $runtime -File -Recurse | Where-Object {
    $relative = $_.FullName.Substring($runtime.Length).TrimStart('\', '/').Replace('\', '/')
    -not $trackedRelative.ContainsKey($relative) -and $relative -ne '.sync-manifest.json'
})

Write-Output "HEAD: $commit"
Write-Output "运行目录: $runtime"
Write-Output "模式: $(if ($Apply) { 'Apply' } else { 'Dry-Run（零写入）' })"
Write-Output "新增: $($new.Count); 更新: $($updates.Count); 未变更: $($unchanged.Count); 保留未跟踪: $($preserved.Count); 漂移: $($drift.Count)"
foreach ($path in $new) { Write-Output "新增 $path" }
foreach ($path in $updates) { Write-Output "更新 $path" }
foreach ($path in $drift) { Write-Output "漂移 $path" }
if ($drift.Count -and -not $Force) { throw '运行目录存在相对上次同步清单的本地漂移；需明确确认后使用 -Force' }
if (-not $Apply) { return }

$listener = $null
try {
    $listener = [Net.Sockets.TcpClient]::new()
    $listener.Connect('127.0.0.1', 18744)
    throw '18744 端口正在运行；请先停止工作台服务'
} catch [Net.Sockets.SocketException] {
    # Connection refused means no listener on the production port.
} finally {
    if ($listener) { $listener.Dispose() }
}
foreach ($relative in @($new) + @($updates)) {
    $from = Join-Path $source ($relative.Replace('/', [IO.Path]::DirectorySeparatorChar))
    $to = Join-Path $runtime ($relative.Replace('/', [IO.Path]::DirectorySeparatorChar))
    New-Item -ItemType Directory -Path (Split-Path -Parent $to) -Force | Out-Null
    Copy-Item -LiteralPath $from -Destination $to -Force
}
foreach ($relative in $expected.Keys) {
    $to = Join-Path $runtime ($relative.Replace('/', [IO.Path]::DirectorySeparatorChar))
    if ((Hash-File $to) -ne $expected[$relative]) { throw "同步后 SHA-256 回读不一致：$relative" }
}
$record = [ordered]@{commit=$commit; synced_at=[DateTime]::UtcNow.ToString('o'); files=$expected}
$record | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath $manifestPath -Encoding UTF8
Write-Output "已同步并回读核对 $($expected.Count) 个文件"
} finally {
    [Console]::OutputEncoding = $originalConsoleOutputEncoding
    $OutputEncoding = $originalOutputEncoding
}
