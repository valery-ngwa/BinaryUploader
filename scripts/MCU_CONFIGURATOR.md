# MCU Configurator in Bench Flasher 1.26.0

## Workspace

The left panel groups **Device**, **GPIO**, **Buses**, **System** and **Parts**. Select a pin in the center to open GPIO. The right panel opens on **Code** and includes **Validation**, **Summary**, **Build**, **Live test** and **Serial**. Drag either vertical divider to resize the panels. Use **Expand** and **Restore** for a full-width code view.

Use the **Device** and **Framework** selectors above the workspace even when the left panel is hidden. Switching devices starts a fresh configuration. Save any edits you want to keep. The status button beside Framework opens validation details.

Press **F7** or **Monitor** for the **Serial** panel. It shares the main serial monitor's connection, port, baud rate, line ending, log and pause state. The two command entries keep separate drafts. Disconnect before choosing a different port. Clear affects both views. Select **Live test** for firmware-specific diagnostics.

F1 selects Device. F2 toggles the left panel and F3 toggles the right panel. F4 validates and F5 builds. Press F6 or click **Code** in the toolbar to reopen the preview. **Generate** shows validation errors when needed. The filter above the pinout highlights pins that support a selected function. Existing conflicts remain visible. Check the validation list before assigning a highlighted pin. Use **Device > Toolchain settings** to choose and check PlatformIO Core.

## First project

