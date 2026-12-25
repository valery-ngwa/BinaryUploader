# Bench Flasher

The header shows the current workspace. Use **Copy**, **Save** or **Clear** beside **Tool output** for the displayed log. Save writes a UTF-8 text file. Check logs for sensitive information before sharing. The moving bar beside Cancel indicates an active operation. The serial monitor maintains its own log and can also be opened inside MCU Configurator with F7.


Windows desktop tool for PlatformIO builds and uploads, ArduinoOTA updates, serial monitoring and ESP flash operations.

## Install

Run `dist\BenchFlasher-Setup.exe`. Setup installs the app and esptool for the current Windows user. Leave **Install offline programming tools** selected to install PlatformIO Core, MCUboot imgtool and pyOCD with a private Python runtime. No system Python is required. PlatformIO may need internet access on the first build to fetch a project's compiler, framework and libraries.

### MCU Configurator

Open **Tools > MCU Configurator** to select hardware, map pins, check conflicts and generate PlatformIO or native Pico SDK firmware. The default Windows installation includes a separate offline Pico SDK kit for the standard Pico and Pico 2. The System panel includes opt-in ESP32 dual OTA slots, ESP-IDF timed sleep and Pico ADC DMA. Pico Live test uses USB serial. The [configurator guide](MCU_CONFIGURATOR.md) lists supported boards, framework limits, live testing and instructions for adding profiles.

### Programming tools

The **Programming tools** window shows the installed pack versions, detected vendor utilities and optional downloads. The pack is also stored as an archive beside the app. Install or remove the extracted copy at any time. Removal leaves the archive and external tools intact. Build & Upload prefers a manually selected or existing PlatformIO installation, then uses the pack. The controller window uses **Bundled** for imgtool and pyOCD when available.

Opening **Programming tools** automatically checks the installed offline pack, managed dfu-util and the detected nrf5sdk-tools extension in the background. It also checks Bench Flasher when **Help > Check for updates automatically** is enabled. Click **Refresh** to detect tools and run the checks again.

**Update All** becomes available after checks finish and at least one managed update is available. The count treats the offline pack as one update. Review the list and confirm once. Updates run in sequence. A failed tool is logged in **Tool output** and the remaining updates continue. Cancel stops the batch. The manager checks versions again afterward.

Choose **Install** beside a missing vendor tool to download it from within Bench Flasher. Confirm the selection, follow the setup prompts and allow the manager to check the installation. The **Vendor link** remains available as a fallback. Update All skips vendor installations and failed checks. Use **Review release** separately for Bench Flasher because its installer restarts the app.

| Tool | Installation method |
| --- | --- |
| STM32CubeProgrammer | Downloads ST's Windows x64 CLI 2.24.0 bundle, verifies the file and shows the licence. The CLI is private to Bench Flasher. **Remove** deletes that copy. The desktop GUI and ST-LINK USB driver are separate. |
| Nordic command line tools | Runs Nordic's legacy 10.24.2 x64 setup for nrfjprog after verifying the download. Keep an existing newer J-Link version if prompted. |
| SEGGER J-Link | Uses Windows Package Manager to launch Nordic's J-Link installer. Follow any driver and administrator prompts. |
| nRF Util | Uses Windows Package Manager to install Nordic's portable command and its dependencies. Select **Download** for nrf5sdk-tools afterward if needed. |

The STM32 and Nordic legacy downloads use fixed SHA-256 checksums. A changed file is rejected. J-Link and nRF Util require WinGet and use exact package IDs from its community catalog. If the tool is installed in a custom folder and detection fails, restart the app or select its executable under Controllers and OTA packages.

Checks make no installation changes. **Update** appears when a newer release is available. **Up to date** means the check found no newer version. **Retry check** repeats only the failed check. Wait for the checks to finish before installing or removing tools.

**Update** beside the pack downloads compatible releases from PyPI into a staging folder. The manager starts each tool before switching versions. Remove and reinstall the pack to restore the installer versions. **Check updates** checks the app release separately. Use Help to toggle automatic application checks.

