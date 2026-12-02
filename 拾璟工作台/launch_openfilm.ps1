$ErrorActionPreference = 'Stop'
$taskRoot = Split-Path $PSScriptRoot -Parent
$taskRuntime = Join-Path $PSScriptRoot 'openfilm_runtime.mjs'
$taskHome = Join-Path $taskRoot '拾璟数据/openfilm试接/runtime'
$taskNode = 'C:/Users/admin/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin/node.exe'
New-Item -ItemType Directory -Path $taskHome -Force | Out-Null
$taskAlive = $false
$taskHealth = $null
try { $taskHealth = Invoke-RestMethod 'http://127.0.0.1:18745/api/health' -TimeoutSec 2 } catch {}
if ($taskHealth) {
  if ($taskHealth.product -ne 'openfilm-studio') { throw 'Port 18745 is used by another service.' }
  $taskRun = Get-Content -LiteralPath (Join-Path $taskHome 'run.json') -Raw | ConvertFrom-Json
  $taskProc = Get-CimInstance Win32_Process -Filter "ProcessId = $($taskRun.pid)"
  $taskAlive = $taskProc.CommandLine -like ('*' + $taskRuntime + '*studio*')
  if (-not $taskAlive) { throw 'Another editor is running on port 18745.' }
}
if (-not $taskAlive) {
  $taskProc = Start-Process -FilePath $taskNode -ArgumentList @(('"' + $taskRuntime + '"'), 'studio') -WorkingDirectory $taskRoot -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $taskHome 'studio-out.log') -RedirectStandardError (Join-Path $taskHome 'studio-error.log')
  $taskProc.Id | Set-Content -LiteralPath (Join-Path $taskHome 'studio.pid')
}