1. Open **Tools > MCU Configurator** and choose the exact board and framework. **Device > Match detected chip** filters by a previously detected chip. Confirm the module, board revision and memory yourself.
2. Use **Configuration > Rename** to give the project a unique name. Switch between **Headers** and **Package** on any listed board. Hover for details, click to edit, drag to pan and scroll to zoom. Header diagrams show connector order. ESP32 package views show the module. NodeMCU shows the ESP8266EX chip. Check the board drawing before wiring.
3. Select a pin, choose a function and click **Apply** before changing views. **Lock assignment** protects that pin against manual changes until you unlock and apply. **Buses > Auto assign** preserves every existing assignment. Disable a bus to reroute it automatically. Set clocks and timers under **System**.
4. Add optional wiring templates under **Parts**. Configure each signal first. SPI devices need separate chip selects configured as outputs initially HIGH. Display settings record controller, dimensions, rotation and control pins. Touch uses a separate template. I2C devices share one bus and need distinct addresses.
5. **Validate** checks applied settings. Select a pin-specific issue to locate it. Resolve errors before generation. Warnings call out shared hardware and boot pins. Check power, external circuitry, pin limits, boot conditions and actual board wiring independently.
6. **Save** stores the editable JSON configuration. Keep this outside your generated folder. **Report** writes a printable PDF with a connector diagram, a CSV table, Markdown or JSON. **Generate** opens a searchable file preview. **Export** takes a parent directory and creates a project subfolder.
7. Put custom initialization and loop code in `src/user.h`. Regeneration preserves that file and rejects edits to other managed files. See [Saving, regenerating and recovery](#saving-regenerating-and-recovery). Use a fresh folder for a different framework. Review any existing code before building it.
8. **Device > Toolchain settings** checks PlatformIO. Change the executable via **Build & Upload** in the main window. **Build** selects the generated project there and starts a background compilation. Check the **Build** panel for errors and memory usage. PlatformIO downloads missing packages on demand. The offline pack includes Core. Board compilers and frameworks may need internet access.
9. **Flash** compiles and uploads after confirmation. Check the selected port for AVR and ESP. Generated projects use the board profile's upload speed. STM32 uses the PlatformIO project uploader and requires the correct probe. The app checks the environment and available ESP chip information. It cannot prove which physical board is attached.

## Saving, regenerating and recovery

**Moving a signal.** Select a configured pin and press **Move**. The list shows every pin that can take the signal, and the reason why the others cannot. Its label, settings and the parts wired to it move along. One **Undo** reverts the whole change.

**Older projects.** Version 1.22 stores a permanent ID with each signal, bus and part. Projects from earlier versions open normally and their file stays unchanged. The first **Save** asks whether to upgrade the file, which keeps the original as `name.format1.json`, or to save an upgraded copy. Firmware that is already on a board still matches after the upgrade. Versions before 1.22 cannot open an upgraded project. A project from a newer version opens as read-only text.

**Unknown settings.** Fields that this version does not know are kept in the file and listed as warnings. They have no effect on the generated code.

**Exporting again.** When an export would replace files, a review window lists each file with its differences. Nothing is written until you press **Apply changes**. `src/user.h` is never replaced. An export is blocked if a generated file was edited elsewhere or if the folder belongs to a different project. A duplicated project counts as different, so export it to its own folder. If a write fails, the previous files are restored. **Configuration > Restore previous export** undoes the last write to a folder and keeps files that you edited since.

**Changes by other programs.** If another window or editor changed the project file after you opened it, **Save** does not overwrite it and offers to save your version separately.

**Recovering edits.** Unsaved edits are stored about a second after each change. After a crash or power loss the configurator lists them at the next start. **Compare** shows the differences to the saved file, **Recover as copy** opens the draft without touching the original, and **Discard** deletes it.

Drafts and the last 20 backups of each folder are in `%LOCALAPPDATA%\BenchFlasher\mcu`.

The **Summary** panel starts with a list of used pins, timers, DMA channels and other resources. **Device > Compatibility matrix** shows what each board and framework offers and which builds were recorded. Background and known gaps are in [PHASE_5A_AUDIT.md](PHASE_5A_AUDIT.md).

## Buttons, PWM timing and rules

These settings add code to the exported firmware only when a project uses them. Projects without them export the same files as before. Nothing in these windows drives a pin. Changes reach a board only after you export, build and flash.

### Buttons and touch

1. Configure a pin as **Input** or **Touch**, select it and press **Button behaviour**.
2. Choose **Momentary button**, **Toggle on press** or **Latching switch**, then set the pressed level and timing. The example timeline shows when each event is reported.
3. Tick the events your code needs and press **Apply**.

| Setting | Start value | Meaning |
| --- | --- | --- |
| Debounce | 30 ms | A level counts after it was stable for this long. |
| Click window | 350 ms | A next press within this time after a release continues a double or triple click. |
| Long press | 1000 ms | Reported at this time, or on release if Very long is also used. |
| Very long press | 5000 ms | Replaces Long. |
| Repeat every | 250 ms | Repeats while held, starting after the long press time. |

A button held through a reset is ignored until it is released. Single is reported at once if neither Double nor Triple is used, and otherwise after the click window.

Touch pins also have a press and a release threshold, counted from the idle value that the firmware tracks. Read the electrode under **Live test**, idle and touched, and set both thresholds between the two. The original ESP32 counts down on touch. The ESP32-S2 and S3 count up.

**Calibrate touch** sets the thresholds for you. Flash the project with diagnostics, connect under **Live test**, then record the electrode idle and touched. It suggests nothing if the two do not separate clearly. Build and flash again to use the new values.

### Knobs, keypads and touch sliders

A variable can follow a rotary encoder, a matrix keypad, a touch slider or a touch wheel. Configure the pins first, two inputs for an encoder, one input per row and column for a keypad, or three or more touch pins. Then select the variable under **Rules > Variables** and press **Knob, keypad or slider...**.

An encoder adds or subtracts a step for each click. A keypad stores the number of the pressed key, counted along the rows, and 0 when no key is pressed. A slider or wheel stores the position of the finger. Rules use the variable like any other.

### PWM timing

Select a **PWM** pin and press **PWM timing**. Choose a preset for an LED, fan, DC motor, servo or passive buzzer, or enter frequency, resolution, start value and limits. The window shows the achievable frequency, period, resolution and active time. The waveform is calculated, not measured. With **Pulse width**, the pulse stays the same when the frequency changes. If pins share a timer, one checkbox applies the timing to all of them.

This is available for ESP32 boards and for Pico and Pico 2. Other frameworks control their PWM timers themselves, so their pins keep the shared settings.

### Rules

Open **Rules** from the menu, or select a button and press **Add rule**. A rule has a trigger, optional conditions and up to three action lists.

| Part | Choices |
| --- | --- |
| When | A button or touch event, a value crossing a threshold, a timer, start-up, a changed variable, a state, a received message, or a connection that is lost or restored |
| If | Comparisons in nested **All of**, **Any of** and **Not** groups |
| Then, Otherwise, If unavailable | Output, pulse, PWM value or ramp, wait, check again, change a variable, call your code, cancel another rule, send text, save, sleep, repeat |

New and duplicated rules start disabled. Rules for the same event run by priority, then in list order, and all of them see the values from before the event. Waits do not block the firmware. **If still running** decides whether a new event is ignored, starts the rule again or runs it once more afterwards.

A value is unavailable if it is unknown or has expired. A condition that depends on it runs **If unavailable**, never **Otherwise**. Export is blocked if rules conflict over an output, trigger each other endlessly or refer to something that was deleted.

**Variables** hold whole numbers, yes or no, or named states. They start from their initial value after each reset, unless **Keep after restart** is on.

The **Diagram** tab draws the selected rule. Drag a step from the list on the left to its place, and drag a box to move it. Double-click a box to edit it. With the keyboard, the arrow keys choose a box, Ctrl+Left and Ctrl+Right move it and Insert adds the step chosen in the list. **Undo** takes back each change. With three or more PWM outputs, **Add colour** in the rule editor turns a colour into one PWM step per channel.

### State machines

Create a variable of type **State** and list its states. The trigger **State** starts a rule when a state is entered, left, or kept for a time. Change the state with a **Variable** step. Rules for leaving the old state run before those for entering the new one. If a change and a timeout happen together, the change wins.

### Messages

The trigger **Message** compares a received line with a text. It can also store a whole number that follows, so `LEVEL 42` sets a variable to 42. Lines over 47 characters are dropped. **Send** writes a text and optionally a value.

With Arduino both use Serial at 115200 baud, together with the live test if diagnostics are on. With other frameworks, or if the project uses a UART bus, pass received characters to `bench_receive` in `user_loop`. **Send** also works with ESP-IDF.

### Stored variables

**Keep after restart** stores a variable on every board except the Due, the Uno32, NUCLEO-F767ZI and NUCLEO-H743ZI. Changes are written two seconds after the last one, and at least once a minute while the value keeps changing. Unchanged values are never written again. Two copies take turns, so an interrupted write leaves the previous values. STM32 boards and the Pico reserve two areas of their flash, which the program can no longer use. They stop for the time of an erase. ATmega boards use EEPROM addresses 0 to 543 and pause for up to about a second while writing. Your code receives `BENCH_EVENT_SAVED` or `BENCH_EVENT_SAVE_FAILED`.

EEPROM and flash wear out. Do not store values that change all the time.

### Sleep

The **Sleep** step needs a project without diagnostics.

| Mode | Boards | Wakes | Then |
| --- | --- | --- | --- |
| Light | All | After a time, or when an input with button behaviour changes | The rule continues |
| Deep | ESP32 boards, Blue Pill, Black Pill, NUCLEO-F072RB, G071RB and L476RG, Pico 2 | After a time, or with the wake pin that you choose. The Pico 2 wakes only after a time | The program restarts |

STM32 boards wake from deep sleep when PA0 (A0 on Nucleo boards) goes high. How much current light sleep saves differs a lot between boards. Measure it on yours.

Sleep waits until pulses, ramps and button presses have ended and stored variables are saved. After ten seconds it gives up and reports `BENCH_EVENT_SLEEP_BLOCKED`. The press that wakes the chip does not count as a click.

### Sensors and displays

With Arduino on ATmega and ESP32 boards, the **Parts** page offers BME280, DHT11, DHT22 and DS18B20. Create the variables first, then choose one for each reading. **Multiply by** 10 keeps one decimal, so 23.4 is stored as 234. A failed or out-of-range reading makes the variable unknown. An SSD1306 display can show four variables and a 16x2 LCD two.

Reading a DHT sensor blocks the program for about 25 ms.

### Power budget

**Power budget** in the menu calculates average current and battery life from the states of one cycle. If a current is unknown, it shows no battery life. The project stores the table, and reports include it.

### Offline preview

The **Offline preview** tab runs the enabled rules on this PC. Enter one change per line with its time in ms, the name and the value:

```text
100 KEY press
250 KEY release
3000 temperature 41
```

| Line | Effect |
| --- | --- |
| `500 temperature unknown` | A missing sensor |
| `500 temperature hold 90 for 2000` | Stays at 90 for 2000 ms, whatever rules or readings say. Also works for buttons and analog inputs |
| `0 LEVEL noise 5` | An analog input changes at random by up to 5. The same script always gives the same values |
| `500 volume turn -3` | Three clicks of an encoder |
| `500 code press 5`, `600 code release 5` | A keypad key |
| `500 dimmer touch 50`, `900 dimmer touch none` | A finger in the middle of a slider, then none |
| `500 link down`, `900 link up` | A cable or network is disconnected and connected again |
| `500 link speed 12 00` | The message speed arrives over CAN, ESP-NOW or BLE, with its bytes |
| `500 link speed 5, 6` | The same over MQTT or HTTP, with its numbers |

### Your code

`src/user.h` receives the events and callbacks. `src/events_example.h` lists the names of this project. Projects exported before 1.23 keep their own `user.h`, and the build prints a note until the two functions are added:

```cpp
#ifdef BENCH_LOGIC
#define BENCH_EVENTS 1
static void user_event(const bench_event *e) {
  if (e->id == BENCH_PIN_KEY && e->event == BENCH_EVENT_DOUBLE) { /* your code */ }
}
static void user_action(uint32_t id) {
  if (id == BENCH_DO_START_PAIRING) { /* your code */ }
}
#endif
```

Set variables with `bench_set(BENCH_VAR_TEMPERATURE, 41)` and mark them unknown with `bench_invalidate`. Keep both functions and the main loop short, because buttons are read once per loop.

### Calculated variables, functions and tasks

Under **Rules > Variables** a variable can hold a calculation, such as `map(level, 100, 900, 0, 500)`. Calculations use whole numbers with `+ - * / %`, comparisons, `and`, `or`, `not` and the functions min, max, abs, if, known, fallback and map. A division drops the remainder. A result that does not fit in 32 bits, a division by zero or an unknown operand makes the variable unknown.

A rule with the trigger **Function** can be called from several other rules. **Tasks** run your own code from `user.h` periodically or once. ESP32 boards run them as FreeRTOS tasks. Every other board calls them one after another from the main loop, so keep them short.

### Protocols

**Protocols** sends and receives binary frames over a UART: frames with start bytes, SLIP frames, or Modbus RTU as a server or client. Define messages and registers, then use **Example frame** and **Parse** to try them without a board. Rules can react to a received frame and send one.

ESP32 boards can also use the same frames over TCP, and boards with a USB serial port over USB. These kinds exchange whole messages instead:

| Kind | Boards | A message is |
| --- | --- | --- |
| CAN | ESP32 boards with CAN, Uno R4 | An identifier with up to 8 bytes. A CAN transceiver is needed |
| MQTT | ESP32 boards | A topic with numbers as text |
| HTTP server | ESP32 boards | A path. Reading it returns the values, and changing them needs the token |
| ESP-NOW | ESP32 boards | A code with bytes, sent to one board or to all nearby |
| BLE | ESP32 boards except the S2 | A characteristic that a phone reads, writes or is notified of |

Network names, passwords, broker addresses and tokens are never part of a project. The export contains `src/bench_secrets.example.h`. Copy it to `src/bench_secrets.h` and enter your values there. Bench Flasher never reads or stores that file. Keep it out of backups and version control that other people can see.

The window warns where a connection is not encrypted. TCP, the HTTP server and ESP-NOW are not, so use them only where you trust everyone in range.

### Sensor measurements

**Measurement...** on a variable takes readings from an ADC pin or another variable. You set the plausible range, the largest jump, a filter (average, median or low-pass) and a calibration curve of up to 16 points. The variable becomes unknown when the reading is missing, outside its range or outside the curve. Calibration records keep the instance, equipment, date and samples. **Thermistor...** calculates a curve from the data of the sensor.

### Known limits

| Area | Not available in 1.26 |
| --- | --- |
| PWM | Phase, dead time and fault inputs outside the existing STM32 TIM1 settings, exact timing on frameworks that manage their timers |
| Touch | Wake-up, external controllers such as MPR121 |
| Calculations | Fractions, local values and parameters of functions. Tasks are not simulated |
| Protocols | CAN FD, scaled CAN signals, Modbus TCP, HTTP client, networks on ESP8266, Uno R4 and Pico, USB keyboard, mouse and storage, AVR C projects. Sending waits until the bytes are written. AVR boards handle Modbus frames up to 64 bytes |
| Measurements | Sources other than an ADC pin or a variable, curves with fractions |
| Storage | Due, Uno32, NUCLEO-F767ZI and H743ZI, reading or comparing stored values from the PC, passwords |
| Sleep | Deep sleep on the other boards, a wake pin on the Pico 2, light sleep together with a network connection |
| Simulation | Your own callbacks and electrical faults of the hardware |

ADC values used by rules are read every 20 ms. The generated logic was compared with the preview on a PC and sample projects were compiled for each framework. Button feel, touch thresholds, PWM waveforms, knobs, keypads, sliders, sleep current, sensor readings, protocols, networks and stored values have not been checked on physical boards.

## Project tools

### Import, compare and export

**Configuration > Import existing project...** reads a PlatformIO or ESP-IDF project without running its scripts or changing its files. Each finding names its file and line and is marked Confirmed, Inferred, Unresolved or Conflict. A pin without a finding is not proven to be free. Correct findings before you use them.

**Compare changes...** shows what differs between the last agreed configuration, the files on disk and the open project. **Export project...** writes a complete project, separate modules, or a library for another application. Files under `generated/` belong to Bench Flasher. The entry file and `user.h` are written once and then belong to you.

### Libraries, own parts and driver packages

**Libraries** lists the libraries of the project with their pinned versions. A part profile describes the wiring of a part without code.

**Drivers** manages driver packages for I2C sensors in Arduino projects. A package holds only data: bytes to write, waits, bytes to read, an optional checksum and how to convert the answer into whole numbers. Bench Flasher writes the C code. Nothing in a package is run on this computer.

1. Choose **New...** or select a package and choose **New version...**.
2. Enter the steps from the datasheet, such as `write 24 00`, `wait 20` and `read 6`.
3. Type an example answer from the datasheet and choose **Test**.
4. Choose **Install**, then **Add to project...**. New variables receive the values.

A failed measurement makes the variables unknown and the next one starts again with the setup. A project keeps its own copy of the package, so it still opens and builds on another computer. **Switch on or off** blocks a package on this computer. An installed version is never changed. Give a change a new version. SHT31 and LM75B are built in. They were written from the datasheets and have not been tried with a real sensor.

### History, templates and other boards

**History...** keeps saved revisions and named snapshots on this computer. **Templates...** inserts a reusable part of a configuration, and names are changed when they are already used. Save it again under the same name to make a new version. Projects that use it do not change. **Used in this project...** compares the original, your project and the new version. Changes that you did not touch are marked, your own changes stay unless you mark them, and **Detach** ends the connection. **Move to another board...** creates a separate project and lists what does not fit. **Device > Own boards...** describes a board of your own around a chip that Bench Flasher already knows. The base board still decides chip, memory, clock and framework.

### Editor and debugger

**Editor** opens the project, a file or a comparison in the editor that you choose. **Debug** writes `bench-debug.code-workspace` and `debug/bench.gdb` for the Cortex-Debug extension of VS Code. This covers the STM32, Nucleo and Pico boards with ST-LINK, CMSIS-DAP or J-Link, as listed in the window. The window also checks that the built program matches the project and translates crash addresses into source lines. For ESP32 boards use the ESP-IDF extension of Espressif.

### Inspect and simulate

**Inspect** records signals from a board or the offline simulation over time. **Run to...** goes to the next moment when a signal has a value or a rule runs. Checks describe what must happen in a scenario and can be run together. A recording always says where it came from. Playing it back never sends anything to a board.

### Wiring

**Wiring** draws the board, its parts and the wires. Move the boxes, set colour, length and notes, and save the drawing as SVG or PDF. The other pages show the wire table, the parts list and assembly steps. **Compare with...** shows changed wires. The checks use the limits stored in the part profiles. They do not replace a review of the circuit.

### Releases

**Releases** keeps the built files of one version together with their checksums and settings. A release is never changed after it was made. Try it on one pilot device first. The batch only continues after you approve the pilot, and an interrupted batch can go on later. ESP boards can be programmed from this window. For other boards, enter the result by hand. **OTA check...** and **Rollback options...** explain what is possible before you use the OTA tab.

### Keyboard, text size and recovery

Every tool window can be used with Tab, Space, Enter and the arrow keys, and Escape closes it. The main window has **View > Text size** with 100, 125 and 150 %. It is used after a restart. A damaged settings file is kept as `settings.damaged.json`, and Bench Flasher starts with its defaults.

[QUALIFICATION.md](QUALIFICATION.md) lists what was checked for each board family, the measured times and what is still open.

### Limits of the project tools

| Area | Not available in 1.26 |
| --- | --- |
| Templates | Taking over new items of a newer version. Add the template again to get them |
| Own boards | Another chip, memory size or clock than the base board |
| Driver packages | SPI, UART and analog sensors, displays, frameworks other than Arduino, actions such as starting a heater, packages with own code |
| Debugger | Starting and stepping inside Bench Flasher. The attach settings were never tried with a probe |
| Wiring | Supply and current values for the built-in parts, exchange with KiCad |
| Releases | Signing, secure boot provisioning, programming boards other than ESP from the batch. The start check needs live diagnostics |
| Accessibility | A check with a screen reader |
| Installation | Automatic tests of repair, upgrade and uninstall |

## Profile coverage

| Board and reference | Target ID | Frameworks |
| --- | --- | --- |
| [ESP32 DevKitC V4](https://docs.espressif.com/projects/esp-dev-kits/en/latest/esp32/esp32-devkitc/user_guide.html) with WROOM-32 | esp32dev | Arduino, ESP-IDF |
| [ESP32-S3 DevKitC-1 v1.1](https://docs.espressif.com/projects/esp-dev-kits/en/latest/esp32s3/esp32-s3-devkitc-1/user_guide_v1.1.html) with WROOM-1 N8, no PSRAM | esp32-s3-devkitc-1 | Arduino, ESP-IDF |
| [ESP32-S3 DevKitC-1 v1.1 N8R8](https://docs.espressif.com/projects/esp-dev-kits/en/latest/esp32s3/esp32-s3-devkitc-1/user_guide_v1.1.html) | esp32-s3-devkitc-1-n8r8 | ESP-IDF, Arduino |
| ESP32-S3 DevKitC-1 N16 | esp32-s3-devkitc-1-n16 | ESP-IDF, Arduino |
| ESP32-S3 DevKitC-1 N16R2 | esp32-s3-devkitc-1-n16r2 | ESP-IDF, Arduino |
| ESP32-S3 DevKitC-1 N16R8 | esp32-s3-devkitc-1-n16r8 | ESP-IDF, Arduino |
| ESP32-S3 DevKitC-1 N32R8V | esp32-s3-devkitc-1-n32r8v | ESP-IDF, Arduino |
| [Uno R3 A000066](https://docs.arduino.cc/resources/pinouts/A000066-full-pinout.pdf), DIP | uno | Arduino, AVR C |
| [Mega 2560 R3 A000067](https://docs.arduino.cc/resources/pinouts/A000067-full-pinout.pdf) | megaatmega2560 | Arduino, AVR C |
| [Nano Classic A000005](https://docs.arduino.cc/resources/pinouts/A000005-full-pinout.pdf), old bootloader | nanoatmega328 | Arduino, AVR C |
| [Blue Pill reference](https://stm32-base.org/boards/STM32F103C8T6-Blue-Pill.html), [STM32F103C8](https://www.st.com/resource/en/datasheet/stm32f103c8.pdf) | bluepill_f103c8 | Arduino, STM32Cube HAL with optional LL GPIO |
| [WeAct Black Pill v1.2 header reference](https://stm32-base.org/boards/STM32F401CCU6-WeAct-Black-Pill-V1.2.html), [STM32F401CC](https://www.st.com/resource/en/datasheet/stm32f401cc.pdf) | blackpill_f401cc | Arduino, STM32Cube HAL with optional LL GPIO |
| [ESP32-S2 Saola-1 v1.2](https://docs.espressif.com/projects/esp-dev-kits/en/latest/esp32s2/esp32-s2-saola-1/user_guide_v1.2.html) | esp32-s2-saola-1 | ESP-IDF |
| [ESP32-C3 DevKitM-1](https://docs.espressif.com/projects/esp-dev-kits/en/latest/esp32c3/esp32-c3-devkitm-1/user_guide.html) | esp32-c3-devkitm-1 | Arduino, ESP-IDF |
| [ESP32-C6 DevKitC-1 v1.2](https://docs.espressif.com/projects/esp-dev-kits/en/latest/esp32c6/esp32-c6-devkitc-1/user_guide.html) | esp32-c6-devkitc-1 | ESP-IDF |
| [NodeMCU 1.0 / ESP-12E](https://github.com/nodemcu/nodemcu-devkit-v1.0) | nodemcuv2 | Arduino |
| [Arduino Leonardo](https://docs.arduino.cc/resources/pinouts/A000057-full-pinout.pdf) | leonardo | Arduino |
| [Arduino Micro](https://docs.arduino.cc/resources/pinouts/A000053-full-pinout.pdf) | micro | Arduino |
| [Arduino Pro Mini 5V 16 MHz](https://docs.arduino.cc/retired/boards/arduino-pro-mini/) | pro16MHzatmega328 | Arduino, AVR C |
| [Arduino Uno R4 Minima](https://docs.arduino.cc/resources/pinouts/ABX00080-full-pinout.pdf) | uno_r4_minima | Arduino |
| [Arduino Due / Programming USB](https://docs.arduino.cc/resources/datasheets/A000062-datasheet.pdf) | due | Arduino |
| [NUCLEO-F072RB](https://www.st.com/en/evaluation-tools/nucleo-f072rb.html) | nucleo_f072rb | Arduino |
| [NUCLEO-F767ZI](https://www.st.com/en/evaluation-tools/nucleo-f767zi.html) | nucleo_f767zi | Arduino |
| [NUCLEO-G071RB](https://www.st.com/en/evaluation-tools/nucleo-g071rb.html) | nucleo_g071rb | Arduino |
| [NUCLEO-H743ZI](https://www.st.com/en/evaluation-tools/nucleo-h743zi.html) | nucleo_h743zi | Arduino |
| [NUCLEO-L476RG](https://www.st.com/en/evaluation-tools/nucleo-l476rg.html) | nucleo_l476rg | Arduino |
| [Raspberry Pi Pico](https://www.raspberrypi.com/documentation/microcontrollers/pico-series.html) | pico | Pico SDK |
| [Raspberry Pi Pico 2](https://www.raspberrypi.com/documentation/microcontrollers/pico-series.html) | pico2 | Pico SDK |
| [chipKIT Uno32](https://digilent.com/reference/_media/chipkit_uno32/chipkit_uno32_rm.pdf) | uno_pic32 | Arduino |
| [Feather nRF52840 Express](https://learn.adafruit.com/introducing-the-adafruit-nrf52840-feather/pinouts) | adafruit_feather_nrf52840 | Arduino |

All 30 profiles include a top-view package or module diagram. Use the board headers for wiring. Check each signal against the linked pinout. Connector groups may show only a subset of pins. Nucleo profiles use Arduino numbering and reserve D0/D1. Check jumpers, ST-LINK, Ethernet and other onboard circuits before wiring. Arduino Due exposes a subset of D0-D21 and A0-A11. Use its programming USB port. Choose the 5 V, 16 MHz Pro Mini only. For the Uno32, select the analog jumpers to match your wiring. Bus and interrupt availability varies by board. Use the listed routes and check core defaults for each revision.

## ESP32 memory, power and peripherals

### ESP32-S3 Arduino and ESP-IDF

Select the exact module under Device. N8R8, N16, N16R2, N16R8 and N32R8V open in ESP-IDF to preserve existing projects. Select **Arduino** in the framework picker for PlatformIO Arduino builds. Use a fresh folder when switching frameworks. Disable ESP-IDF-only options such as timed sleep and ADC calibration before switching.

Arduino uses the platform's default 8 MB or 16 MB partition layout, or large_littlefs_32MB on N32R8V. These layouts include a filesystem. Selecting the custom dual OTA layout gives larger equal application slots and removes filesystem space. Back up first. The Arduino examples use the custom layout.

The **Build** panel displays the latest RAM and flash figures reported by PlatformIO. Flash capacity here means the application slot. RAM usage covers static allocations and does not measure runtime PSRAM consumption.

After flashing the matching Arduino diagnostic project and completing Handshake on UART0 at 115200 baud, press **Check memory**. The BF1 MEMORY command reports flash, initialized PSRAM and free heap in bytes. CHECK MEMORY PROFILE indicates a mismatch. A missing or uninitialized PSRAM chip reports zero. N16 disables PSRAM, so this command cannot detect extra uninitialized RAM on that profile. Check the module marking before flashing.

Match the module marking and DevKitC-1 v1.1 connector layout before flashing. The [WROOM-1 datasheet](https://documentation.espressif.com/esp32-s3-wroom-1_wroom-1u_datasheet_en.pdf) lists **N16** with no PSRAM, **N16R2** with 2 MB quad PSRAM and **N16R8** with 8 MB octal PSRAM. These use 16 MB quad flash and optional 8128 KiB OTA slots. N16R8 reserves GPIO35–37.

The [WROOM-2 N32R8V datasheet](https://www.espressif.com/sites/default/files/documentation/esp32-s3-wroom-2_datasheet_en_0.pdf) specifies 32 MB octal flash and 8 MB octal PSRAM. GPIO35–37 are unconnected. GPIO47 and GPIO48 operate at 1.8 V and are reserved. Optional OTA slots are 16320 KiB each. Do not use this profile for a generic N32R8 board without checking the exact module and flash type.

For these four ESP-IDF profiles, build in a fresh project folder to avoid reusing cached memory settings. Back up flash before changing partitions. Flash the complete project first. The OTA partition layout requires a compatible updater in the application for wireless updates. Live diagnostics use UART0 at 115200 baud.

The **N8R8** profile uses the PlatformIO esp32-s3-devkitc-1 target with 8 MB flash and 8 MB octal PSRAM at 80 MHz. It reserves GPIO35 through GPIO37 for the memory interface. The generated project excludes the unused ESP-IDF esp_lcd component because Xtensa GCC 14.2 crashed while compiling its RGB driver. Choose N8 for an 8 MB module without PSRAM. See [Espressif external RAM settings](https://docs.espressif.com/projects/esp-idf/en/stable/esp32s3/api-guides/external-ram.html).

**System > Dual OTA slots** generates partitions.csv for ESP32 family profiles with Arduino or ESP-IDF. The layout includes NVS and OTA metadata with two equal application slots. A 4 MB board has 1984 KiB per slot and an 8 MB board has 4032 KiB per slot. It has no filesystem partition or factory fallback. Verify actual flash capacity and back up existing data before writing a changed table. Export to an empty folder, review the CSV, and install the full build by cable first. Only use an application BIN for subsequent OTA transfers after implementing a compatible device-side receiver. The partition layout alone provides no network service. See the [ESP-IDF partition guide](https://docs.espressif.com/projects/esp-idf/en/stable/esp32/api-guides/partition-tables.html).

In **System**, ESP-IDF provides timer wake from light or deep sleep after each user_loop. Deep sleep runs startup again. Avoid actuators during testing and expect USB or serial interruptions. The optional watchdog registers the main task and feeds it after user_loop. Timeout and reset policy follow sdkconfig. The editor prevents simultaneous timed sleep and watchdog use.

Under **Buses**, choose **I2S** for 16-bit stereo Philips reception, with BCLK and WS as controller outputs and DIN as input. Connect an external source with compatible levels and timing. The generated bf_i2s_read(data, frames, &bytes, timeout_ms) expects two int16_t elements per frame. The I2S receiver and timed sleep are mutually exclusive. See the [ESP-IDF I2S reference](https://docs.espressif.com/projects/esp-idf/en/release-v5.5/esp32/api-reference/peripherals/i2s.html).

ESP-IDF SPI supports up to three automatic chip selects. Fill CS 0 first, then CS 1 and CS 2. Devices use the same mode and clock, with handles bf_spi, bf_spi1 and bf_spi2. Leave all CS fields empty for manual selection. I2C offers optional weak pull-ups and 7-bit or 10-bit device addressing where supported. The S2 profile uses 7-bit addresses. Check external pull-ups. **Auto assign** considers alternative routes while preserving existing signals and locked pins. If a small board lacks enough free signals, enable only the buses in use.

## Pico and Pico 2

Leave **Install Pico SDK 2.2.0 and offline build tools** checked in Windows Setup. This independent option includes the [Pico SDK](https://github.com/raspberrypi/pico-sdk/releases/tag/2.2.0), TinyUSB support for the RP boards, picotool 2.3.1, Arm GNU 13.3, CMake, Ninja and a private Python runtime. It supports Arm builds for the standard non-W boards. Wireless stacks, other Arm architectures and the board-specific PlatformIO packages are excluded.

Open **Tools > MCU Configurator**, select **Raspberry Pi Pico** or **Raspberry Pi Pico 2**, then choose **Device > Pico SDK settings**. Leave both paths blank for the bundled SDK and picotool. Existing custom paths still take precedence. Use **Check versions** to inspect the build executables. No PATH changes or separate downloads are needed for the bundled setup. Without the kit, provide the external SDK and put Arm GNU, CMake, Ninja and Python on PATH.

**System** sets a shared PWM frequency and 8 to 15 bits of resolution. The preview shows the achieved rate using the [hardware PWM divider](https://www.raspberrypi.com/documentation/pico-sdk/hardware.html). A frequency of zero selects the fastest rate at that resolution. Each duty value from 0 through 255 scales to the selected counter range. The watchdog starts before user_setup and refreshes after user_loop. Select a GPIO edge interrupt for sleep and disable the watchdog first. Read an input counter such as edges_GP6 in user code. Sleep waits for an interrupt with WFI.

**Buses** supports UART0 and UART1 with optional flow control, 7 or 8 data bits, parity and stop settings. SPI0 supports 8 and 16 bits and modes 0 to 3. I2C0 supports optional weak internal pull-ups. Fit external pull-ups suitable for the bus speed and load. ADC averaging uses GP26 to GP28.

The two UARTs, SPI controllers and I2C controllers have selectable pin routes. The original UART, I2C and SPI entries represent instance 0. The entries ending in 1 represent the second controller. **System > ADC DMA blocks** captures a finite block from one ADC input before each user_loop. Select averaging 1. The array bf_samples contains BF_ADC_COUNT 12-bit values. There are gaps between blocks. USB diagnostics require blocks of at most 100 ms. Check the sample rate and block size against your watchdog deadline.

**Build** writes bench.uf2 in build-pico-kit or build-pico2-kit for the offline tools. External builds use build-pico or build-pico2. To flash, hold BOOTSEL while connecting the board, then select the drive root when prompted. Bench Flasher checks the default family ID and UF2 block layout, then asks for confirmation. This cannot identify a board revision or distinguish every board using the same chip. Confirm the physical board and unplug other boot drives first.

The STM32 header references are third-party diagrams. PlatformIO identifies the F401 target as Black Pill V2.0. Verify your board's pinout, external flash, oscillator and probe against its schematic. Other revisions and clones may differ. Select the S3 profile matching the exact module marking. N8 and N8R8 use different memory settings.

## Framework features

**Arduino** supports GPIO, debounced interrupts, ADC averaging, PWM duty inversion, UART framing, I2C and SPI. On AVR, enter a decimal target address from 8 to 119 for I2C target mode. The generated callbacks keep the last incoming byte in `bf_received` and serve `bf_reply`. Zero selects controller mode. Timer1 uses periodic CTC interrupts. Verify AREF wiring before changing reference sources.

**AVR C** generates register-level code for digital inputs, outputs, pull-ups, ADC sampling, UART initialization and Timer1. A pin named STATUS has `BF_STATUS_MASK`, `BF_STATUS_PORT` and `BF_STATUS_INPUT` when configured as digital GPIO. Call `bf_read_A0()` for a configured A0. The project uses PlatformIO's AVR compiler without the Arduino runtime.

**ESP32** Arduino and ESP-IDF support ADC1 averaging and attenuation, 8-bit LEDC and [listen-only TWAI](https://docs.espressif.com/projects/esp-idf/en/release-v5.5/esp32/api-reference/peripherals/twai.html) with an external CAN transceiver. Use `bf_can_read(&frame)` to poll the receive queue. Classic ESP32 adds DAC. Arduino supports capacitive touch reads. ESP-IDF supports configurable output drive, GPIO interrupts, SPI2 DMA, I2C controller, UART buffering and paired RTS/CTS. A level-triggered interrupt disables its pin after firing. Clear the condition before calling `gpio_intr_enable`. The ADC read helper returns raw averaged samples. On ESP-IDF enable the calibrated reader to generate a helper such as bf_mv_IO32(). It returns -1 when calibration is unavailable. The Saola uses 13-bit oneshot samples. On classic ESP32 select DAC and enter a cosine frequency from 200 to 200000 Hz, or zero for a fixed value. Both wave channels share the frequency. Use `bf_add_device` to add an I2C device with the configured bus speed.

**STM32Cube** uses HAL startup and peripheral drivers with optional LL GPIO. The clock panel previews the selected oscillator and PLL recipe, bus, timer and ADC frequencies. Apply frequency and divider changes before opening TIM2. The F103 PLL recipes assume 8 MHz HSE. F401 presets use internal HSI. Validate all clock limits and confirm oscillator hardware. Select I2C1, SPI1 with 8 or 16 bit words, and USART1 under **Buses**. The SPI prescaler selects a rate at or below the requested maximum.

- For ADC1 polling, use `bf_read_adc()`. For continuous scans, enable circular DMA and read `bf_samples[BF_ADC_INDEX_PA0]` for a configured PA0. Values change asynchronously. The UART DMA option fills a separate 256-byte circular buffer `bf_rx`. Read its write position using the remaining DMA count and handle wraparound in user code. Fixed routes follow [RM0008](https://www.st.com/resource/en/reference_manual/rm0008-stm32f101xx-stm32f102xx-stm32f103xx-stm32f105xx-and-stm32f107xx-advanced-armbased-32bit-mcus-stmicroelectronics.pdf) and [RM0368](https://www.st.com/resource/en/reference_manual/rm0368-stm32f401xbc-and-stm32f401xde-advanced-armbased-32bit-mcus-stmicroelectronics.pdf).
- TIM2 supports periodic interrupts, PWM, toggle output compare, input capture and quadrature counting. PA1 serves channel 2. Encoder mode also uses PA0. Read `bf_ticks` for periodic events, `HAL_TIM_ReadCapturedValue(&bf_tim, TIM_CHANNEL_2)` for capture or `__HAL_TIM_GET_COUNTER(&bf_tim)` for encoder position. The capture frequency sets counter overflow. The panel calculates the prescaler, reload value and resulting frequency using a common 16-bit range.

### Dedicated transfers and alternate pin functions in 1.15.0

Use **Buses** for serial and SPI pins. Use **System > Peripherals / DMA** to assign hardware functions. Validate with F4. Generated examples configure real outputs at startup. Check pin voltages, external loads and boot requirements before connecting a board.

| Board | Configuration | Pins and behavior |
| --- | --- | --- |
| Arduino Due | Enable UART1, UART2 or UART3 in Buses, then select TX, RX or both for each PDC | UART1 uses USART0 on D18/D19, UART2 uses USART1 on D16/D17 and UART3 uses USART3 on D14/D15. Each pair lists TX first. |
| Uno R4 Minima | Choose a DAC DTC waveform | A0 drives a 100 Hz or 1 kHz sine, 100 Hz sawtooth or 100 Hz square wave immediately on boot. The AnalogWave driver uses a timer and the Data Transfer Controller. Keep PWM and other A0 assignments disabled. Call bf_dac.stop() to stop the timer. |
| Uno R3, Nano Classic, Pro Mini | Apply Timer1 Hz, then choose OC1A or OC1B | D9 or D10 respectively. Both Arduino and AVR C exports support hardware toggling. |
| Mega 2560 | Same Timer1 setup | D11 or D12. The output frequency is half the actual compare interrupt frequency. Check the exported report for the rounded result. |
| Leonardo and Micro | Select D5 OC3A | Timer3 generates a 100 Hz, 500 Hz, 1 kHz or 10 kHz square wave on D5. Leave the pin free in GPIO and avoid other Timer3 users. |
| chipKIT Uno32 | Select SPI | SPI2 uses D11 MOSI, D12 MISO and D13 SCK. Check the jumper positions. Use MSB first, configure chip select as an output and control it in user code. This profile has no selectable DMA channels. |
| NodeMCU ESP8266 | Use Swap UART pair in Buses | UART0 moves from IO1/IO3 to IO15/IO13. Keep IO15 low during reset. IO13 overlaps SPI. After setup the USB bridge no longer carries Serial traffic. Auto assign keeps the default pair. |

**Due PDC transfers.** The SAM3X Peripheral DMA Controller has dedicated connections to the USARTs. Enabling a PDC option gives it exclusive use of the chosen port, including when only one direction is enabled. Disable live diagnostics and avoid Serial1, Serial2 or Serial3 calls on ports assigned to PDC. The generator configures the ports without starting traffic.

In src/user.h, use bf_uart1_tx_start(data, count) and bf_uart1_rx_start(buffer, count) for UART1. Substitute uart2 or uart3 for the other ports. A start returns false for a null pointer, a count outside 1 to 65535 bytes or a busy direction. Keep buffers valid until the corresponding bf_uart1_tx_remaining() or bf_uart1_rx_remaining() reaches zero. Check bf_uart1_tx_idle() before switching a half-duplex transceiver back to receive. Plan for a timeout when the peer might send fewer bytes than requested. The helpers do not handle framing errors, retries or partial receive recovery.

The AVR timers and Uno32 SPI use their native peripheral hardware. General DMA controls are only offered where the selected framework exposes a supported route.

### Alternate routes on additional boards

Choose **Buses**, select a bus, choose its signals and click **Enable**. Use **System > Peripherals / DMA** to choose DMA resources after enabling the corresponding buses. Validate with F4 before exporting. Export a **Report** and check the board revision before connecting hardware.

| Target | Available routes |
| --- | --- |
| Nucleo F072RB and L476RG | SPI1 MOSI D11 or D4, MISO D12 or D5, SCK D13 or D3. I2C1 SDA D14, SCL D15 or D10. Check debug and shield wiring before using D3 to D5. |
| Nucleo G071RB | Same SPI1 options. I2C1 SDA D14 or D2, SCL D15 or D8. |
| Nucleo F767ZI and original H743ZI | Keep both signals on one controller. Use D14/D15 for I2C1 or D2/D4 for I2C4 in SDA/SCL order. Auto assign selects the second pair if either primary pin is occupied. |
| Feather nRF52840 Express | Route SPI, I2C and UART1 to exposed digital header pins. The Adafruit Arduino core defaults to SPIM3. Choosing SPIM2 adds SPI_32MHZ_INTERFACE=1 to platformio.ini. This switches the SPI EasyDMA peripheral instance for the project. Avoid reusing that instance in custom code. |
| NodeMCU ESP8266 | Software I2C can use IO4, IO5, IO12, IO13 or IO14. IO12 through IO14 overlap the SPI header. |
| Classic ESP32 Dev Module, ESP-IDF | Enable SPI2 DMA in Buses. Leave allocation automatic or select channel 1 or 2. Other ESP-IDF profiles use driver allocation. |

### Pico and Pico 2 bus DMA

Use channels 0 through 11 for SPI0, SPI1, UART0 and UART1. SPI needs both TX and RX. UART directions can operate separately. Disable loopback diagnostics before assigning UART DMA. **Resolve DMA conflicts** keeps the first owner of each fixed channel, starting with ADC, and moves duplicates to unused channels. Automatic ADC allocation runs after the generated bus reservations. Avoid claiming these channels in custom code.

Generated helpers are available in src/user.h. No bus traffic starts until your code calls a helper. Call bf_spi0_start(tx, rx, count) with separate uint8_t buffers for 8-bit words or uint16_t buffers for 16-bit words. Select and release chip select in your application. A false result means the request did not start. Wait for both DMA channels and the SPI peripheral to become idle before releasing chip select. Clear any stale receive data before starting.

For UART, call bf_uart0_tx_start(data, count) or bf_uart1_rx_start(data, count) with a byte buffer. These calls return immediately. Use dma_channel_is_busy with the generated constants such as BF_UART1_RX_DMA. Keep buffers valid through completion. A receive request waits for the full count. Use an application timeout if the peer can stop sending. Check uart_is_busy before switching a half-duplex transceiver back to receive.

### STM32Cube alternate functions and DMA

Open **Buses**, select a peripheral, choose the signal pins and press **Enable**. Auto assign preserves existing assignments. Hover over pins to see alternate functions. STM32Cube reports list the active signal and alternate function. The Blue Pill and Black Pill Arduino profiles use their board defaults.

| Signal | Blue Pill STM32F103C8 | Black Pill STM32F401CC |
| --- | --- | --- |
| USART1 TX and RX | PA9 and PA10 or PB6 and PB7 as a pair | AF7 TX PA9 or PB6, RX PA10 or PB7 |
| I2C1 SDA and SCL | PB7 and PB6 or PB9 and PB8 as a pair | AF4 SDA PB7 or PB9, SCL PB6 or PB8 |
| SPI1 MOSI, MISO and SCK | PA7, PA6 and PA5 | AF5 PA7 or PB5, PA6 and PA5 |

Debug pins PB3 and PB4 remain reserved. If PB6 and PB7 are needed by USART1, move I2C1 to PB9 and PB8. The F103 pair selector changes both pins together. With the F401 you can select the two signals independently. Use **System > Peripherals / DMA** for 7-bit or 10-bit I2C addressing. Duty cycle 16:9 requires fast mode above 100 kHz. Use external pull-ups.

Enable ADC DMA in System or USART1 circular RX in Buses first. Select additional transfers in **Peripherals / DMA**. On the F401 choose **Resolve DMA conflicts** to change the fewest stream assignments while preserving enabled transfers. Check the selections and click **Apply**. F4 validates the project. Export a report for the final DMA allocation.

| Transfer | F103 DMA1 channel | F401 controller, stream and channel |
| --- | --- | --- |
| ADC1 | 1 | DMA2 stream 0 or 4, channel 0 |
| SPI1 RX | 2 | DMA2 stream 0 or 2, channel 3 |
| SPI1 TX | 3 | DMA2 stream 3 or 5, channel 3 |
| USART1 TX | 4 | DMA2 stream 7, channel 4 |
| USART1 RX | 5 | DMA2 stream 2 or 5, channel 4 |
| I2C1 TX | 6 | DMA1 stream 6 or 7, channel 1 |
| I2C1 RX | 7 | DMA1 stream 0 or 5, channel 1 |

The generated code initializes DMA, links HAL handles and installs interrupt handlers. ADC and UART RX start automatically when enabled. Start other transfers from src/user.h using HAL_SPI_TransmitReceive_DMA, HAL_UART_Transmit_DMA or the HAL I2C master DMA calls with bf_spi, bf_uart or bf_i2c. Keep buffers alive until completion. SPI master RX requires TX for clock generation. For 16-bit SPI use halfword-aligned buffers and count words. Manage the chip-select line in your application.

Routing references include the [F103 device data](https://github.com/embassy-rs/stm32-data-generated/blob/main/data/chips/STM32F103C8.json) and [F401 device data](https://github.com/embassy-rs/stm32-data-generated/blob/main/data/chips/STM32F401CC.json).

### Pico and Pico 2 flow control

Choose both RTS and CTS in Buses or leave both blank. UART0 RTS supports GP3, GP15 or GP19 and CTS supports GP2, GP14 or GP18. UART1 RTS supports GP7, GP11 or GP27 and CTS supports GP6, GP10, GP22 or GP26. Connect RTS to the peer's CTS and CTS to the peer's RTS. GPIO assignments and other buses must leave those pins free. The diagnostic loopback test skips UARTs using flow control.

### Advanced STM32Cube settings

Open **System > Advanced** on the F103 or F401. Auto preserves the original presets. Choose HSI or HSE for custom PLL settings. F103 uses HSI divided by two or an 8 MHz crystal. F401 uses 16 MHz HSI or a 25 MHz crystal. Check the actual crystal and bus frequencies before flashing. PLLQ does not guarantee a valid USB clock.

TIM1 drives PA8 and PB13 as a complementary pair. Set frequency to zero to disable it. Check the rounded dead time and duty with an oscilloscope and keep all power stages disconnected. The generator does not configure a hardware fault cutoff. The independent watchdog starts before user_setup and refreshes after user_loop. Its timing depends on the internal oscillator. Sleep waits for an interrupt and SysTick can wake the CPU.

## Component initialization

**Parts > Initialize driver on boot** is optional. Driver dependencies appear in `platformio.ini` and PlatformIO downloads them during build. Existing wiring templates stay passive by default. Use **Settings** on a saved part to change its driver, pins or address. Driver objects use zero-based names such as `bf_part_0`. Check the generated code after reordering parts.

| Template | Supported driver |
| --- | --- |
| OLED display | SSD1306, 128 x 64, 128 x 32 or 96 x 16 |
| I2C LCD | PCF8574 16 x 2 |
| SPI TFT display | ILI9341, native 240 x 320 |
| Touchscreen controller | XPT2046 |
| RFID | MFRC522 without external reset control |
| SD | Arduino SD on AVR or built-in SD on ESP |
| Servo | AVR Servo library. Attaching on boot can immediately move the motor. |

Driver libraries can change bus settings internally. Check shared buses, memory usage, power supplies, GPIO voltage and the startup effects of any connected devices. The combined driver example was compiled for Mega 2560. Verify each actual module before running. Generic LEDs, buttons, relays, buzzers, sensors and motor-driver templates use the configured pin initialization.

## Peripherals and DMA routing

Choose the board and framework, then open **System > Peripherals / DMA**. Apply the settings and press F4 to check conflicts. Changing frameworks clears these settings. Make a backup before wiring and check the module schematic, boot straps and power supply.

| Target | Generated behavior |
| --- | --- |
| ESP32 Dev Module / ESP-IDF | LAN8720 Ethernet starts RMII with DHCP and PHY address 0 or 1. Provide external reset and a 50 MHz reference on IO0 after strap sampling. MDIO uses IO18 and MDC uses IO23. TXD0, TXD1 and TX_EN use IO19, IO22 and IO21. RXD0, RXD1 and CRS_DV use IO25, IO26 and IO27. |
| ESP32 Dev Module / ESP-IDF | One-bit SDIO uses slot 1 with CLK, CMD and D0 on IO14, IO15 and IO2. Check external pull-ups and IO2/IO15 boot levels. Inspect bf_sdio_status before using bf_cccr_revision. Startup probes function zero on an attached SDIO device. Storage mounting and function-specific drivers are separate tasks. |
| ESP32-S2 Saola and ESP32-S3 DevKitC / ESP-IDF | USB host uses IO19 (D-) and IO20 (D+). Flash through the USB-to-UART bridge. Use a suitable host adapter with current-limited 5 V VBUS and backfeed protection. The event task enumerates devices. Call bf_usb_addresses with a byte array and its capacity. Device classes require their own drivers. |
| Pico / Pico SDK | Hardware RTC accepts a UTC seed such as 2026-12-23T09:30:00. A cold start restores the compiled date and time. Read it with bf_rtc_read and a datetime_t pointer. There is no automatic time synchronization. |
| Pico and Pico 2 / Pico SDK | Enable ADC DMA first. Choose automatic allocation or reserve a channel from 0 through 11. Avoid claiming the same channel in custom code. |
| Black Pill F401CC / STM32Cube | Enable the transfer first. DMA2 supports ADC1 on stream 0 or 4, channel 0, and USART1 RX on stream 2 or 5, channel 4. The generated receive interrupt follows the selected stream. |

### New Arduino options

These options appear in **System > Peripherals / DMA** for the specified board. Check F4 validation after changing the selection. Generated helpers are available from src/user.h.

| Board | Operation |
| --- | --- |
| Uno R4 Minima | RTC uses a UTC seed if the clock is stopped. Check bf_rtc_ready and call bf_rtc_read with an RTCTime reference. CAN starts at 125, 250 or 500 kbit/s. Check bf_can_ready before using CAN. D4 TX and D5 RX connect to an external CAN transceiver. Verify voltage and termination before connecting the bus. |
| Arduino Due | RTC sets date and 24-hour time from the saved UTC seed each time setup runs. Pass three uint8_t variables by reference to bf_rtc_read for hour, minute and second. |
| Nucleo F072RB, F767ZI, G071RB, H743ZI and L476RG | HardwareTimer uses TIM6 at 1, 10, 100 or 1000 Hz. The interrupt increments bf_ticks. Avoid using TIM6 in other libraries. |
| NodeMCU ESP8266 | Ticker increments bf_ticks at 1, 10 or 100 Hz. Scheduling depends on SDK load. |
| chipKIT Uno32 | The main loop polls the MIPS core count register, accumulating bf_ticks at 1, 10, 100 or 1000 Hz. Poll at least once per counter wrap, about 107 seconds at 80 MHz. |
| Leonardo, Micro and Feather nRF52840 Express | Watchdog periods of 2, 4 or 8 seconds. Setup enables the watchdog before user_setup. Each pass through loop feeds it. Long blocking operations can trigger resets. Check bootloader recovery before flashing. The Nordic configuration pauses during CPU sleep. |

### Reading package diagrams

**Package** shows the signal aliases used by the generator. Zoom or hover to identify a pad. A PDF export includes the header view and package drawing. Dimensions are schematic. Use the manufacturer's drawing for PCB design. Grounds under the package or at module corners may be listed in the source note instead of drawn individually.

- [ATmega32U4 figure 1-1](https://www.microchip.com/content/dam/mchp/documents/OTH/ProductDocuments/DataSheets/Atmel-7766-8-bit-AVR-ATmega16U4-32U4_Datasheet.pdf) covers Leonardo and Micro. Pro Mini uses the 32-pin ATmega328P.
- [RA4M1 figure 1.5](https://www.renesas.com/en/document/mah/renesas-ra4m1-group-users-manual-hardware) and the Arduino Minima variant define the Uno R4 pad aliases.
- [SAM3X table 4-3](https://www.microchip.com/content/dam/mchp/documents/OTH/ProductDocuments/DataSheets/Atmel-11057-32-bit-Cortex-M3-Microcontroller-SAM3X-SAM3A_Datasheet.pdf) covers the Due. D4 and D10 each connect to two MCU pads. Do not drive the paired pads independently.
- The Uno32 uses [Microchip PIC32MX DFP 1.7.380](https://packs.download.microchip.com/Microchip.PIC32MX_DFP.1.7.380.atpack) and the chipKIT SPI jumper defaults.
- Nucleo pad positions follow the LQFP entries in [STM32 device data](https://github.com/embassy-rs/stm32-data-generated/tree/main/data/chips) and the STM32duino Arduino header variants. H743ZI uses the original ZI layout. ZI2 has different wiring.
- The Feather uses [Nordic aQFN73 table 1](https://docs.nordicsemi.com/r/bundle/ps_nrf52840/page/pin.html). Letters and numbers identify ball positions. The center die pad is VSS.
- Espressif drawings cover [S2](https://www.espressif.com/sites/default/files/documentation/esp32-s2-wroom_esp32-s2-wroom-i_datasheet_en.pdf), [C3](https://www.espressif.com/sites/default/files/documentation/esp32-c3-mini-1_datasheet_en.pdf), [C6](https://www.espressif.com/sites/default/files/documentation/esp32-c6-wroom-1_wroom-1u_datasheet_en.pdf) and [ESP8266EX](https://documentation.espressif.com/esp8266_hardware_design_guidelines_en.pdf). NodeMCU A0 includes board-level circuitry.

The **Package** view follows [RP2040 figure 3](https://datasheets.raspberrypi.com/rp2040/rp2040-datasheet.pdf) for QFN56 and [RP2350A figure 2](https://datasheets.raspberrypi.com/rp2350/rp2350-datasheet.pdf) for QFN60. The exposed center pad is ground. Use **Headers** for physical board wiring. GP23, GP24, GP25 and GP29 remain unavailable on these board profiles.

## Scope and verification

The 30 profiles expose selected routes. Full alternate-function matrices, arbitrary DMA routing and general boot configuration remain outside this release. Hardware operation, alternate revisions and third-party driver combinations need bench verification. A successful build only checks compilation and linking.

## Live test and BF1 serial protocol

For **ESP-IDF**, select the board and ESP-IDF framework, turn off sleep, then enable **Live test > Generate diagnostics**. Build and flash the project. Connect the board's UART0 USB-to-serial bridge at 115200 8N1. On boards with two USB connectors, use the one labeled UART. Native USB CDC and USB Serial/JTAG do not carry these commands. Close other serial programs, select the COM port and press **Handshake**. Keep UART0 dedicated to diagnostics. The project ID changes when you edit the configuration. Rebuild and flash again after changes.

Use READ for digital inputs, output pad levels and raw ADC readings. HIGH, LOW and TOGGLE affect push-pull outputs. PWM accepts 0–255 and HZ changes the shared LEDC timer for all configured PWM channels from 100 to 40000 Hz. SCAN probes 7-bit I²C addresses 8–119. UART checks an extra port with flow control disabled. CAN reads one pending TWAI frame when configured. Live changes are temporary. Review the **Report** and disconnect external loads before flashing. Keep user_loop short so the firmware can answer the heartbeat.

For Pico SDK projects, enable **Live test > Generate diagnostics**, disable sleep, flash with BOOTSEL, then select the new USB serial port after reboot. USB CDC leaves both hardware UARTs available. Test a UART with TX connected to RX and flow control disabled. SCAN uses I2C0. ADC DMA reads report the final sample of the last block. The handshake validates the project ID before enabling commands. This ID detects configuration mismatches and provides no authentication.

For Arduino projects, choose a profile with Arduino support. Reserve the default serial port, enable **Live test > Generate diagnostics**, build and explicitly flash the resulting project. Connect the correct serial interface at 115200 8N1. On STM32 this may require a separate UART adapter. Press **Handshake**. Outputs may change immediately when the firmware starts. Disconnect actuators before testing.

### Live memory checks

Generate and flash the diagnostic project for the selected board, connect at 115200 baud, then use **Live test > Handshake > Check memory**. Select **Every 3 s** to sample while connected. **Stop** ends polling. **Save CSV** includes rows with MEMORY in the pin column and the metric and unit in the mode column. Values in the CSV use bytes, including conversions from KiB. The last 10,000 numeric readings across pins and memory share the same buffer. The graph displays pin readings.

| Target | Reading and interpretation |
|---|---|
| ESP-IDF | Physical flash, initialized PSRAM, free internal byte-addressable heap and its largest free block. The profile check compares flash and initialized PSRAM with the chosen module. |
| Arduino ESP32 and ESP8266 | Reported flash and free heap. ESP32-S3 profiles with a memory suffix also check initialized PSRAM. |
| AVR and AVR USB Arduino | Build-target flash and SRAM, plus approximate gap between the current stack and heap. Excludes gaps within the heap. |
| STM32 and Nucleo Arduino | Allocated heap and the factory flash capacity register where the core exposes FLASHSIZE_BASE. |
| Nordic nRF52840 Arduino | Factory flash and RAM information plus allocated heap. |
| Arduino Due and Uno R4 | Allocated heap as reported by the C allocator. |
| PIC32 Uno32 Arduino | Approximate current stack margin above the linker stack limit. |
| Pico and Pico 2 SDK | Build-target flash size and allocated heap. |

These readings are snapshots. Stack margins can decrease during interrupts or nested calls. Allocated heap excludes static data and stack. Build capacities describe the selected target and cannot identify a different physical chip. No memory is erased or filled for this check. Native AVR C and STM32Cube projects have no BF1 handler. Use Arduino for live diagnostics on those boards.

Updated firmware announces `BF1 CAPS MEMORY` after the matching READY line. The command is `BF1 <id> MEMORY`. Older Arduino S3 builds from 1.19 with a memory suffix already understand this command. For other older firmware, regenerate and flash diagnostics if the button shows **Update diagnostics**.

### Monitoring and recording

After **Handshake**, select a pin and press **READ** for one sample or **Poll 2 Hz** for continuous reads. Enable **Cycle pins** alongside polling to read one configured input, output, ADC or touch pin per tick in rotation. Four readable pins give one reading per pin every two seconds. Select any of these pins to see its last 120 readings and range. The horizontal axis is sample order. Values are raw firmware readings.

**Save CSV** exports the last 10,000 readings across pins with host receipt time in Unix seconds, configuration ID, pin, mode and value. Save before a new handshake, loading another project or pressing **Clear**. **Stop** ends live commands and retains readings. The serial monitor stays open and outputs keep their firmware state. Stop is not an emergency power cutoff.

While connected, Bench Flasher repeats the BF1 handshake every three seconds. A different configuration ID or seven seconds without a matching READY disables live controls. Check the selected port and firmware before reconnecting.

### Protocol

Messages are ASCII with LF termination. The host sends `BF1 HELLO`. Firmware responds with `BF1 READY <id>`. The ID is the first 16 hexadecimal characters of SHA-256 over Python's sorted JSON configuration in project format 1, with both timestamps and all object IDs omitted. It identifies configuration compatibility only. Reconnects require another handshake.

Rebuild and flash diagnostics after migrating a 1.6 or 1.7 project. New configuration fields affect the compatibility ID.

After a match send `BF1 <id> <command>`. Valid examples for appropriately configured pins include `READ D2`, `HIGH D4`, `LOW D4`, `TOGGLE D4`, `PWM D5 128`, `SCAN` for I2C and `HZ 5000` for all ESP Arduino PWM channels. Replies include `BF1 D2=1`, `BF1 OK`, `BF1 ERROR`, `BF1 I2C=39` or `BF1 Hz=5000`. Wrong IDs are ignored. Poll reads the selected digital or ADC pin twice per second. Use the main serial monitor and graph for incoming data. For Arduino ESP targets, READ also handles touch inputs and CAN polls one listen-only frame. To check an extra UART, disconnect other peripherals and jumper its TX to RX. Use the UART button to send a single 0x55 byte and check for its echo. The command is `TEST UART1` for UART1.

## Adding a board

1. Register a Board in `mcu_devices.py` under its Target ID. Record the revision and references, ordered connectors, numbered package pads, memory, voltage, reserved pins, boot warnings, and supported functions and routes. Check both the schematic and the framework variant.
2. For new package geometries extend `mcu_view.layout`. For new families supply framework and platform mappings, safe clock presets in `mcu_clocks.py`, constraints in `mcu_model.py` and tested generator code in `mcu_codegen.py`. Check the upload transport in `bench_mcu.py` before enabling Flash.
3. Add package and known-pin assertions in `test_mcu.py`. Run `python -m unittest discover -s scripts`. Compile representative exports with `pio run` for every enabled framework. Verify real hardware separately, including boot, uploads, serial reconnects, pin levels, timers and peripheral traffic.
4. A new setting must keep old projects valid. Give it a default, leave it out of `mcu_project.identity` while it has that default, and add a step to `mcu_project.STEPS` if stored data has to change. Record builds with `python scripts/mcu_compat.py harvest <log folder>`.
5. Install `requirements-build.txt` in the packaging interpreter. ReportLab handles PDFs. Rebuild with `installer\build_installer.ps1` in PowerShell.
