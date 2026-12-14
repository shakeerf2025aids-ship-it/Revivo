[CmdletBinding()]
param(
    [string]$ColmapPath = "C:\Tools\COLMAP\COLMAP.bat"
)

$ErrorActionPreference = "Stop"

Write-Host "REVIVO COLMAP diagnostic (read-only)"
Write-Host "Configured candidate: $ColmapPath"

if (-not (Test-Path -LiteralPath $ColmapPath -PathType Leaf)) {
    Write-Error "COLMAP launcher was not found. Check the extraction path. No installation or security changes were made."
    exit 2
}

try {
    $output = & $ColmapPath -h 2>&1
    $exitCode = $LASTEXITCODE
    $output | Select-Object -First 12 | ForEach-Object { Write-Output $_ }

    if ($exitCode -ne 0) {
        Write-Error "COLMAP returned exit code $exitCode. Check the launcher and Windows Application Control events."
        exit $exitCode
    }

    Write-Host "COLMAP launcher executed successfully."
    exit 0
}
catch {
    Write-Error "COLMAP could not be executed: $($_.Exception.Message)"
    Write-Error "If Windows Application Control blocked it, stop and request administrator review. This script does not change security policy."
    exit 3
}
