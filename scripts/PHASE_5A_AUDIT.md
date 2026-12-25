# Phase 5A audit

Audit of Phases 1 to 5 of `new plan.md` against the code of Bench Flasher 1.21.0, plus what version 1.22.0 adds for Phase 5A. Dated 2026-12-25.

- **Verified** means that code and an automated test or a recorded build exist.
- **Partial** means that part of the requirement is missing. The last column says which part.
- **Awaiting evidence** means that the code exists and only hardware can confirm it.

No result here comes from a physical board. The searchable matrix is in the app under **Device > Compatibility matrix**, and as [compatibility.csv](compatibility.csv).

## Baseline

Recorded with version 1.21.0 before any behaviour changed:

- All 190 automated tests passed. Version 1.22.0 adds 36, and all 226 pass.
- 176 configurations (30 boards, every framework, four configurations each) were generated and stored with their diagnostic IDs. Six were rejected by validation, as intended.
- One sample project per board and framework was compiled. The build dates and tool versions are in the matrix.

Version 1.22.0 generates the same source files and the same diagnostic IDs for all 176, both from the old project format and after upgrading it. The recorded builds therefore also describe the firmware that version 1.22.0 generates.

## Phases 1 to 5

| Requirement | Module | Tests | Status | Limitation |
| --- | --- | --- | --- | --- |
| Navigation entry | `bench_projects.Navigation` | `test_bench_projects` | Verified | |
| Device profiles | `mcu_devices`, `mcu_extra` | `Profiles.test_packages_and_routes` | Verified | 30 profiles. Header maps of the Blue Pill and Black Pill come from third-party references. |
| Device selection | `bench_mcu.filter`, `choose` | `Editor.test_target_selector_and_serial_page` | Partial | One text search over the profile. No separate filters for memory, package or pin count. |
| Interactive pinout | `mcu_view` | `Editor.test_no_pin_overlap_with_caption` | Verified | Schematic, not to scale. |
| GPIO configuration | `bench_mcu.edit`, `mcu_model` | `Profiles.test_pin_restrictions` | Verified | |
| Project saving and loading | `mcu_model.decode`, `save` | `Profiles.test_export_and_persistence` | Verified | See the findings below for what 1.21.0 lacked. |
| UART, I2C, SPI | `mcu_codegen`, `mcu_idf`, `mcu_hal`, `mcu_pico` | `Profiles`, `Advanced`, `ExpandedTargets` | Partial | SPI is controller only. I2C target mode only on AVR with Arduino. |
| ADC, DAC, PWM | same | `ExpandedTargets.test_analog_and_upgrade` | Partial | ESP32 uses ADC1 only. Arduino PWM frequency can be set only on ESP32. |
| Timers | `mcu_tim`, `mcu_advanced`, `mcu_ports` | `Advanced.test_timer_modes_and_conflicts` | Partial | Selected timers per family, not every instance. |
| Interrupts | `mcu_codegen`, `mcu_idf`, `mcu_pico` | `Profiles.test_timers_and_exti` | Partial | No pin interrupts with STM32Cube or AVR C. |
| Automatic pin assignment | `mcu_model.assign` | `Profiles.test_auto_assign` | Verified | |
| Conflict detection | `mcu_model.validate`, `mcu_resources` | `Resources` | Verified | |
| Arduino, ESP-IDF, STM32 HAL, AVR C and Pico SDK code | `mcu_codegen` and writers | `ExpandedTargets.test_export_matrix` | Verified | One main source file plus `src/user.h`. The modular layout of the plan arrives in Phase 13. |
| Code preview | `bench_mcu.render_code` | `Editor.test_vertical_code_split` | Verified | |
| Project export | `mcu_codegen.plan`, `apply` | `Regenerate`, `Store` | Verified | |
| Toolchain detection | `bench_mcu.check_tools`, `mcu_pico.tools` | `ExpandedTargets.test_kit_paths_and_overrides` | Verified | PlatformIO and Pico SDK. Arduino CLI and standalone ESP-IDF are not used. |
| Compilation, logs, memory use | `bench_mcu.build`, `log` | `Editor.test_usage_and_live_memory`, recorded builds | Verified | |
| Flashing | `bench_flasher`, `mcu_pico.build` | command tests | Awaiting evidence | |
| Clock tree | `mcu_clocks` | `Advanced.test_clock_limits` | Partial | Text, not a drawing. |
| DMA | `mcu_ports` | `ExpandedTargets.test_shared_dma_channels` | Awaiting evidence | Selected routes only. |
| CAN, I2S, USB, Ethernet, SDIO, RTC, watchdog | `mcu_ports`, `mcu_idf` | `ExpandedTargets.test_family_peripherals` | Awaiting evidence | Selected boards only. USB, Ethernet and SDIO start the hardware without device drivers. |
| Component templates | `mcu_parts`, `mcu_model.COMPONENTS` | `Advanced.test_driver_opt_in_and_conflicts` | Partial | Arduino only. |
| Reports | `mcu_reports` | `Profiles.test_reports` | Verified | |
| Live testing | `bench_mcu.handshake`, `feed` | `Editor.test_diagnostic_gate` and others | Awaiting evidence | Tested against simulated serial data. Not available for AVR C and STM32Cube. |

