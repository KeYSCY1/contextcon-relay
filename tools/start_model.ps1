param([switch]$Evaluation)
$ErrorActionPreference = 'Stop'
Set-Location (Join-Path $PSScriptRoot '..')
if (!(Test-Path -LiteralPath '.local/llama/llama-server.exe')) { throw 'Run python tools/prepare_local_model.py first' }
if (Get-NetTCPConnection -LocalPort 18431 -State Listen -ErrorAction SilentlyContinue) { throw 'Port 18431 is already in use' }
if (!(Test-Path -LiteralPath '.local/model.key')) {
    python -c "from pathlib import Path; import secrets; Path('.local/model.key').write_text(secrets.token_hex(32),encoding='ascii')"
}
$modelArgs = @(
    "-m",".local/Qwen3.5-4B-Q4_K_M.gguf","--alias","relay-4b","--host","127.0.0.1","--port","18431",
    "--parallel","4","--ctx-size","32768","--n-gpu-layers","all","--no-webui","--reasoning","off",
    "--threads","4","--api-key-file",".local/model.key","--no-slots","--log-disable"
)
if ($Evaluation) { $modelArgs += @("--no-cache-prompt","--no-cache-idle-slots") }
$p = Start-Process -FilePath ".local/llama/llama-server.exe" -ArgumentList $modelArgs -WindowStyle Hidden -PassThru -RedirectStandardError ".local/llama.err.log" -RedirectStandardOutput ".local/llama.out.log"
$p.Id | Set-Content -LiteralPath .local/model.pid -Encoding ascii
for ($i=0;$i -lt 40;$i++) {
    if ($p.HasExited) { throw 'Server failed, see .local/llama.err.log' }
    try {
        if ((Invoke-RestMethod http://127.0.0.1:18431/health -TimeoutSec 2).status -eq 'ok') {
            Write-Output "Relay evaluation server running on loopback (PID $($p.Id))"
            return
        }
    } catch { }
    Start-Sleep -Seconds 1
}
throw 'Model startup timed out'
