# Build dist\BenchFlasher-Setup.exe. Does not erase or flash a board.
#
# Python: set BENCH_PYTHON to choose the interpreter, otherwise python3.11, otherwise python.
# The same interpreter makes the icon and runs PyInstaller. It needs requirements-build.txt:
#     <python> -m pip install -r requirements-build.txt
#
# Code signing (optional): set SIGN_CERT_FILE to a .pfx and SIGN_CERT_PASSWORD to its password.
# Without them the build is unsigned and Windows SmartScreen shows "unknown publisher".
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

if ($env:BENCH_PYTHON) {
    $Python = $env:BENCH_PYTHON
} elseif (Get-Command python3.11 -ErrorAction SilentlyContinue) {
    $Python = (Get-Command python3.11).Source
} else {
    $Python = (Get-Command python -ErrorAction Stop).Source
}
Write-Host "Using $Python"

& $Python -c "import PyInstaller, PIL, reportlab, esptool, espefuse, esp_idf_nvs_partition_gen, zeroconf"
if ($LASTEXITCODE -ne 0) {
    throw "$Python is missing build packages. Run: $Python -m pip install -r requirements-build.txt"
}

# The version lives in one place: APP_VERSION in scripts\bench_flasher.py.
$VersionLine = Select-String -Path scripts\bench_flasher.py -Pattern '^APP_VERSION = "([^"]+)"' | Select-Object -First 1
if (-not $VersionLine) { throw "APP_VERSION was not found in scripts\bench_flasher.py" }
$Version = $VersionLine.Matches[0].Groups[1].Value
Write-Host "Building Bench Flasher $Version"

& $Python -c @"
from pathlib import Path
from PIL import Image, ImageDraw
size = 256
image = Image.new('RGBA', (size, size), (0, 0, 0, 0))
draw = ImageDraw.Draw(image)
draw.rounded_rectangle((8, 8, 247, 247), radius=48, fill=(22, 50, 79, 255))
draw.rounded_rectangle((58, 86, 198, 170), radius=14, outline=(214, 222, 232, 255), width=12)
draw.rectangle((88, 112, 112, 144), fill=(214, 222, 232, 255))
draw.rectangle((144, 112, 168, 144), fill=(214, 222, 232, 255))
Path(r'installer/bench_flasher.ico').parent.mkdir(parents=True, exist_ok=True)
image.save('installer/bench_flasher.ico', sizes=[(256, 256), (64, 64), (48, 48), (32, 32), (16, 16)])
"@
if ($LASTEXITCODE -ne 0) { throw "Icon generation failed" }

& $Python -m PyInstaller --noconfirm --clean --onefile --console --name esptool `
    --distpath dist/tools --workpath build/esptool --specpath build `
    --collect-all esptool --collect-all espefuse --collect-all esp_pylib `
    --hidden-import serial --hidden-import serial.tools.list_ports `
    scripts/esptool_entry.py
if ($LASTEXITCODE -ne 0) { throw "esptool package failed" }

$Icon = Join-Path $Root "installer\bench_flasher.ico"
& $Python -m PyInstaller --noconfirm --clean --windowed --name BenchFlasher `
    --icon $Icon `
    --distpath dist --workpath build/bench --specpath build `
    --hidden-import serial --hidden-import serial.tools.list_ports `
    --hidden-import serial.tools.list_ports_windows `
    --paths scripts `
    --collect-all esp_idf_nvs_partition_gen --collect-all esp_pylib --collect-all zeroconf `
    --hidden-import bench_plot --hidden-import bench_tests --hidden-import bench_batch `
    --hidden-import bench_nvs --hidden-import bench_ota --hidden-import bench_library `
    --hidden-import bench_device --hidden-import bench_partitions --hidden-import bench_dnd `
    --hidden-import bench_monitors --hidden-import bench_update `
    scripts/bench_flasher.py
if ($LASTEXITCODE -ne 0) { throw "Bench Flasher package failed" }

Copy-Item -Force dist\tools\esptool.exe dist\BenchFlasher\esptool.exe
& $Python installer\build_tools.py
if ($LASTEXITCODE -ne 0) { throw "Portable programming tools failed" }

& $Python installer\build_pico.py
if ($LASTEXITCODE -ne 0) { throw "Pico SDK staging failed" }

function Find-SignTool {
    $found = Get-Command signtool.exe -ErrorAction SilentlyContinue
    if ($found) { return $found.Source }
    $kits = "${env:ProgramFiles(x86)}\Windows Kits\10\bin"
    if (Test-Path $kits) {
        return Get-ChildItem $kits -Recurse -Filter signtool.exe -ErrorAction SilentlyContinue |
            Where-Object { $_.FullName -match '\\x64\\' } |
            Sort-Object FullName -Descending |
            Select-Object -First 1 -ExpandProperty FullName
    }
    return $null
}

function Invoke-Signing([string]$Path) {
    if (-not $env:SIGN_CERT_FILE) { return }
    $signtool = Find-SignTool
    if (-not $signtool) { throw "SIGN_CERT_FILE is set but signtool.exe was not found. Install the Windows SDK." }
    & $signtool sign /f $env:SIGN_CERT_FILE /p $env:SIGN_CERT_PASSWORD /fd SHA256 `
        /tr http://timestamp.digicert.com /td SHA256 $Path
    if ($LASTEXITCODE -ne 0) { throw "Signing $Path failed" }
}

Invoke-Signing dist\BenchFlasher\BenchFlasher.exe
Invoke-Signing dist\BenchFlasher\esptool.exe

$isccPaths = @(
    "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe",
    "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
    "$env:ProgramFiles\Inno Setup 6\ISCC.exe"
)
$iscc = $isccPaths | Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1

if (-not $iscc) {
    winget install --id JRSoftware.InnoSetup -e --accept-package-agreements --accept-source-agreements
    $iscc = $isccPaths | Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1
}
if (-not $iscc) { throw "Inno Setup compiler ISCC.exe was not found." }

& $iscc "/DAppVersion=$Version" installer\BenchFlasher.iss
if ($LASTEXITCODE -ne 0) { throw "Installer compile failed" }
Invoke-Signing dist\BenchFlasher-Setup.exe
Write-Host "Created dist\BenchFlasher-Setup.exe ($Version)"
