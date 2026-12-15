param([switch]$Check)
$ErrorActionPreference = "Stop"
Push-Location $PSScriptRoot
try {
    & .\Start-Demo.ps1 demo
    if ($Check) {
        & .\.venv\Scripts\python.exe -m cwp.pilot --check
    } else {
        & .\.venv\Scripts\python.exe -m cwp.pilot
    }
    if ($LASTEXITCODE) { throw "Discord pilot stopped." }
} finally {
    Pop-Location
}
