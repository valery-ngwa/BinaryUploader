"""Build a relocatable tool archive without host-specific console launchers."""
import hashlib
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

root = Path("build/portable")
root.mkdir(parents=True, exist_ok=True)
runtime = root / "python.zip"
if not runtime.exists():
    urllib.request.urlretrieve("https://www.python.org/ftp/python/3.11.9/python-3.11.9-embed-amd64.zip", runtime)
if hashlib.sha256(runtime.read_bytes()).hexdigest() != "009d6bf7e3b2ddca3d784fa09f90fe54336d5b60f0e0f305c37f400bf83cfd3b":
    raise ValueError("Unexpected Python runtime checksum")
packages = root / "packages"
if not (packages / "pyocd-0.38.0.dist-info/METADATA").is_file():
    subprocess.run([sys.executable, "-m", "pip", "install", "--no-user", "--only-binary=:all:",
                    "--no-compile", "--target", str(packages), "--python-version", "3.11",
                    "platformio==6.1.19", "imgtool==2.2.0", "pyocd==0.38.0", "pip", "setuptools==80.9.0"], check=True)
out = Path("dist/BenchFlasher/programming-tools.zip")
out.parent.mkdir(parents=True, exist_ok=True)
with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=3) as dest:
    with zipfile.ZipFile(runtime) as source:
        for name in source.namelist():
            if name != "python311._pth":
                dest.writestr(name, source.read(name))
    dest.writestr("python311._pth", "python311.zip\n.\nLib\\site-packages\nimport site\n")
    dest.writestr(".bench-tool-pack", "1")
    dest.writestr("bench_imgtool.py", "from imgtool.main import imgtool\nimgtool()\n")
    for file in packages.rglob("*"):
        rel = file.relative_to(packages)
        if file.is_file() and rel.parts[0] not in ("bin", "Scripts") and "__pycache__" not in rel.parts:
            dest.write(file, "Lib/site-packages/" + rel.as_posix())
print(out, out.stat().st_size)
