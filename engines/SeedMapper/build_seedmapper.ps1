$ErrorActionPreference = "Stop"
$Here = Split-Path -Parent $MyInvocation.MyCommand.Path
$Vendor = (Join-Path $Here "vendor\cubiomes").Replace("\", "/")
$Native = Join-Path $Here "native"
$Build = Join-Path $Native "build"

function Need($Name, $Command) {
    if (-not (Get-Command $Command -ErrorAction SilentlyContinue)) {
        throw "$Name is missing. Install a MinGW-w64/MSYS2 toolchain with gcc, mingw32-make, CMake and Git, then reopen PowerShell."
    }
}
Need "Git" "git"
Need "CMake" "cmake"
Need "MinGW GCC" "gcc"
Need "MinGW Make" "mingw32-make"

if (-not (Test-Path (Join-Path $Vendor "biomes.h"))) {
    if (Test-Path $Vendor) { Remove-Item $Vendor -Recurse -Force }
    git clone --depth 1 https://github.com/xpple/cubiomes.git $Vendor
    if ($LASTEXITCODE -ne 0) { throw "Could not clone the SeedMapper cubiomes fork." }
}

$BiomeHeader = Join-Path $Vendor "biomes.h"
if (-not (Select-String -Path $BiomeHeader -Pattern "\bMC_26_4\b" -Quiet)) {
    throw "The checked-out SeedMapper cubiomes fork does not declare MC_26_4. No older-version fallback will be built."
}

if (Test-Path $Build) { Remove-Item $Build -Recurse -Force }
cmake -G "MinGW Makefiles" -S $Native -B $Build "-DCUBIOMES_ROOT=$Vendor" -DCMAKE_BUILD_TYPE=Release
if ($LASTEXITCODE -ne 0) { throw "CMake configuration failed." }
cmake --build $Build --config Release --parallel
if ($LASTEXITCODE -ne 0) { throw "Native engine compilation failed." }

$Dll = Join-Path $Build "nexus_seedmapper.dll"
if (-not (Test-Path $Dll)) { throw "Build completed but the expected DLL was not produced: $Dll" }
Write-Host "`nNEXUS SeedMapper native engine built:"
Write-Host $Dll
$PythonExe = "D:\Python\python.exe"
if (-not (Test-Path $PythonExe)) {
    $PythonCommand = Get-Command python -ErrorAction SilentlyContinue
    if ($PythonCommand) { $PythonExe = $PythonCommand.Source }
    else { Write-Warning "Python was not found automatically. Run seedmapper_engine.py --status manually."; exit 0 }
}
& $PythonExe (Join-Path $Here "seedmapper_engine.py") --status

