"""Stage a self-contained Arm build kit for the non-wireless Pico boards."""

import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import zipfile


def executable(name):
    path = shutil.which(name)
    if not path:
        raise SystemExit(f"Install {name} on the packaging machine.")
    return Path(path).resolve()


def stage():
    sdk = Path(os.getenv("BENCH_PICO_SDK", "build/pico-sdk")).resolve()
    for directory, commit in (
        (sdk, "a1438dff1d38bd9c65dbd693f0e5db4b9ae91779"),
        (sdk / "lib/tinyusb", "86ad6e56c1700e85f1c5678607a762cfe3aa2f47"),
    ):
        rev = subprocess.check_output(["git", "-C", str(directory), "rev-parse", "HEAD"], text=True)
        if rev.strip() != commit:
            raise SystemExit("Use pico-sdk 2.2.0 with its pinned TinyUSB submodule.")

    dest = Path("build/pico-kit")
    if dest.exists():
        if dest.is_symlink() or dest.resolve() != Path.cwd() / "build" / "pico-kit":
            raise SystemExit("Unexpected staging path.")
        if not (dest / ".bench-pico").is_file():
            raise SystemExit("Unrecognized Pico staging directory.")
        shutil.rmtree(dest)
    dest.mkdir()
    (dest / ".bench-pico").write_text("2.2.0")

    def copy(src, name):
        target = dest / name
        target.parent.mkdir(parents=True, exist_ok=True)
        if src.is_dir():
            shutil.copytree(src, target, ignore=shutil.ignore_patterns(".git*", "__pycache__", "*.pyc"))
        else:
            shutil.copy2(src, target)

    for name in (
        "docs",
        "cmake",
        "external",
        "src",
        "tools",
        "LICENSE.TXT",
        "README.md",
        "CMakeLists.txt",
        "pico_sdk_init.cmake",
        "pico_sdk_version.cmake",
        "lib/tinyusb/src",
        "lib/tinyusb/LICENSE",
        "lib/tinyusb/hw/bsp/rp2040",
        "lib/tinyusb/hw/bsp/family_support.cmake",
        "lib/tinyusb/hw/bsp/board_api.h",
    ):
        copy(sdk / name, "sdk/" + name)
    for name, sha, target in (
        (
            "build/picotool.zip",
            "68730be0813f8f35be2cca147cf7f1572662d5dcf0f5ba468e02a6dd9e85db2b",
            dest,
        ),
        (
            "build/portable/python.zip",
            "009d6bf7e3b2ddca3d784fa09f90fe54336d5b60f0e0f305c37f400bf83cfd3b",
            dest / "python",
        ),
    ):
        if hashlib.sha256(Path(name).read_bytes()).hexdigest() != sha:
            raise SystemExit("Unexpected build input: " + name)
        with zipfile.ZipFile(name) as archive:
            archive.extractall(target)

    copy(Path("installer/picotool-LICENSE.txt"), "picotool/LICENSE.TXT")
    cmake = executable("cmake").parent.parent
    copy(cmake / "bin/cmake.exe", "cmake/bin/cmake.exe")
    for name in ("Modules", "Templates", "Licenses"):
        copy(cmake / "share/cmake-4.4" / name, "cmake/share/cmake-4.4/" + name)
    for item in (cmake / "doc/cmake").iterdir():
        if item.name not in ("html", "CMake.qch"):
            copy(item, "cmake/doc/cmake/" + item.name)
    ninja = executable("ninja")
    copy(ninja, "ninja/ninja.exe")
    for name in ("libgcc_s_seh-1.dll", "libstdc++-6.dll", "libwinpthread-1.dll"):
        if (ninja.parent / name).is_file():
            copy(ninja.parent / name, "ninja/" + name)
    copy(Path("build/portable/packages/pip/_vendor/distro/LICENSE"), "ninja/Apache-2.0.txt")

    arm = executable("arm-none-eabi-gcc").parent.parent
    for name in (
        "arm-none-eabi/include",
        "arm-none-eabi/bin",
        "share/doc/arm-none-eabi",
        "share/doc/gcc/Copying.html",
        "13.3.rel1-mingw-w64-i686-arm-none-eabi-manifest.txt",
    ):
        copy(arm / name, "arm/" + name)
    for name in (
        "gcc",
        "g++",
        "as",
        "ld",
        "ar",
        "gcc-ar",
        "gcc-ranlib",
        "gcc-nm",
        "nm",
        "objcopy",
        "objdump",
        "ranlib",
        "readelf",
        "size",
        "strip",
        "cpp",
    ):
        tool = "bin/arm-none-eabi-" + name + ".exe"
        copy(arm / tool, "arm/" + tool)
    for prefix in ("lib/gcc/arm-none-eabi/13.3.1", "arm-none-eabi/lib"):
        for item in (arm / prefix).iterdir():
            if item.name in ("thumb", "plugin", "arm"):
                continue
            if item.is_file() and item.suffix in (".o", ".a"):
                continue
            copy(item, "arm/" + prefix + "/" + item.name)
        for suffix in ("thumb/v6-m/nofp", "thumb/v8-m.main+fp/softfp"):
            copy(arm / prefix / suffix, "arm/" + prefix + "/" + suffix)
    for name in (
        "cc1.exe",
        "cc1plus.exe",
        "collect2.exe",
        "liblto_plugin.dll",
        "lto-wrapper.exe",
        "lto1.exe",
    ):
        path = "libexec/gcc/arm-none-eabi/13.3.1/" + name
        copy(arm / path, "arm/" + path)
    copy(Path("installer/PICO_TOOLS.md"), "PICO_TOOLS.md")
    for name in (
        "picotool/picotoolConfig.cmake",
        "python/python.exe",
        "sdk/external/pico_sdk_import.cmake",
    ):
        if not (dest / name).is_file():
            raise SystemExit("Missing Pico tool: " + name)
    print("Staged", dest)


if __name__ == "__main__":
    stage()
