$ErrorActionPreference = 'Stop'
Set-Location (Join-Path $PSScriptRoot '..')
$p = Get-Process -Id ([int](Get-Content -LiteralPath .local/model.pid)) -ErrorAction SilentlyContinue
if ($p -and $p.Path -eq (Resolve-Path '.local/llama/llama-server.exe').Path) {
    Stop-Process -Id $p.Id
    $p.WaitForExit(5000) | Out-Null
} else { Write-Output 'No matching server to stop' }