Use **Download** for the private dfu-util add-on or the nrf5sdk-tools extension of an existing nRF Util installation. Both support Update and Remove. The Nordic extension is shared with other nRF Util users on the same account. Keep the pack installed to manage dfu-util. **Windows apps** opens Windows uninstall settings. Drivers and vendor utilities may need separate installation. Refresh after changes.

### PowerShell

Open **Tools > PowerShell** from the left sidebar. The session starts in the selected project or your home folder. Type a command and press Enter. Try `Get-Location`, `pio --version`, `pyocd list --targets` or `imgtool version`. With the pack installed, the shell uses its own tool aliases. Reset the session after changing installed tools.

Use **Folder** or `Set-Location` to change directory. Up and Down recall commands. Clear removes visible output. Stop / reset ends the session and its child processes. Closing the shell clears in-memory history. The shell runs with your Windows permissions, without profiles or interactive prompts. Commands execute independently of other app jobs. Avoid running two operations against the same board or interrupting a write.

### Building setup

To build that setup from this repository:

```powershell
python3.11 -m pip install -r requirements-build.txt
powershell -ExecutionPolicy Bypass -File installer\build_installer.ps1
```

The script uses `BENCH_PYTHON` if it is set, otherwise `python3.11`, otherwise `python`, and runs every step with that one interpreter. The installer version comes from `APP_VERSION` in `scripts/bench_flasher.py`; change it there and nowhere else.

To sign the executables and the setup, set `SIGN_CERT_FILE` to a `.pfx` code-signing certificate and `SIGN_CERT_PASSWORD` to its password before running the script. It needs `signtool.exe` from the Windows SDK. Unsigned builds work, but Windows SmartScreen warns about an unknown publisher.

## Controllers and OTA packages

Open **Tools > Controllers and OTA packages** from the left sidebar. Choose the operation and use **Detect devices**. Serial USB vendor names are hints. A probe can be connected without a target. Scan results appear in Tool output and a single recognized target fills the relevant fields. Check the serial number before continuing.

The standalone programmers work independently of PlatformIO. For vendor-specific operations, select the corresponding executable with **Browse** if detection misses it.

| Operation | Required tool | Inputs and checks |
| --- | --- | --- |
| ARM SWD | Bundled pyOCD | Use Detect devices for probe UIDs and Programming tools > List targets for target IDs. Select BIN with explicit address, HEX or ARM ELF. Some devices require additional CMSIS packs. |
| STM32 SWD | STM32CubeProgrammer CLI | ST-LINK serial and ARM ELF, Intel HEX or raw BIN with explicit hex address. Review memory layout. The tool writes, verifies and resets. |
| Nordic SWD | nrfjprog and J-Link | Intel HEX and probe number. Device family must match NRF51, NRF52, NRF53 or NRF91. Programs the default core with sector erase and verification. |
| RP2040 BOOTSEL | Windows removable drive | Ordered RP2040 flash UF2 with 256-byte payloads. Hold BOOTSEL while connecting USB. Check the drive letter, then verify the application starts after reboot. |
| USB DFU | dfu-util | A .dfu file with valid suffix and CRC, bootloader VID:PID, alternate setting and optional serial. Wildcard suffix IDs do not establish compatibility. |
| MCUboot | imgtool.exe or imgtool.py and its Python interpreter | Unpadded application BIN, version, header size, slot size, alignment and signing key. Signs with header padding and verifies the output. |
| Nordic Secure DFU | nrfutil with nrf5sdk-tools | Application HEX or BIN, integer application and hardware versions, one SoftDevice ID and signing key. Generates an nRF5 SDK ZIP and checks archive integrity. |

Use a trusted tool installation and a key accepted by the target bootloader. Choose a new output filename. Package creation is separate from transferring the update with the board's MCUboot or Nordic DFU client. Keep private keys outside project and distribution folders.

File checks catch structural errors and some target mismatches. Confirm board revision, flash capacity, linker addresses, bootloader and partition layout against the project before programming. A vendor ID or processor family alone cannot confirm all of these.

### Releases

GitHub Actions (`.github/workflows/ci.yml`) runs the tests on every push and pull request, and builds the installer on `main`. To publish a release, set `APP_VERSION`, commit, then push a matching tag:

