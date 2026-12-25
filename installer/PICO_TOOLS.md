# Pico offline build kit

This kit targets Bench Flasher's Arm projects for the non-wireless Pico and Pico 2.
The SDK subset includes the SDK build system, sources and TinyUSB support for RP boards.
It excludes wireless stacks, examples and unrelated toolchain architectures.

## Components and upstream sources

* Raspberry Pi Pico SDK 2.2.0, Raspberry Pi (Trading) Ltd. See sdk/LICENSE.TXT and https://github.com/raspberrypi/pico-sdk/tree/2.2.0
* TinyUSB 86ad6e56, MIT. See sdk/lib/tinyusb/LICENSE.
* Raspberry Pi picotool 2.3.1, Raspberry Pi (Trading) Ltd. See https://github.com/raspberrypi/picotool/tree/2.3.1 and https://github.com/raspberrypi/pico-sdk-tools/releases/tag/v2.3.1-0
* Arm GNU Toolchain 13.3.Rel1, Windows mingw-w64-i686 Arm bare-metal C/C++ subset. See arm/share/doc, the included build manifest and matching source distribution at https://developer.arm.com/downloads/-/arm-gnu-toolchain-downloads
* CMake 4.4, Kitware. See cmake/doc/cmake and cmake/share/cmake-4.4/Licenses.
* Ninja 1.12, Apache License 2.0. See ninja/Apache-2.0.txt and https://github.com/ninja-build/ninja
* Python 3.11.9 embeddable Windows runtime. See python/LICENSE.txt and https://www.python.org/downloads/release/python-3119/

## Preparing a packaging machine

Use the Arm 13.3.Rel1 compiler, CMake 4.4 and Ninja on PATH. Check out the SDK tag 2.2.0
under build/pico-sdk with its lib/tinyusb submodule initialized. Place the official
picotool-2.3.1-x64-win.zip archive from the release above at build/picotool.zip.
The installer script stages these inputs after preparing the portable Python runtime.
