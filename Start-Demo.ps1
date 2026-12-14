$ErrorActionPreference = "Stop"
Push-Location $PSScriptRoot
try {
    if (Get-Command uv -ErrorAction SilentlyContinue) {
        $uv = "uv"
    } else {
        $uv = ".venv-tools\bin\uv.exe"
        if (!(Test-Path $uv)) {
            py -3 -m pip install --target .venv-tools uv==0.13.15
            if ($LASTEXITCODE) { throw "Install Python 3.12+ with pip and the Windows launcher." }
        }
    }
    & $uv sync --locked
    if ($LASTEXITCODE) { throw "Dependency setup failed." }
    & .\.venv\Scripts\python.exe -m cwp.cli @args
    if ($LASTEXITCODE) { throw "Archive startup failed." }
} finally {
    Pop-Location
}
