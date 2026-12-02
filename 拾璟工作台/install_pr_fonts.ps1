$ErrorActionPreference='Stop'
$taskSource=Join-Path (Split-Path $PSScriptRoot -Parent) '工具/PR文字工程字体'
$taskFonts=Join-Path $env:LOCALAPPDATA 'Microsoft/Windows/Fonts'
$taskExpected=[IO.Path]::GetFullPath((Join-Path $env:LOCALAPPDATA 'Microsoft/Windows/Fonts'))
if ([IO.Path]::GetFullPath($taskFonts) -ne $taskExpected) { throw '字体安装目录不符' }
New-Item -ItemType Directory -Path $taskFonts -Force | Out-Null
$taskKey='HKCU:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts'
if (-not (Test-Path -LiteralPath $taskKey)) { New-Item -Path $taskKey -Force | Out-Null }
$taskInstalled=@()
foreach($taskName in @('Body','Label','TitleFull','TitleSide')) {
  $taskFile='ShijingCourseSC-'+$taskName+'.ttf'
  $taskInput=Join-Path $taskSource $taskFile
  $taskOutput=Join-Path $taskFonts $taskFile
  if (-not (Test-Path -LiteralPath $taskInput)) { throw '缺少项目静态字体' }
  if (Test-Path -LiteralPath $taskOutput) {
    if ((Get-FileHash -LiteralPath $taskInput).Hash -ne (Get-FileHash -LiteralPath $taskOutput).Hash) { throw '已有同名字体不同，不覆盖' }
  } else { Copy-Item -LiteralPath $taskInput -Destination $taskOutput }
  New-ItemProperty -LiteralPath $taskKey -Name ('Shijing Course SC '+$taskName+' (TrueType)') -PropertyType String -Value $taskOutput -Force | Out-Null
  $taskInstalled+=@{name=$taskFile;path=$taskOutput;sha256=(Get-FileHash -LiteralPath $taskOutput).Hash}
}
$taskInstalled | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $taskSource '本机字体安装记录.json') -Encoding UTF8
Write-Output 'PR文字工程字体已为当前Windows用户准备好'
