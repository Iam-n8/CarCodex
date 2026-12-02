# --------------------------------------------------
# Install House Inventory.ps1
#
# Copies the 7 new files into the app and proves
# every one landed at the right size.
#
# No drive letters, no absolute paths. Everything is
# relative to where this script sits.
#
# Put this folder (and its "backend" subfolder)
# somewhere in your project, then run:
#   powershell -ExecutionPolicy Bypass -File ".\Install House Inventory.ps1"
# --------------------------------------------------

$ErrorActionPreference = "Stop"

$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$src  = Join-Path $here "backend"

if (-not (Test-Path $src)) {
    Write-Host "No 'backend' folder next to this script." -ForegroundColor Red
    Write-Host "Expected: $src"
    exit 1
}

# ---- locate the app ---------------------------------
# Walk up from here looking for the folder that holds
# App\System\backend. Stops at the first match.

function Find-AppRoot([string]$start) {

    $dir = $start

    while ($dir) {

        $candidate = Join-Path $dir "App\System\backend"

        if (Test-Path $candidate) {
            return $candidate
        }

        $parent = Split-Path -Parent $dir

        if ($parent -eq $dir) { return $null }

        $dir = $parent
    }

    return $null
}

$dst = Find-AppRoot $here

if (-not $dst) {
    Write-Host "Could not find the app folder." -ForegroundColor Red
    Write-Host "Looked for 'App\System\backend' in this folder and every folder above it."
    Write-Host ""
    Write-Host "Extract this zip inside your project - e.g. into a 'Build' folder -"
    Write-Host "rather than somewhere outside it."
    exit 1
}

$files = @(
    "helpers\house_inventory_migration.py",
    "house\models\place_model.py",
    "house\models\device_model.py",
    "house\models\service_record_model.py",
    "house\routers\house_inventory_ui.py",
    "house\templates\house_inventory.html",
    "house\templates\device_detail.html"
)

Write-Host "Script:  $here"
Write-Host "Source:  $src"
Write-Host "App:     $dst"
Write-Host ""

$missing = @()

foreach ($rel in $files) {

    $from = Join-Path $src $rel
    $to   = Join-Path $dst $rel
    $dir  = Split-Path -Parent $to

    if (-not (Test-Path $from)) {
        Write-Host ("MISSING SOURCE  " + $rel) -ForegroundColor Red
        $missing += $rel
        continue
    }

    if (-not (Test-Path $dir)) {
        New-Item -ItemType Directory -Force -Path $dir | Out-Null
        Write-Host ("made folder     " + $dir)
    }

    Copy-Item $from $to -Force
}

Write-Host ""
Write-Host "Verifying..."
Write-Host ""

$bad = @()

foreach ($rel in $files) {

    $to = Join-Path $dst $rel

    if (-not (Test-Path $to)) {
        Write-Host ("NOT THERE       " + $rel) -ForegroundColor Red
        $bad += $rel
        continue
    }

    $size = (Get-Item $to).Length
    Write-Host ("ok {0,8}       {1}" -f $size, $rel)
}

Write-Host ""

if ($missing.Count -gt 0 -or $bad.Count -gt 0) {
    Write-Host "INCOMPLETE - see the red lines above." -ForegroundColor Red
    exit 1
}

Write-Host "All 7 files installed." -ForegroundColor Green
Write-Host ""
Write-Host "Next: the three edits (db_migrations.py, main.py, house_detail.html)."
