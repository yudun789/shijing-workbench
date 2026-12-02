param([switch]$NoBrowser)
$ErrorActionPreference = 'Stop'
try {
    & (Join-Path $PSScriptRoot 'launch.ps1') -NoBrowser
    & (Join-Path $PSScriptRoot 'launch_openfilm.ps1')
    if (-not $NoBrowser) { Start-Process 'http://127.0.0.1:18744/production.html' }
} catch {
    if ($NoBrowser) { throw }
    Add-Type -AssemblyName PresentationFramework
    [System.Windows.MessageBox]::Show(('启动未完成：' + $_.Exception.Message), '拾璟') | Out-Null
}
