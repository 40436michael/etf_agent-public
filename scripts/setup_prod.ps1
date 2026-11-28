# Production worktree for the scheduled runs (design 5.7): branch "prod" checked out at C:\etf_agent_prod
# with its own venv, so editing the development checkout never changes what runs at 19:30 / 05:30.
#
#   First time:  powershell -ExecutionPolicy Bypass -File scripts\setup_prod.ps1
#   Update:      git -C C:\etf_agent_prod merge --ff-only main, then run this script again
#                (it installs new requirements into the prod venv and runs the tests there)
#
# ASCII only: Windows PowerShell 5.1 reads a BOM-less script in the ANSI code page.
param(
    [string]$From = "main",
    [string]$Prod = "C:\etf_agent_prod",
    [string]$Python = "$env:LOCALAPPDATA\Programs\Python\Python314\python.exe"
)
$ErrorActionPreference = "Stop"
$repo = Split-Path -Parent $PSScriptRoot

function Invoke-Native([string]$exe, [string[]]$arguments) {
    & $exe @arguments
    if ($LASTEXITCODE -ne 0) { throw "$exe $($arguments -join ' ') exited with $LASTEXITCODE" }
}

if (-not (git -C $repo branch --list prod)) {
    Invoke-Native git @("-C", $repo, "branch", "prod", $From)
}
if (-not (Test-Path (Join-Path $Prod ".git"))) {
    Invoke-Native git @("-C", $repo, "worktree", "add", $Prod, "prod")
}
$py = Join-Path $Prod ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) {
    Invoke-Native $Python @("-m", "venv", (Join-Path $Prod ".venv"))
}
Invoke-Native $py @("-m", "pip", "install", "--quiet", "--disable-pip-version-check", "-r", (Join-Path $Prod "requirements.lock"))
Push-Location $Prod
try {
    Invoke-Native $py @("-m", "pytest", "-q", "-p", "no:cacheprovider")
} finally {
    Pop-Location
}
Write-Output "prod ready at $Prod on $(git -C $Prod rev-parse --short HEAD)"
