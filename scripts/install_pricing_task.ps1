param(
  [string]$TaskName = "A-Lang Pricing Sync",
  [string]$Time = "09:00",
  [switch]$Uninstall
)

$ErrorActionPreference = "Stop"
$root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$wrapper = Join-Path $PSScriptRoot "run_pricing_update.cmd"
$taskAction = 'cmd.exe /c "{0}"' -f $wrapper

if ($Uninstall) {
  & schtasks.exe /Delete /TN $TaskName /F
  exit $LASTEXITCODE
}

if (-not (Test-Path $wrapper)) {
  Write-Error ("Wrapper not found: " + $wrapper)
  exit 2
}

& schtasks.exe /Create /TN $TaskName /TR $taskAction /SC DAILY /ST $Time /F
if ($LASTEXITCODE -eq 0) {
  Write-Host ""
  Write-Host ("Scheduled task created: {0} (daily at {1})" -f $TaskName, $Time)
  Write-Host ("Manual run: " + $wrapper)
  Write-Host ('Query: schtasks /Query /TN "{0}" /V /FO LIST' -f $TaskName)
  Write-Host ('Uninstall: powershell -ExecutionPolicy Bypass -File "{0}" -Uninstall' -f $PSCommandPath)
}
exit $LASTEXITCODE