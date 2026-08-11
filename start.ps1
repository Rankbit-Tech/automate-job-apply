<#
.SYNOPSIS
    One command to run JobPilot: .\start.ps1

.DESCRIPTION
    First run: creates the virtual environment, installs dependencies, downloads
    Chromium, writes the config files, and opens the dashboard so you can enter your
    details, resume and company list under "Profile & files".
    Every run after that: imports the workbook, fills every pending application
    (stopping before each Submit), and opens the dashboard.

    Nothing is ever submitted by this script. Submitting is a click in the dashboard.

.EXAMPLE
    .\start.ps1
    .\start.ps1 -Headed          # watch the browser work
    .\start.ps1 -Rescan          # also revisit rows that found no role / needed manual work
    .\start.ps1 -Reload          # restart automatically when the source changes
    .\start.ps1 -NoRun           # just open the dashboard
    .\start.ps1 -Port 9000
#>
[CmdletBinding()]
param(
    [switch]$Headed,
    [switch]$NoRun,
    [switch]$Rescan,
    [switch]$Reload,
    [int]$Port
)

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$python = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
$readyStamp = Join-Path $PSScriptRoot ".venv\.jobpilot-ready"

if (-not (Test-Path $python)) {
    Write-Host "Creating the virtual environment..." -ForegroundColor Cyan
    python -m venv .venv
}

if (-not (Test-Path $readyStamp)) {
    Write-Host "Installing dependencies (first run only)..." -ForegroundColor Cyan
    & $python -m pip install --upgrade pip --quiet
    & $python -m pip install -e "." --quiet
    Write-Host "Downloading Chromium for Playwright..." -ForegroundColor Cyan
    & $python -m playwright install chromium
    New-Item -ItemType File $readyStamp | Out-Null
}

if (-not (Test-Path "config\settings.yaml")) {
    & $python -m jobpilot.cli init
}

$arguments = @("-m", "jobpilot.cli", "start")
if ($Headed) { $arguments += "--headed" }
if ($NoRun) { $arguments += "--no-run" }
if ($Rescan) { $arguments += "--rescan" }
if ($Reload) { $arguments += "--reload" }
if ($Port) { $arguments += @("--port", "$Port") }

& $python @arguments
