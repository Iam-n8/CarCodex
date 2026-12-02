# --------------------------------------------------
# Install Update 3 - House Documents
#
# Copy this whole folder somewhere inside your project,
# then run from PowerShell:
#
#     & ".\Install.ps1"
#
# Nothing is attached to a drive letter: every path is
# resolved from this script's own location.
#
# It copies the new files in, prints what it did, and
# stops. It does NOT edit main.py and does NOT touch the
# database - those are two manual steps, deliberately.
# --------------------------------------------------

$ErrorActionPreference = "Stop"

$here     = $PSScriptRoot
$project  = Split-Path $here -Parent
$backend  = Join-Path $project "App\System\backend"

Write-Host ""
Write-Host "Update 3 - House Documents"
Write-Host "  package : $here"
Write-Host "  project : $project"
Write-Host "  backend : $backend"
Write-Host ""

if (-not (Test-Path $backend)) {
    Write-Host "Could not find App\System\backend next to this folder." -ForegroundColor Red
    Write-Host "Put the Update 3 folder directly inside the project folder (the one that holds App\), then run again."
    exit 1
}

$files = @(
    @{ from = "App\System\backend\helpers\document_naming.py";            to = "helpers\document_naming.py";            new = $true  },
    @{ from = "App\System\backend\helpers\house_documents.py";            to = "helpers\house_documents.py";            new = $true  },
    @{ from = "App\System\backend\house\routers\document_house.py";       to = "house\routers\document_house.py";       new = $true  },
    @{ from = "App\System\backend\house\templates\house_documents.html";  to = "house\templates\house_documents.html";  new = $true  },
    @{ from = "App\System\backend\house\templates\house_document_upload.html"; to = "house\templates\house_document_upload.html"; new = $true },
    @{ from = "App\System\backend\house\models\house_model.py";           to = "house\models\house_model.py";           new = $false }
)

foreach ($f in $files) {
    $src = Join-Path $here $f.from
    $dst = Join-Path $backend $f.to
    $dstDir = Split-Path $dst -Parent

    if (-not (Test-Path $src)) {
        Write-Host "MISSING in package: $($f.from)" -ForegroundColor Red
        exit 1
    }
    if (-not (Test-Path $dstDir)) {
        Write-Host "Target folder not found: $dstDir" -ForegroundColor Red
        exit 1
    }

    if (-not $f.new -and (Test-Path $dst)) {
        $bak = "$dst.pre-update3.bak"
        if (-not (Test-Path $bak)) {
            Copy-Item $dst $bak
            Write-Host "  backed up existing $(Split-Path $dst -Leaf) -> $(Split-Path $bak -Leaf)"
        }
    }

    Copy-Item $src $dst -Force
    $verb = if ($f.new) { "added  " } else { "updated" }
    Write-Host "  $verb $($f.to)"
}

Write-Host ""
Write-Host "Files copied. Two manual steps left:" -ForegroundColor Yellow
Write-Host ""
Write-Host "1) Register the router in main.py. Find the other house routers:"
Write-Host ""
Write-Host '     Select-String -Path ".\App\System\backend\main.py" -Pattern "include_router"'
Write-Host ""
Write-Host "   then add, next to them:"
Write-Host ""
Write-Host '     from house.routers import document_house'
Write-Host '     app.include_router(document_house.router)'
Write-Host ""
Write-Host "2) Run the checks and the migration:"
Write-Host ""
Write-Host '     python ".\Tools\Check Paths.py"'
Write-Host '     python ".\Tools\Migration 019 - House Documents.py"'
Write-Host ""
Write-Host "Then restart the app and open a house -> View Documents."
Write-Host ""
