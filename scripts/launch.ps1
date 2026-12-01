param([switch]$Admin)
$projectRoot=Split-Path -Parent $PSScriptRoot
$runtime=Join-Path $projectRoot '.runtime\python.exe'
if (-not (Test-Path -LiteralPath $runtime)) { $runtime=Join-Path $projectRoot '.venv\Scripts\python.exe' }
if (-not (Test-Path -LiteralPath $runtime)) { Write-Host 'Run install.bat first.'; Read-Host 'Press Enter'; exit 1 }
$arguments=@('scripts/run.py')
if ($Admin) { $arguments+= '--admin' }
Start-Process -FilePath $runtime -ArgumentList $arguments -WorkingDirectory $projectRoot -WindowStyle Hidden -RedirectStandardOutput (Join-Path $projectRoot 'logs-supervisor.txt') -RedirectStandardError (Join-Path $projectRoot 'logs-supervisor-error.txt')