```powershell
git tag v1.3.0
git push origin v1.3.0
```

The workflow refuses a tag that does not match `APP_VERSION`, and attaches `BenchFlasher-Setup.exe` to the GitHub Release. Write what changed in the release description: the update window shows it to users.

### Updates

Installed copies update themselves from those GitHub Releases. A few seconds after the app starts, at most once a day, it asks GitHub for the latest release in the background. When the release is newer than the running version and has `BenchFlasher-Setup.exe` attached, a window shows the new version and its release notes:

- **Install now** downloads the installer, checks its size, that it is a Windows program, and the SHA-256 checksum GitHub publishes for it, then closes Bench Flasher, installs the update silently, and starts the new version. Settings, profiles, the library, and the flash history are kept.
- **Later** asks again next time.
- **Skip this version** stops asking about that version; a newer one is offered again.

**Help > Check for updates** checks at once, and also offers a version you skipped. Untick **Help > Check for updates automatically** to stop the daily check. Drafts and pre-releases are never offered. The check sends only a generic request to GitHub; it does not send anything about the PC or the user. Running from source, the window offers the release page instead, because the source is updated with `git pull`.

The update cannot start while an upload, flash, or other operation is running. If the PC is offline, the daily check fails quietly and the reason is written to the log.

## Setup

1. Install Python 3.11 or newer, including Tkinter. The python.org installer includes Tkinter.
2. Install esptool for that same Python:

   ```powershell
   python -m pip install -r requirements.txt
   ```

