param([switch]$NoBrowser)
$ErrorActionPreference = 'Stop'
$taskRoot = $PSScriptRoot
$taskUrl = 'http://127.0.0.1:18744'
$taskPython = Join-Path $env:USERPROFILE '.cache/codex-runtimes/codex-primary-runtime/dependencies/python/python.exe'
function Test-Workbench {
    try {
        $taskState = Invoke-RestMethod -Uri "$taskUrl/api/state" -TimeoutSec 2
        return ($null -ne $taskState.capabilities.rule_versions) -and ($taskState.data_folder -eq (Join-Path (Split-Path $taskRoot -Parent) '拾璟数据'))
    } catch { return $false }
}
try {
    if (-not (Test-Workbench)) {
        if (-not (Test-Path -LiteralPath $taskPython)) { throw 'Python runtime was not found. See README.md.' }
        $taskStarted = Start-Process -FilePath $taskPython -ArgumentList '-u app.py' -WorkingDirectory $taskRoot -WindowStyle Hidden -RedirectStandardOutput (Join-Path $taskRoot 'startup.log') -RedirectStandardError (Join-Path $taskRoot 'startup-error.log') -PassThru
        Set-Content -LiteralPath (Join-Path $taskRoot 'server.pid') -Value $taskStarted.Id -Encoding Ascii
        $taskReady = $false
        for ($taskAttempt = 0; $taskAttempt -lt 30; $taskAttempt++) {
            if (Test-Workbench) { $taskReady = $true; break }
            Start-Sleep -Milliseconds 400
        }
        if (-not $taskReady) { throw 'Could not start the local workbench. See startup-error.log.' }
    }
    if (-not $NoBrowser) { Start-Process $taskUrl }
} catch {
    if ($NoBrowser) { throw }
    Add-Type -AssemblyName PresentationFramework
    [System.Windows.MessageBox]::Show($_.Exception.Message, 'Shijing') | Out-Null
}
