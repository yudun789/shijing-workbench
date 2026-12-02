$ErrorActionPreference = 'Stop'
$payload = Join-Path $PSScriptRoot 'setup\payload'
$node = Join-Path $payload 'node\node.exe'
$entry = Join-Path $payload 'app\bridge\dist\index.js'
$runtime = Join-Path $PSScriptRoot 'runtime'
if (-not (Test-Path -LiteralPath $runtime)) {
    [System.IO.Directory]::CreateDirectory($runtime) | Out-Null
}
$env:PPMCP_TOKEN_FILE = Join-Path $runtime 'relay-token'
$env:PPMCP_PLUGIN_DIR = Join-Path $payload 'app\plugin'
$listener = @(Get-NetTCPConnection -LocalPort 8265 -State Listen -ErrorAction SilentlyContinue)
if ($listener.Count -gt 0) {
    Write-Output 'Port 8265 is already listening; no second bridge started. Run check-connection.mjs.'
    exit 0
}
$process = Start-Process -FilePath $node -ArgumentList @('"' + $entry + '"') -WorkingDirectory (Join-Path $payload 'app') -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $runtime 'bridge.stdout.log') -RedirectStandardError (Join-Path $runtime 'bridge.stderr.log')
[System.IO.File]::WriteAllText((Join-Path $runtime 'bridge.pid'), [string]$process.Id, [System.Text.UTF8Encoding]::new($false))
Write-Output ('Bridge process started: ' + $process.Id)
