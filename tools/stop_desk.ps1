param([ValidateRange(1024,65535)][int]$Port = 18450)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$recordPath = Join-Path $root ".local/desk-$Port.json"
if (!(Test-Path -LiteralPath $recordPath -PathType Leaf)) { throw 'This workspace has no matching desk record.' }
$record = Get-Content -LiteralPath $recordPath -Raw -Encoding UTF8 | ConvertFrom-Json
$processId = [int]$record.pid
$job = Get-Process -Id $processId -ErrorAction SilentlyContinue
if ($job) {
    $cmdLine = (Get-CimInstance Win32_Process -Filter "ProcessId = $processId").CommandLine
    $listener = Get-NetTCPConnection -LocalAddress '127.0.0.1' -LocalPort $Port -State Listen -OwningProcess $processId -ErrorAction SilentlyContinue
    if (!$listener -or $record.port -ne $Port -or $job.Path -ne $record.exe -or
        $job.StartTime.ToUniversalTime().Ticks.ToString() -ne $record.started -or
        $cmdLine -notmatch " -B -m relay\.server --port $Port( --offline| --live [0-9]{1,2})?$") {
        throw 'The running process does not match the saved Relay instance. Left it untouched.'
    }
    Stop-Process -InputObject $job
    $null = $job.WaitForExit(5000)
    if (!$job.HasExited) { throw 'The local server is still running.' }
}
Remove-Item -LiteralPath $recordPath
Write-Output "Relay stopped on port $Port. History is preserved."
