$ErrorActionPreference = 'Stop'
& (Join-Path $PSScriptRoot 'launch.ps1') -NoBrowser
& (Join-Path $PSScriptRoot 'launch_openfilm.ps1')
Start-Process 'http://127.0.0.1:18744/execution.html'