## Findings in 1.21.0 and what changed

| Finding, confirmed in the code | Version 1.22.0 |
| --- | --- |
| Pins, buses and components had no ID. Parts referred to pins by physical name, so moving a signal broke them. | Every object has a stable ID. **Move** on the GPIO page carries the settings and part references along. |
| `decode` rejected unknown fields in pins, TIM2 and advanced settings. | They are kept, shown as a warning and never used by a generator. |
| Any new default setting would have changed the diagnostic ID of old projects. | The ID is calculated from the old format. New fields must be left out while they have their default value. |
| Saving overwrote changes made by another program. | Saving compares the file with what was opened and refuses to overwrite newer content. |
| Export wrote files one after another. A failure left a mix of old and new files, and there was no backup. | Export is one operation with a preview, backup, verification and rollback. |
| A project with the same name could replace the generated files of another project. | The folder has to contain the same project ID. |
| Unsaved edits were lost in a crash. | Drafts are recovered at the next start. |
| Build output of the previous project appeared in the next one. | Late output stays in the main window. |
| Cancelling a Pico upload was reported as success. | It is reported as cancelled. |
| The user guide refers to a `PINS.md` file in exports. No generator writes one. | The guide now refers to **Report**. |

## Inventory

- **Project files:** `config.json` and any saved project, format 1 or 2. `.bench-generated.json` maps generated names to SHA-256 digests. Reports in JSON contain the configuration and can be opened again.
- **Diagnostic protocol:** `BF1 <id> <command>`. The ID is 16 hexadecimal digits, see [MCU_CONFIGURATOR.md](MCU_CONFIGURATOR.md#protocol).
- **Serial port ownership:** `bench_flasher` `session.acquire` and `release`. One job runs at a time through `Flasher.begin`. Extra monitors release the port for a job.
- **Build commands:** `pio run -d <folder> -e <board>` for PlatformIO, and CMake with Ninja for the Pico SDK (`mcu_pico.commands`).
- **Preferences:** `%APPDATA%\BenchFlasher\settings.json`. Unchanged.
- **Application data:** `%LOCALAPPDATA%\BenchFlasher` for logs, flash history and the firmware library. New: the `mcu` folder with locks, backups and drafts.
- **Installer inputs:** `requirements-build.txt`, Inno Setup, and for the Pico kit `build/pico-sdk`, `build/picotool.zip`, `build/portable`, CMake, Ninja and Arm GCC 13.3 on the packaging machine.

## Exit checks

| Check | Evidence | Result |
| --- | --- | --- |
| 1. Legacy round trip, upgraded copy, build | `Window.test_legacy_file_round_trip`, `Regenerate.test_legacy_folder_is_upgraded_after_review`, `Identity`, comparison of 176 configurations, sample builds | Passed. An Arduino Uno project exported by 1.21.0, with code added to `src/user.h`, built the same `firmware.hex` before and after the upgrade. Behaviour on a board was not compared. |
| 2. Interrupted save, draft recovery, competing edits | `Store`, `Window.test_draft_recovery`, `Window.test_two_windows_compete` | Passed |
| 3. Rename and move with dependent rules, one undo | `Identity.test_rename_and_move_keep_references`, `Window.test_move_is_one_undo_step`, `Resources` | Passed for parts. Rules do not exist before Phase 8, so a stored reference stands in for one. |
| 4. Cancel a scan, switch projects during a build | `Window.test_late_build_output` | Passed for builds. Folder scans arrive in Phase 11. |
| 5. Compatibility matrix and gaps | `mcu_compat`, `compatibility.csv`, this document | Published |

## Open gaps

1. No physical board has a recorded result. Flashing, live tests and peripherals need a bench session.
2. The GitHub `installer` job is expected to fail on a clean runner. `installer/build_pico.py` needs `build/pico-sdk`, `build/picotool.zip` and `build/portable`, and `.github/workflows/ci.yml` provides none of them.
3. The shared timing rules in `mcu_timing.py` are compared with the generated Arduino interrupt handler. The gesture code of Phase 6 and the simulator of Phase 16 have to use the same scenarios.
4. Resource allocation is collected in one place for reports and conflicts. The detailed rules of each peripheral are still in their own validators, and only signals can be moved with a list of alternatives. Buses still use **Auto assign**.
5. Locks cover windows and processes of one Windows user. Two computers that write to the same network folder are only protected by the check for changed files.
6. A configuration may contain text that a user typed into a label or description. Drafts and backups keep that text. The project format has no field for secrets.
7. The `.benchflasher/` layout belongs to Phase 13. This version neither reads nor writes it.
