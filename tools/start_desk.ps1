param(
    [ValidateRange(1024,65535)][int]$Port = 18450,
    [ValidateRange(0,48)][int]$Live = 0,
    [switch]$Snapshot,
    [switch]$Open
)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$localDir = Join-Path $root '.local'
$homeUrl = "http://127.0.0.1:$Port/"
$recordPath = Join-Path $localDir "desk-$Port.json"
if (!(Test-Path -LiteralPath (Join-Path $root 'web/dist/index.html') -PathType Leaf)) {
    throw 'No client build. Run npm ci and npm run build from the web directory.'
}
$python = (Get-Command python -CommandType Application | Select-Object -First 1).Source
& $python -c 'import sys;sys.exit(sys.version_info < (3,11))'
if ($LASTEXITCODE -ne 0) { throw 'Python 3.11 or newer is required.' }
if (Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue) {
    throw "Port $Port is in use. Stop the existing desk or specify another -Port."
}
if (!(Test-Path -LiteralPath $localDir -PathType Container)) {
    New-Item -Path $localDir -ItemType Directory -ErrorAction Stop | Out-Null
}
$flags = @('-B','-m','relay.server','--port',"$Port")
if ($Live -gt 0) { $flags += @('--live',"$Live") }
elseif (!$Snapshot) { $flags += '--offline' }
$job = Start-Process -FilePath $python -ArgumentList $flags -WorkingDirectory $root -PassThru -WindowStyle Hidden -RedirectStandardOutput (Join-Path $localDir "desk-$Port.out.log") -RedirectStandardError (Join-Path $localDir "desk-$Port.err.log")
try {
    for ($i=0; $i -lt 30; $i++) {
        if ($job.HasExited) { throw 'The Relay server closed during startup.' }
        $state = $null
        try { $state = Invoke-RestMethod -Uri ($homeUrl+'api/desk') -TimeoutSec 3 } catch { }
        if ($state -and $state.stories.Count -gt 0 -and $state.lessons.Count -eq 3) {
            $record = @{ pid=$job.Id; started=$job.StartTime.ToUniversalTime().Ticks.ToString(); exe=$python; port=$Port }
            $record | ConvertTo-Json -Compress | Set-Content -LiteralPath $recordPath -Encoding UTF8
            Write-Output "Relay is ready at $homeUrl"
            Write-Output "Local model $($state.model). Snapshot $([bool]$state.source.snapshot). Cloud enabled $($state.source.live)."
            if ($Open) { Start-Process -FilePath $homeUrl }
            return
        }
        Start-Sleep -Milliseconds 400
    }
    throw 'The local desk did not become ready.'
} catch {
    if (!$job.HasExited) { Stop-Process -InputObject $job }
    throw
}
