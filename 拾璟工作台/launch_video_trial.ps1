$ErrorActionPreference = 'Stop'
& (Join-Path $PSScriptRoot 'launch.ps1') -NoBrowser
& (Join-Path $PSScriptRoot 'launch_openfilm.ps1')
Start-Process 'http://127.0.0.1:18744/sample/openfilm%E8%AF%95%E6%8E%A5/%E8%AF%95%E6%8E%A5%E5%AE%A1%E9%98%85.html'