3. Install [PlatformIO](https://platformio.org/) for the Build & Upload tab. The tool looks for `platformio` or `pio` on `PATH`, then for:

   ```text
   %USERPROFILE%\.platformio\penv\Scripts\platformio.exe
   ```

   If none of those exist, paste or browse to `platformio.exe` in the PlatformIO field.
4. Close any other serial monitor before uploading or flashing. This app releases its own monitor automatically.

## Start

From the repository root:

```powershell
python scripts/bench_flasher.py
```

`python flasher.py` starts the same tool.

The version is shown in the title bar and under **Help > About**.

The serial port and chip at the top are shared. **Refresh** reloads the ports Windows currently exposes. **Chip** can be a specific ESP chip or **auto**, which lets esptool detect it. **Flash baud** is the transfer speed for Flash, Backup, Restore, and Build & Upload. It defaults to 921600. If a write fails to stay connected, choose 460800. The serial monitor baud is separate and stays at 115200 unless you change it.

## Sidebar and saved projects

The left sidebar keeps related views together. The highlighted item is the current view.

Click **Collapse sidebar** or press **Ctrl+B** to leave just the icons visible. Hover over an icon or focus it with the keyboard to see its name. Use the top icon or **Ctrl+B** again to expand. Bench Flasher remembers your choice when you close the app.

| Group | Views |
| --- | --- |
| Projects | Saved projects, Build & Upload, Firmware library |
| Programming | Flash from Files, Wi-Fi OTA, Batch Flash |
| Monitoring | Serial Monitor, Live Graph, Bench Tests |
| Device | Board Config, Device details |
| Tools | MCU Configurator, PowerShell, Programming tools, Controllers and OTA packages |

Each item under **Tools** opens its own window while your current view stays selected. Click the same item again to bring that window forward.

Open **Projects > Saved projects** and choose **Add folder** for a folder containing `platformio.ini`. **Save current** bookmarks the current Build & Upload folder and environment. Double-click a saved project or select it and press Enter to reopen it. If its saved environment was removed, the first available environment is selected. **Remove** only removes a bookmark. The project folder stays on disk.

## Build & Upload

1. Click **Browse** and choose a PlatformIO project folder (`platformio.ini` must be in that folder).
2. Select the environment loaded from that file.
3. **Build** compiles it and does not open the serial port.
4. **Upload** reuses the last build (PlatformIO `nobuild`). PlatformIO checks the required files for your board.
5. **Build & Upload** asks for confirmation, then builds and uploads. By default the app uses the selected COM port.

For USB, debug probes or project-configured OTA, tick **Use project uploader**. PlatformIO uses the selected environment's protocol, speed and destination. Check the target in `platformio.ini` before uploading, especially if several devices are connected. **Open monitor after COM upload** applies only to the app's COM mode.

**Browse BINs** searches the selected folder and subfolders. Check the relative path to distinguish environments. Choose **ESP address...** to add a file with its explicit offset, or **Wi-Fi OTA** to load the file for review.

**Build & pick OTA BIN** builds the selected environment and lists BINs under `.pio/build/<environment>`. Use **Browse BINs** for custom output folders. Choose the application image intended for that board's OTA layout. Bootloaders, partition tables, OTA metadata and merged serial images are unsuitable for application updates. For filesystem images select **Filesystem image** before sending. The firmware already on the device must support ArduinoOTA for the Wi-Fi OTA tab to work.

### Profiles

A profile stores the project folder, environment, chip, flash baud, monitor baud, and line ending. Set them up, click **Save profile**, and give it a name such as *Cold room* or *Drying room*. Choosing a profile from the list restores all of them at once. **Delete** removes the selected profile. Profiles are saved with the other settings.

Uploads use the **Flash baud** chosen at the top. PlatformIO has no command-line switch for the upload speed, so the tool adds a small extra script (through `PLATFORMIO_EXTRA_SCRIPTS`, next to the project's own `extra_scripts`) that sets it for that run only. `platformio.ini` is not changed.

To test the other room on the same controller, pick its profile (or browse to that project and select its environment) and upload again. Upload always uses the port selected at the top, through PlatformIO `--upload-port`, and the flash baud selected at the top.

Success and failure are reported in the status line. The PlatformIO transcript is in **Tool output**. **Clear output** empties it, even while a build is running. A failed build says to read that log. A failed upload says to check the COM port, the environment, and the USB connection. If the port is busy, close the other program that has it open.

## Flash from Files

The chip and port at the top are passed to esptool.

**Merged image at 0x0.** Use **Load file** or **Open folder** for a merged serial image such as `*-serial.bin`. The file must contain an ESP bootloader at the start, a partition table at `0x8000`, and an application at `0x10000`. Flash writes that file at `0x0`. A normal application `.bin` is rejected here.

**Separate files.** **Add file** asks for a flash address such as `0x0`, `0x8000`, or `0x10000`. Nothing is written without an address, and a standalone `.bin` is not assumed to belong at `0x0`. **Import manifest** reads the build's `flasher_args.json` from `.pio/build/<environment>/` when that file exists, otherwise it asks you to choose the manifest. The address and path are shown in the list before **Flash**.

**Flash** asks for confirmation and shows every address that will be written. It does not erase the whole chip unless **Erase all flash before writing** is ticked (esptool `--erase-all`), which also wipes saved settings.

**Verify by reading back after writing** is on by default. After the write, esptool reconnects and checks each region against its file (`verify-flash`). esptool already checks a hash while writing; this is a second, separate check. A mismatch is reported as a failed flash.

**Erase** is separate. It asks for confirmation, then erases all internal flash, including firmware and saved settings.

**Backup** is optional. Choose a folder, then **Backup**. The tool reads the connected device's flash size with esptool and writes `controller-backup.bin` of that exact size. It does not assume 16 MiB.

**Restore** asks for confirmation, reads the device flash size again, and writes the backup only when the file length matches that size. A backup from a different flash size is refused before anything is written.

**Detect** reads the chip type, MAC address, crystal frequency, and flash size, and shows them next to **Device**. It does not erase or program the chip. Every other esptool operation and every upload also refreshes this line, so you can see which board you just programmed.

## Serial Monitor

Choose the baud rate (default 115200) and a line ending: **None**, **LF**, **CR**, or **CRLF**. **Connect** opens the selected port. Type a command and press **Send** or Enter. **Clear** empties the monitor view. **Save log** writes it to a text file. **Disconnect** closes the port. Serial output stays in this tab. Tool output is hidden here and stays available on Build & Upload and Flash from Files.

**Timestamps** prefixes each received line with the time it arrived. **Auto-scroll** keeps the newest line in view; untick it to read older output while data keeps coming. Lines with errors (`E (...)`, `error`, `panic`, `Guru Meditation`, `Backtrace`, `brownout`, `failed`) are red, warnings (`W (...)`, `warning`) are yellow, and commands you sent are blue.

**Find** (Ctrl+F) searches the monitor without matching case. Enter or **Next** goes to the next match, Shift+Enter or **Previous** to the one before. Finding a match turns auto-scroll off so the match stays in view.

In the command box, the Up and Down arrows recall commands you sent before. The last 50 are kept between sessions.

**Decode crash** turns a crash dump into function names and source lines. It uses the selected text, or the last crash in the monitor when nothing is selected. Xtensa chips (ESP32, S2, S3) print a `Backtrace:` line; RISC-V chips (C3, C6, H2, P4) print `MEPC` and `RA` registers. The tool uses `.pio/build/<environment>/firmware.elf` from the Build & Upload tab, or asks for an `.elf`. It runs `addr2line` from the PlatformIO toolchain that matches the ELF. The ELF must be the exact build running on the board.

**Reset board** restarts the board through the USB adapter (it pulses EN with RTS, like esptool does). **Reconnect** is on by default: if the board is unplugged or its USB resets, the monitor waits and reconnects to the same port on its own. **Pause** freezes the view; data that arrives meanwhile is kept and shown when you untick it, and the graph and tests keep receiving it. **Send file** sends a text file line by line, with a pause between lines that you choose.

**View > New serial monitor window** opens another monitor in its own window, so you can watch several boards side by side. Each window has its own port and baud. A port that the main window is using cannot be opened there. If an operation in the main window needs a port that an extra window holds, the window lets go of it and reconnects afterwards.

Upload, flash, erase, backup, restore, and flash-size detection need the port. If the monitor is connected, the tool disconnects it first and reconnects with the same port, baud, and line ending after the operation finishes. Only one operation holds the port at a time.

When a USB serial port appears or disappears, the status line says so. A new board is selected automatically when no port was selected.

## Live Graph

The Live Graph tab plots numbers the board prints on the serial monitor. It understands `temp=4.2 hum=81`, `temp: 4.2, hum: 81` (ESP-IDF log prefixes such as `I (1234) main:` are ignored), and lines of plain numbers like `4.2,81`, which become `field1`, `field2`. Each name becomes a series with its own colour; untick it to hide it. Next to each series is its latest value and the minimum and maximum in the window.

**Window** chooses how much time is shown (30 s to 1 h, or All). **Pause** freezes the picture while data keeps being recorded. **Clear** starts again. **Export CSV** saves every sample with its time, one column per series, for Excel.

## Bench Tests

A bench test is a JSON file of steps that runs over the serial monitor. **New** writes an example and opens it for editing; **Browse** loads an existing plan.

```json
{
  "name": "Cold room smoke test",
  "fail_on": ["Guru Meditation", "Brownout"],
  "continue_on_failure": false,
  "steps": [
    {"name": "Boot", "reset": true, "expect": "READY", "timeout": 10},
    {"send": "status", "expect": "OK", "timeout": 2},
    {"send": "relay 1 on", "expect": "re:RELAY1\\s*=\\s*ON"},
    {"expect_value": "temp", "min": -30, "max": 10, "timeout": 10},
    {"wait": 1}
  ]
}
```

A step can `reset` the board, `send` a command, and then check one thing: `expect` a line containing a text (not case sensitive; start it with `re:` for a regular expression), `expect_value` a named number (the same `name=value` format as the graph) within `min` and `max`, or `wait` some seconds. `timeout` is in seconds (default 5). A line that matches `fail_on` at any time fails the running step. After a failure the remaining steps are skipped unless `continue_on_failure` is true.

**Run tests** connects the monitor if needed and shows each step as it passes or fails, with a large PASS or FAIL. **Stop** ends the run. **Save report** writes a text report with the board's chip and MAC. Each run is added to the flash history. Tick **Run after every successful upload** to test each board straight after Upload or Build & Upload.

## Batch Flash

Batch Flash puts the same firmware on many boards. Choose the firmware with **Use Flash tab files** (the merged image or separate files on Flash from Files), **Use project build** (the current PlatformIO build), or **Use for Batch** on the Library tab. Click the first column to tick ports.

**Flash ticked ports at once** flashes every ticked port in parallel; each row shows PASS or FAIL with the chip and MAC.

**Production line (one port)** flashes boards one after another on a single port. With **it is plugged in**, flashing starts when the board's USB port appears; the result is shown in large letters until the board is removed, then it waits for the next one. With **Next board is pressed**, press **Next board** for each board; use this with a jig whose USB adapter stays connected. **Stop production** ends it. The passed and failed counts are shown, and every board is written to the flash history with its MAC.

**Erase all first** and **Verify** work as on Flash from Files.

## Board Config

Board Config writes per-board settings into the NVS partition, where the Arduino Preferences library and ESP-IDF `nvs_get_*` read them. Each row is a namespace, key (up to 15 characters), type (`string`, `u8` to `i64`, `hex2bin`, `base64`), and value. **Load CSV** and **Save CSV** use the ESP-IDF NVS partition generator CSV format, so existing CSV files work.

Values can contain placeholders that are filled in for each board:

| Placeholder | Becomes |
| --- | --- |
| `{n}`, `{n:04d}` | the counter in **Next {n}** (`{n:04d}` pads it to four digits) |
| `{mac}` | the board MAC, `aa:bb:cc:dd:ee:ff` |
| `{mac_hex}`, `{mac_short}` | the MAC without colons, or its last 6 digits |
| `{date}`, `{time}` | when the board was written |

**Write to board** reads the board's partition table to find the NVS partition (or uses the **Offset** and **Size** you enter), builds the image, and writes it. With **Increase {n} after each board** ticked, the counter goes up after each successful write. **Preview** shows the values that will be written. **Save .bin** saves the image without writing it.

Writing replaces everything in that NVS partition, including saved Wi-Fi settings. Encrypted NVS is not supported.

## Wi-Fi OTA

Wi-Fi OTA uploads firmware over the network to boards that run ArduinoOTA (`ArduinoOTA.begin()` and `ArduinoOTA.handle()` in the firmware). Enter the board's IP address or hostname, or click **Find boards** to list boards that announce themselves on the network and double-click one. Enter the OTA password if the firmware sets one; it is not saved.

**Project build** sends `firmware.bin` from the project on the Build & Upload tab; tick **Build the project first** to compile before sending. **File** sends any image. **Filesystem image** sends `littlefs.bin` or `spiffs.bin` instead of the firmware. The progress bar shows how much has been sent.

The first time, Windows asks whether Bench Flasher may use the network; allow private networks, because the board connects back to the PC to receive the image. If an OTA upload fails or is cancelled, the board keeps its current firmware.

## Library

The Library keeps each released firmware with a name, version, and notes, in `%LOCALAPPDATA%\BenchFlasher\library`. **Add current build** copies the current PlatformIO build (all its flash files); **Add files** copies the files on Flash from Files. Each file's SHA-256 is recorded, and a changed file is refused when it is flashed.

**Read board** reads which firmware the board is running (from its partition table, OTA data, and the application header) and highlights the matching library entry in green. **Flash selected** reads the board first and asks before flashing a version older than the one it runs. **Load into Flash tab**, **Use for Batch**, **Export zip**, **Version / notes**, and **Delete** do what they say.

Arduino builds do not record the project's own version; the version field in an Arduino image belongs to the Arduino core. The library recognises Arduino builds by their unique build fingerprint instead, so the version you type when adding a build is the version used for the downgrade check. ESP-IDF builds use their own `PROJECT_VER`.

**Warn before flashing an older version** on Flash from Files applies the same check to ordinary flashing. It is off by default because reading the board adds a few seconds.

## Device

**Partitions.** **Read from board** reads the partition table and shows it as a table and a map of the flash; the partition the board boots from is green. **Load partitions.bin** and **From project build** show a table from a file. Select a partition to **Back up partition** (save it to a file), **Write file to partition** (refused when the file is larger than the partition), or **Erase partition**. Erasing NVS clears saved settings; erasing an app partition stops that firmware from starting.

**Security.** **Read security info** reads the eFuse summary with espefuse and shows whether flash encryption, secure boot, JTAG disable, and download-mode protection are on. **Show full eFuse summary** shows everything espefuse printed. This is read only; Bench Flasher never burns eFuses.

## Drag and drop, shortcuts, and theme

Drop files on the window and each goes where it belongs: a merged `.bin` to Flash from Files; another `.bin` asks for its flash address; `flasher_args.json` imports the build manifest; a test plan `.json` opens on Bench Tests; an NVS `.csv` loads on Board Config; `partitions.bin` opens on Device; a `.elf` is used by Decode crash; a folder with `platformio.ini` becomes the project.

| Key | Action |
| --- | --- |
| F5 | Build |
| F6 | Upload (no build) |
| F7 | Build & Upload |
| F8 | Flash |
| Ctrl+F | Find in the serial monitor |
| Ctrl+L | Clear the serial monitor or Tool output |

**View > Dark theme** switches the whole window to dark colours; the choice is saved.

## Cancel

While an operation runs, **Cancel** in the status bar stops it and asks for confirmation first. It stops PlatformIO and the esptool process it started, then releases the port. A cancelled flash, upload, erase, or restore can leave the board without working firmware; flash it again. A cancelled backup deletes its partial file. Closing the window during an operation offers to cancel it and exit.

## Flash history and logs

Every upload, flash, erase, backup, restore, batch board, board config write, OTA upload, and bench test adds a row to `%LOCALAPPDATA%\BenchFlasher\flash-history.csv`, recording the time, action, result (ok, failed, or cancelled), port, chip, MAC address, firmware, and message. Open it with **File > Open flash history**. It opens in Excel or any spreadsheet.

The application log is in `%LOCALAPPDATA%\BenchFlasher\logs\bench-flasher.log`, rotated at 1 MB with three old copies kept. It records each operation and its result, and the full details of any unexpected error. Open the folder with **File > Open log folder**. Settings stay in `%APPDATA%\BenchFlasher\settings.json`.

## When something fails

| What you see | What to do |
| --- | --- |
| esptool is not installed for this Python | Run `python -m pip install esptool` with the same Python that launches the app. |
| PlatformIO was not found | Set the PlatformIO field to `platformio.exe`, then try the build again. |
| The serial port is in use | Disconnect this monitor and close any other serial program, then retry. |
| Build failed | Read Tool output. The project or the selected environment did not compile. |
| Upload failed, or the board did not connect | Check the COM port, the chip, and the USB cable. Hold the boot button if the chip does not enter download mode. |
| Restore refused the backup | The file length does not match the flash size of the board that is connected. Take a new backup from this device. |
| Upload says there is no build to upload | Use **Build** or **Build & Upload** for that environment first. |
| Flash was written, but verification failed | The flash does not match the file. Check the USB cable, lower **Flash baud** to 460800, and flash again. |
| Decode crash cannot find addr2line | Build the project once with PlatformIO so its toolchain is installed. |
| Check for updates says it could not reach GitHub | Check the internet connection or proxy, then try **Help > Check for updates** again. |
| The update was not offered | The release must be newer than the running version, published (not a draft or pre-release), and have `BenchFlasher-Setup.exe` attached. |
| Something went wrong (unexpected error) | Send the file from **File > Open log folder** with your report. |
| Wi-Fi OTA: the board did not answer the invitation | Check the address, that the firmware runs ArduinoOTA, and that the PC and board are on the same network. |
| Wi-Fi OTA: the board did not connect back | Windows Firewall blocked it. Allow Bench Flasher on private networks. |
| Board Config: a value does not fit | The number is outside its type, such as 300 in a u8. Choose a larger type. |
| Bench test step failed | The Detail column says what was expected and what arrived. Compare it with the Serial Monitor. |
| A standalone `.bin` was rejected | Add it under Separate files and enter its real flash address, or import `flasher_args.json`. |

## Tests

From the repository root:

```powershell
python -m unittest discover -s scripts -p "test_*.py"
```

The tests build esptool and PlatformIO commands, check image and backup rules, parse device information, crash dumps, partition tables and eFuse summaries, run bench test plans against a simulated board, upload over OTA to a simulated ArduinoOTA device on this PC, build NVS images, and exercise the serial handoff with a fake port. They do not erase or flash a connected board.
