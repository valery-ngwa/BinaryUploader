I want to extend my existing Benck Flasher application by adding a complete visual Microcontroller Pin and Peripheral Configuration module.

The objective is to provide a unified graphical environment where embedded systems developers can configure microcontroller pins, peripherals, communication interfaces, and system parameters, generate initialization code, and integrate the generated firmware with the existing flashing functionality.

Use STM32CubeMX and similar microcontroller configuration tools as functional references while maintaining Benck Flasher's own visual identity.

1. EXISTING PROJECT ANALYSIS

Before implementation:

- Analyse the entire existing project architecture.
- Identify the programming language, UI framework, design patterns, services, dependencies and navigation structure.
- Understand the existing device detection, serial communication, firmware management and flashing mechanisms.
- Reuse existing components and services wherever applicable.
- Follow the existing application theme, typography, colours and coding conventions.
- Preserve all existing functionality.
- Integrate the configurator as a native module within Benck Flasher.
- Avoid unnecessary architectural changes.

2. NEW CONFIGURATOR MODULE

Add a new navigation item called "MCU Configurator".

The module should contain the following sections:

- Device Selection
- Pin Configuration
- Peripheral Configuration
- Clock Configuration
- System Configuration
- Configuration Summary
- Code Generation
- Build and Flash

3. SUPPORTED MICROCONTROLLERS AND BOARDS

Design an extensible device database supporting both development boards and individual microcontroller chips.

ESP FAMILY

- ESP8266
- ESP32
- ESP32-S2
- ESP32-S3
- ESP32-C3
- ESP32-C6
- ESP32 DevKit variants
- NodeMCU variants

ARDUINO FAMILY

- Arduino Uno R3
- Arduino Uno R4
- Arduino Nano
- Arduino Mega 2560
- Arduino Leonardo
- Arduino Micro
- Arduino Due
- Arduino Pro Mini

STM32 FAMILY

- STM32F0
- STM32F1
- STM32F4
- STM32F7
- STM32G0
- STM32H7
- STM32L series
- Blue Pill
- Black Pill
- Nucleo boards

OTHER FAMILIES FOR FUTURE EXPANSION

- RP2040
- RP2350
- Raspberry Pi Pico
- AVR
- PIC
- Additional ARM-based microcontrollers

Implement complete working profiles initially for:

- ESP32 DevKitC V4 with ESP32-WROOM-32
- ESP32-S3-DevKitC-1 with a documented module variant
- Arduino Uno R3
- Arduino Mega 2560
- Arduino Nano Classic
- STM32F103C8T6 Blue Pill
- STM32F401CCU6 Black Pill

Verify each exact board revision, module variant and package against official documentation.

Provide a scalable architecture for adding additional devices without modifying the main UI.

Never fabricate pin capabilities or expose incomplete device profiles as fully supported.

4. DEVICE SELECTION

Provide a searchable device selection interface.

Allow filtering by:

- Manufacturer
- Microcontroller family
- Microcontroller model
- Development board
- Package type
- Number of pins
- Flash memory
- RAM
- CPU architecture
- Operating frequency
- Available peripherals
- Firmware framework

Display device information including:

- Device name
- Board revision
- MCU model
- CPU architecture
- Maximum clock frequency
- Flash memory
- RAM
- Operating voltage
- GPIO count
- ADC resolution
- Available communication interfaces
- Official datasheet link

Where supported, integrate automatic device detection using the existing Benck Flasher detection services.

Allow manual selection when automatic detection cannot identify the exact board variant.

5. INTERACTIVE VISUAL PINOUT

Create a professional interactive graphical representation of the selected board or microcontroller.

Provide two viewing modes:

- Development Board View
- Microcontroller Package View

The graphical representation should accurately reflect:

- Physical pin positions
- Header arrangement
- Pin numbering
- GPIO names
- Alternate functions
- Power pins
- Ground pins
- Reset pins
- Boot pins
- Reserved pins
- Debugging pins
- Pin 1 orientation

Support:

- Clickable pins
- Zoom in and zoom out
- Pan
- Fit to screen
- Rotation
- Pin search
- Hover tooltips
- Pin highlighting
- Peripheral filtering
- Custom pin labels
- Reset individual pins
- Reset all configurations
- Undo and redo

Use scalable vector graphics or the existing UI framework's native drawing capabilities.

Clicking a pin should display its available functions and configuration properties.

6. PIN COLOUR IDENTIFICATION

Use consistent colour coding throughout the configurator.

- Grey — Unconfigured
- Green — Digital output
- Blue — Digital input
- Orange — Analog input
- Purple — PWM
- Cyan — Communication interface
- Yellow — Warning or restricted pin
- Red — Configuration conflict
- Dark grey — Reserved or unavailable
- Distinct fixed colours for power and ground

Include a visible colour legend and accessible text or icon indicators.

Update colours immediately whenever configurations change.

7. GPIO CONFIGURATION

Allow users to configure supported pins with the following properties:

- Pin name
- Physical pin number
- GPIO number
- User-defined label
- Description
- Input
- Output
- Analog
- Alternate function
- Internal pull-up
- Internal pull-down
- Floating input
- Push-pull
- Open-drain
- Initial HIGH or LOW state
- Active HIGH or LOW
- Output speed
- Drive strength
- Interrupt enable
- Rising-edge interrupt
- Falling-edge interrupt
- Both-edge interrupt
- Level-triggered interrupt
- Debounce interval where implemented

Only display settings supported by the selected device and framework.

Allow custom labels such as:

- MOTOR_RELAY
- START_BUTTON
- STOP_BUTTON
- STATUS_LED
- BUZZER
- TEMPERATURE_SENSOR
- WATER_LEVEL_SENSOR
- DISPLAY_CS
- TOUCH_IRQ

Use these labels when generating firmware.

8. PERIPHERAL CONFIGURATION

Provide dedicated configuration panels for supported peripherals.

A. UART / USART

- Peripheral instance
- TX and RX pins
- Baud rate
- Data bits
- Stop bits
- Parity
- Hardware flow control
- RTS and CTS
- Receive and transmit buffers
- Interrupts
- DMA where supported

B. I2C

- Peripheral instance
- SDA pin
- SCL pin
- Controller or target mode
- Bus frequency
- Device address
- Addressing mode
- Pull-up configuration
- Multiple devices on the same bus

C. SPI

- Peripheral instance
- MOSI
- MISO
- SCK
- CS
- Controller or peripheral mode
- Clock frequency
- Clock polarity
- Clock phase
- SPI modes 0–3
- Bit order
- Data width
- Multiple chip-select devices
- DMA where supported

D. ADC

- ADC instance
- Channel
- Resolution
- Reference voltage
- Sampling time
- Attenuation
- Continuous conversion
- Single conversion
- Averaging
- Calibration
- DMA where supported

E. DAC

- DAC channel
- Resolution
- Initial output value
- Reference voltage
- Waveform settings where supported

F. PWM

- Output pin
- Timer
- Channel
- Frequency
- Duty cycle
- Resolution
- Polarity
- Dead time where supported

Display calculated actual frequency and resolution when hardware constraints affect the requested values.

G. TIMERS

- Timer instance
- Prescaler
- Counter period
- Counter mode
- Clock source
- Auto-reload
- Input capture
- Output compare
- Periodic interrupt
- Encoder mode

Provide automatic calculations for timer frequency, period, prescaler and reload values.

H. ADDITIONAL PERIPHERALS

Design the module to accommodate:

- CAN and TWAI
- I2S
- USB
- Ethernet
- SDIO
- Watchdog timers
- RTC
- DMA
- External interrupts
- Capacitive touch
- Additional supported hardware peripherals

9. CLOCK AND SYSTEM CONFIGURATION

Provide device-specific configuration options for:

- CPU frequency
- Internal oscillator
- External oscillator
- Crystal frequency
- PLL settings
- System clock
- Peripheral clocks
- Bus prescalers
- ADC clock
- Timer clock
- Watchdog
- Sleep modes
- Power management
- Debug interfaces
- Flash configuration
- PSRAM configuration
- Boot configuration

Where applicable, provide an interactive clock tree showing calculated clock frequencies.

Validate all clock configurations against the manufacturer's specifications.

10. AUTOMATIC PIN ASSIGNMENT

Implement an intelligent pin assignment engine.

For example, when the user enables I2C, the application should:

- Identify valid SDA and SCL combinations.
- Suggest available pins.
- Highlight compatible pins.
- Detect existing assignments.
- Avoid reserved resources.
- Allow manual reassignment.

Provide an "Auto Assign" button for individual peripherals and the complete configuration.

Respect fixed hardware mappings, alternate function restrictions, peripheral instances and shared hardware resources.

Allow users to lock manually assigned pins before automatic assignment.

11. REAL-TIME CONFIGURATION VALIDATION

Implement a central validation engine that detects:

- Duplicate pin assignments
- Unsupported pin functions
- Input-only pins configured as outputs
- Invalid ADC channels
- Invalid peripheral combinations
- Invalid alternate functions
- Shared timer conflicts
- PWM resource conflicts
- DMA conflicts
- Invalid clock frequencies
- Reserved pins
- Flash and PSRAM pin conflicts
- Boot-strapping pin restrictions
- USB and debugging pin conflicts
- Duplicate user-defined labels
- Invalid firmware identifiers
- Missing mandatory peripheral signals

Classify validation messages as:

- Error
- Warning
- Information

Provide clear explanations and suggested corrections.

Clicking a validation message should navigate to and highlight the affected pin or peripheral.

Block firmware generation when unresolved errors exist.

12. EXTERNAL COMPONENT CONFIGURATION

Allow users to associate external components with configured pins.

Initial component templates should include:

- LED
- Push button
- Relay
- Buzzer
- DC motor driver
- Servo motor
- Potentiometer
- Analog sensor
- Digital sensor
- I2C LCD
- OLED display
- SPI TFT display
- Touchscreen controller
- SD card module
- RFID module

Each component template should define:

- Required signals
- Optional signals
- Communication protocol
- Configurable parameters
- Compatible pin requirements
- Required firmware libraries
- Initialization code where supported

For displays and touchscreens, allow configuration of:

- Display controller
- Screen resolution
- Screen rotation
- SPI frequency
- CS
- DC
- RESET
- Backlight
- Touch controller
- Touch CS
- Touch IRQ
- I2C address

Support shared communication buses with independent chip-select assignments where applicable.

13. CONFIGURATION PROJECT MANAGEMENT

Allow users to:

- Create a configuration project
- Open an existing project
- Save
- Save As
- Duplicate
- Rename
- Import
- Export
- Reset
- Access recent projects

Store projects in a structured, versioned JSON format.

Each project should contain:

- Project name
- Device family
- Board model
- Board revision
- MCU model
- Firmware framework
- Pin assignments
- Peripheral settings
- Clock settings
- Component assignments
- Custom labels
- Code generation settings
- Creation and modification dates

Provide schema validation and backward compatibility for saved configurations.

14. FIRMWARE CODE GENERATION

Implement a modular firmware generation engine.

Support the following frameworks as their device-specific generators become available:

- Arduino framework
- ESP-IDF
- STM32 HAL
- STM32 LL
- PlatformIO
- Native AVR C
- Raspberry Pi Pico SDK

Treat PlatformIO as a project and build environment with a selectable underlying framework.

Allow users to generate:

- Pin definitions
- GPIO initialization
- Peripheral initialization
- Clock configuration
- Interrupt handlers
- Timer configuration
- Component initialization
- Starter application code
- Required library dependencies
- Build configuration files

Provide a live code preview with:

- Syntax highlighting
- Copy code
- Export code
- Regenerate code
- File selection
- Search
- Line numbers

Allow exporting either individual configuration files or complete compilable projects.

For example, an Arduino project could contain:

ProjectName/
    ProjectName.ino
    pins.h
    gpio_config.h
    gpio_config.cpp
    peripherals.h
    peripherals.cpp
    config.json
    README.md

Generated code must use valid APIs for the selected framework version.

Preserve user-written code during regeneration through clearly defined generated files or protected user-code regions.

15. BUILD AND FLASH INTEGRATION

Integrate the configurator with the existing Benck Flasher functionality.

Provide the following actions:

- Validate Configuration
- Generate Code
- Export Project
- Compile
- Build and Flash
- Open Serial Monitor

Reuse existing flashing services, COM port selection, device detection, logging and progress indicators.

Integrate compatible toolchains where required:

- Arduino CLI
- PlatformIO Core
- ESP-IDF tools
- STM32 command-line tools
- ARM GCC
- AVR GCC

Detect installed toolchains and their versions.

Provide a toolchain configuration page where users can specify installation paths.

Support asynchronous compilation and flashing with:

- Progress indicators
- Build logs
- Error messages
- Cancellation
- Firmware size information
- Flash memory usage
- RAM usage where available

Verify that generated firmware matches the selected target before flashing.

Require an explicit user action to start flashing.

16. LIVE HARDWARE CONFIGURATION AND TESTING

Implement an optional Live Testing mode using compatible device-side firmware and the existing serial communication infrastructure.

Provide support for:

- Reading digital inputs
- Setting digital outputs HIGH or LOW
- Toggling outputs
- Reading analog values
- Adjusting PWM duty cycle
- Adjusting PWM frequency
- Monitoring GPIO states
- Scanning I2C devices
- Testing UART communication
- Monitoring sensor values
- Viewing real-time graphs
- Sending and receiving serial data

Create a documented, versioned communication protocol between Benck Flasher and the compatible device firmware.

Detect firmware compatibility before enabling live controls.

Provide a compatible diagnostic firmware project for each supported live-testing target.

Clearly distinguish offline configuration, firmware generation and live hardware operation.

Never assume arbitrary existing firmware supports live reconfiguration.

17. USER INTERFACE LAYOUT

Create a professional embedded engineering interface consistent with the existing Benck Flasher design.

TOP TOOLBAR

- New
- Open
- Save
- Device selector
- Framework selector
- Validate
- Generate
- Build
- Flash

LEFT PANEL

- Device information
- GPIO
- Analog
- Communication
- Timers
- Connectivity
- System
- Clocks
- Components

CENTRE PANEL

- Interactive board or MCU pinout
- Zoom controls
- Pin search
- Pin colour legend
- Board/package view selector

RIGHT PANEL

- Selected pin properties
- Peripheral settings
- Available functions
- Custom labels
- Context-sensitive configuration controls
- Help and technical information

BOTTOM PANEL

- Validation errors
- Warnings
- Configuration summary
- Generated code preview
- Build output
- Serial monitor

Support resizable and collapsible panels, existing light and dark themes, keyboard navigation and high-DPI displays.

18. CONFIGURATION REPORTS

Allow users to export configuration documentation in:

- PDF
- CSV
- JSON
- Markdown

Include:

- Project information
- Device specifications
- Graphical pinout
- Pin assignment table
- Peripheral assignments
- Clock settings
- Component connections
- Configuration warnings

The pin assignment table should include:

Physical Pin | GPIO | Custom Label | Function | Mode | Pull | Initial State | Peripheral | Description

Provide printable pinout diagrams suitable for hardware assembly, PCB design, troubleshooting and maintenance.

19. SOFTWARE ARCHITECTURE

Follow the architecture already established in Benck Flasher.

Keep the following responsibilities logically separated:

- Device database
- Board profiles
- MCU profiles
- Pin definitions
- Peripheral definitions
- Pin assignment engine
- Configuration validation
- Clock calculations
- Component templates
- Configuration persistence
- Code generation
- Toolchain management
- Build services
- Flash integration
- Live hardware communication
- Report generation

Use interfaces and dependency injection where consistent with the existing project.

Avoid hardcoding board-specific logic inside UI components.

Use structured device definitions with reusable family-level capabilities and board-specific overrides.

Use official manufacturer datasheets, reference manuals, board schematics, framework definitions and documented machine-readable device descriptions as authoritative sources.

Record the source and revision of each device profile.

20. IMPLEMENTATION PHASES

Implement the feature incrementally in the following order.

PHASE 1 — Foundation

- Analyse existing application
- Add MCU Configurator navigation
- Implement device profile architecture
- Implement device selection
- Implement interactive pinout
- Implement GPIO configuration
- Implement project saving and loading

PHASE 2 — Peripheral Configuration

- UART
- I2C
- SPI
- ADC
- PWM
- Timers
- Interrupts
- Automatic pin assignment
- Conflict detection

PHASE 3 — Code Generation

- Arduino framework
- ESP32 Arduino framework
- ESP-IDF
- STM32 HAL
- Code preview
- Project export

PHASE 4 — Build and Flash

- Toolchain detection
- Compilation
- Existing flashing integration
- Build logs
- Resource usage

PHASE 5 — Advanced Features

- Clock tree
- DMA
- Additional peripherals
- External component templates
- Configuration documentation
- Live hardware testing

21. IMPLEMENTATION REQUIREMENTS

- Work directly within the existing repository.
- Produce functional, maintainable production-quality code.
- Complete each phase with working functionality before advancing.
- Continue through the phases autonomously wherever technically possible.
- Do not stop after producing an implementation plan.
- Never fabricate live hardware responses or ship placeholder controls. Explicit offline simulation is permitted in a labelled, isolated workspace. Keep test fixtures and predictions separate from physical evidence.
- Keep unsupported features disabled or hidden until implemented.
- Use accurate device-specific hardware information.
- Preserve existing application functionality and user settings.
- Avoid unrelated refactoring.
- Handle exceptions and invalid configurations gracefully.
- Keep the application responsive during lengthy operations.
- Add appropriate automated tests for configuration validation, pin mapping, project persistence and code generation.
- Build the application after each major phase.
- Fix compilation errors and regressions introduced by the implementation.
- Compile representative generated firmware for supported targets wherever toolchains are available.
- Report any functionality requiring physical hardware verification.

At completion, provide a summary of:

- Features implemented
- Files added and modified
- Supported boards
- Supported frameworks
- Dependencies introduced
- Tests performed
- Outstanding hardware verification
- Instructions for adding additional microcontrollers and development boards

22. EXTENDED CONFIGURATOR ROADMAP — PLANNED WORK

Audit phases 1–5 in Phase 5A before starting Phase 6. Phases 6–16 deliver the main configuration, development and inspection workflow. Phases 17–24 extend that workflow independently. Apply the Phase 25 quality checks throughout development and repeat them for release. These are planned milestones, not a statement of current support.

The intended workflow is to configure hardware and behaviour visually, export a buildable project, edit application code in Visual Studio Code, then reopen the folder in Bench Flasher to inspect and safely revise the configuration.

FOUNDATION FOR ALL NEW PHASES

- Design for project import and protected regeneration from phase 6 onward. Keep a versioned configuration model separate from generated source. Retain compatibility with existing config.json projects and generated file manifests.
- Give pins, components, events and actions stable references. Track the selected board, framework, build environment, units, defaults, source locations and user overrides.
- Define capabilities per device, package and framework. Explain unavailable options, resource conflicts and valid alternatives. Distinguish native hardware features from software emulation and external components.
- Keep generated files separate from user-owned files. Never silently overwrite hand-written code. Opening or scanning an existing folder must be read-only and must not execute project scripts, install dependencies or flash hardware.

PHASE 5A — ARCHITECTURE, COMPATIBILITY AND RECOVERY

Priority — Essential before Phase 6

5A.1. Audit the existing implementation

- Map each requirement from Phases 1–5 to an existing module, supported target, test and known limitation. Mark each as verified, partial, missing or awaiting evidence. Record baseline results before changing behaviour.
- Inventory current project formats, board profiles, framework generators, diagnostic IDs, serial port ownership, build commands, installer dependencies and user preferences. Reuse existing services and introduce adapters incrementally.
- Publish a searchable compatibility matrix keyed by board ID, module variant, package, framework and toolchain version. Give pin mapping, peripherals, generation, compilation, flashing, OTA, diagnostics, simulation and physical verification separate columns. Show limitations and the evidence date for each result.

5A.2. Shared project model

- Give every logical signal, component, variable, event, function, action and rule a stable ID independent of its label, physical pin or source line. Preserve IDs through renames and remapping. Allocate new IDs when duplicating objects and rewrite references within the copy.
- Use one versioned configuration and capability model for editing, validation, reports, generation, simulation and live inspection. Keep runtime samples and editor layout separate from firmware inputs. Preserve diagnostic identity for unchanged legacy configurations.
- Centralize allocation of pins, alternate functions, timers, clocks, DMA, interrupt lines, memory and peripheral instances. Return accepted routes, rejected alternatives and affected consumers. Apply a related set of changes as one undoable operation.
- Define shared timing, unit conversion, rounding and event ordering rules before producing firmware or simulation code. Use the same reference scenarios to compare both implementations.

5A.3. Legacy compatibility and protected writes

| Existing item | Required transition |
|---|---|
| Schema 1 config.json | Open read-only first. Validate and migrate a copy through explicit schema steps. Preserve defaults, unknown fields and original bytes. Offer inspection only when newer data cannot be interpreted safely. |
| .bench-generated.json | Compare recorded hashes with current files. Mark changed or unrecognised content for review. Never grant ownership solely from a manifest or directory name. |
| src/user.h | Retain the original file and callback signatures. Offer an adapter or integration guide for new hooks. Never create duplicate handlers or entry points. |
| Phase 13 .benchflasher/ layout | Write the new format only after a reviewed upgrade or separate export. If both layouts exist and disagree, require selection of the authoritative revision before continuing. |

Bring the minimum Phase 12 safeguards forward. Before any in-place regeneration, verify ownership, preview changes, stage output, back up affected files, detect stale inputs and verify rollback. Until those checks are available, allow new-folder export only for the new workflow. Phase 12 adds full three-way comparison and selective reconciliation.

5A.4. Recovery and background work

- Save recoverable drafts after edits in private application storage, outside the linked source tree. Exclude secrets and live values. On restart compare the draft with the last saved project and offer Recover as copy, Compare or Discard. Never overwrite newer disk changes.
- Coordinate writes by canonical project root across windows and processes. Allow read-only access while another writer is active. Detect abandoned locks before recovery and recheck files changed by external editors.
- Run scans, builds, dependency operations and simulations outside the UI thread. Show progress, cancellation state and actionable errors. Associate results with the initiating target and revision. Discard stale results after a project switch. Never report cancellation as successful completion.

Exit checks

1. Open representative legacy projects, including edited callbacks, and demonstrate an unchanged read-only round trip. Upgrade a copy, build it and compare behaviour with the baseline.
2. Interrupt a save, recover an unsaved draft and simulate competing edits from two windows. Verify no silent overwrite and no change to the original on cancellation.
3. Rename and move a signal with dependent rules. Verify stable references, consistent resource conflicts across views and complete undo.
4. Cancel a large scan and switch projects during a build. Verify the interface remains usable and late results never populate the new project.
5. Publish the compatibility matrix and unresolved gaps. Require evidence for each claimed capability before enabling it.

WORKSPACE AND NAVIGATION — SHARED DESIGN

Introduce configurable workspaces gradually. Preserve the collapsible icon sidebar, existing shortcuts, separate tool windows and familiar navigation until equivalent destinations are available. Keep Code directly accessible even when panes are hidden. The following grouping is the proposed destination map.

| Workspace | Destinations |
|---|---|
| Projects | Project Manager, Recent Projects, Import Project, Templates, History |
| Hardware | Device and Board, Pin Configuration, Peripherals, Clocks and Power, Components, Wiring Diagram |
| Logic | Variables, Functions, Events and Actions, State Machines, Task Scheduler |
| Development | Code, Libraries, Build, Debug, Simulation |
| Programming | Flash Firmware, OTA, Batch Programming |
| Monitoring | Serial Monitor, Live Inspection, Graphs, Diagnostics |
| Tools | Programming Tools, Controllers and OTA Packages, Board Manager, Component Manager, PowerShell, Settings |

- Support resizable, collapsible and detachable panels, named layouts and Reset layout. Restore windows on a visible display after monitor removal or scaling changes.
- Add global search, a keyboard command palette, searchable settings, shortcut help and contextual guidance. Search results should reveal the relevant panel and selection.
- Provide light and dark themes and beginner and advanced views of the same configuration. Switching views must preserve advanced values and expose validation errors in hidden sections.
- Verify keyboard-only access, visible focus, readable scaling and status indicators that do not rely on colour alone. Test that existing projects, shortcuts and layout preferences survive upgrades.

ADDITIONS TO PHASES 6–16

These requirements extend the detailed sections below. Introduce the minimum shared interfaces when first needed. Later phases add dedicated editors and advanced capabilities.

| Phase | Additional scope | Acceptance example |
|---|---|---|
| 6 | Rotary encoders, matrix keypads, pulse counters and selectable input filters | Replay direction reversals, contact bounce, simultaneous keys, ambiguous key combinations and counter rollover. |
| 7 | Servo pulse limits, buzzer tones, complementary PWM, dead time and supported touch gestures | Reject incompatible shared timers and unsupported complementary outputs. Measure actual timing on a qualified bench. |
| 8 | Typed variables, reusable function calls, expressions and visual rule debugging | Follow a call and inspect its arguments, branch and result. Reject invalid units and unbounded recursion. |
| 9 | Calibration, fault handling, scheduled work and protocol bindings | Inject a sensor timeout and verify configured recovery, task timing and fault reporting. |
| 10 | Component creation wizard, driver interface and compatibility report | Reopen a custom profile on another board and explain missing resources before installation. |
| 11 | Import Coverage Report and dependency diagram | Group confirmed, inferred, conflicting, unresolved and unknown findings by target. List skipped files, unsupported constructs and manual review items. Never imply complete recovery from arbitrary C/C++. |
| 12 | Cross-process project locks, autosave recovery and competing edits | Interrupt a write while another editor changes a file. Preserve both versions for review. |
| 13 | Development, testing, diagnostic and production build profiles | Compare flags, libraries, logging, diagnostic permissions, artifact names and sizes. Reject unintended test hooks in production. |
| 14 | Optional VS Code extension, bidirectional navigation and debugger handoff | Resolve source to the matching configuration ID and back. Keep basic navigation functional without the extension. |
| 15 | Project branches, custom board revisions and firmware compatibility history | Branch a snapshot, migrate the copy and verify independent baselines, artifacts and source links. |
| 16 | Fault injection, automated scenario suites and simulated component models | Replay missing devices, delayed replies and invalid readings offline. Mark unmodeled effects inconclusive and verify zero hardware access. |

PHASE 6 — GPIO AND BUTTON BEHAVIOUR

- Extend pin settings with electrical mode, pull, active level, initial state, interrupt edge, debounce method and custom label. Support momentary, toggle and latching controls.
- Configure press, release, single, double and triple click, long press, very long press, hold and repeat. Expose debounce, multi-click window, hold thresholds and repeat interval in milliseconds.
- Specify event precedence. Allow an immediate press callback separately from a confirmed single click. Prevent a long hold from unintentionally firing a short click or multiple destructive actions.
- Generate non-blocking handlers and editable callbacks. Test bounce, active-low inputs, timing boundaries, simultaneous buttons and timer rollover.

PHASE 6 DESIGN NOTES — PROPOSED BEHAVIOUR

User workflow

1. Select an input on the pinout. Under GPIO, choose Plain input, Momentary button, Toggle on press or Latching switch. Plain input remains the default.
2. Choose the active electrical level and pull independently. Show a wiring hint and the effective pressed level. Offer internal bias only where the selected pin supports it.
3. Expand Timing to edit the values below. Show a timeline of the events that will fire for a sample press. The preview uses the same timing rules as generated firmware.
4. Enable the callbacks needed for this pin. Show a concise summary such as “D2 • active low • 30 ms debounce • single, double and long press”. Display any conflicts before export.
5. Apply the configuration, review generated files and export. Open the callback file in an editor. Phase 6 supplies the events and editable hooks. Phase 8 adds visual action bindings.

Suggested starting values, editable per input

| Setting | Initial value | Meaning |
|---|---|---|
| Debounce | 30 ms | Raw electrical level must remain unchanged for this duration on both edges. Zero disables software filtering. |
| Click window | 350 ms | Maximum interval from a debounced release to the next debounced press. |
| Long press | 1,000 ms | Minimum continuous pressed duration for a long gesture. |
| Very long press | 5,000 ms | Optional second threshold. Must exceed the long threshold when both are enabled. |
| Repeat interval | 250 ms | Optional repeat after the hold threshold. Disabled by default. |
| Startup | Wait for release | An input held during reset cannot trigger an action until released and pressed again. |

Event definitions and precedence

- Track each pin independently. Use a monotonic millisecond clock and unsigned elapsed-time comparisons that remain correct across counter rollover. Reject negative or overflowing durations and zero repeat intervals. Explain the effect of blocking code on polling accuracy.
- Emit Press and Release on accepted edges. These are immediate notifications. Single, Double and Triple are mutually exclusive confirmed gestures. Explain that binding both Press and Single can invoke two callbacks for one physical press.
- Start a click sequence on a short release. If only Single is enabled, confirm on release. Otherwise wait for the window to close or the highest configured click count to be reached. An additional press exactly at the window boundary belongs to a new sequence. Ignore a count with no matching callback.
- Measure holds from the debounced press. A release exactly at a hold threshold qualifies for the hold. A hold cancels any pending clicks in the same sequence. Never emit a short click for that hold.
- With only Long enabled, fire once at its threshold. With both Long and Very long enabled, defer Long until release and fire Very long once at its threshold instead. Show this delay in the preview. A separate repeat stream may start at the hold threshold when explicitly enabled. Stop repeats on release and skip missed repeats after a delayed poll.
- Toggle on press maintains one logical state per pin. In this mode each debounced press changes the state once. Latching switch mode reports stable on/off transitions and samples its initial state without emitting a synthetic change. Hide click and hold settings for these two modes.
- Interrupts may capture edges. Run gesture recognition and callbacks outside the interrupt handler. Keep the existing interrupt filter independent of button timing and avoid applying the same debounce interval twice. Do not allocate memory per event or block the main loop with delays.

Configuration and export contract

- Add optional, versioned button settings to each input. Existing inputs without these settings retain their current behaviour. Preserve the existing diagnostic configuration ID when no button settings are present.
- Use stable pin identifiers for event routing. A label rename must preserve callback bindings. Show the impact of a pin reassignment, reset, migration or change to output mode before discarding any bindings. Include timing and callback changes in undo, redo, save, reopen and reports.
- Generate a small shared event dispatcher and one state record per configured input. Pass the stable input ID, event type, elapsed time and logical state to the callback. Keep user routines in the existing protected src/user.h or a dedicated user-owned callback file. Never inject edits into an existing user file without review.
- Exporting over a modified generated file must retain the current conflict protection. If a user file predates the button API, provide a separate integration example and a clear diagnostic for missing hooks. Test removing the last button as well as adding the first.

Framework integration targets

| Framework | Timing and input source | Verification |
|---|---|---|
| Arduino | millis and digitalRead | Start with Uno and ESP32-S3 N16R8. Include an active-high example and a pull-up active-low example. |
| ESP-IDF | Monotonic ESP timer and GPIO level | Verify task scheduling, watchdog servicing and diagnostic responsiveness. |
| Pico SDK | SDK monotonic clock and GPIO read | Test Pico and Pico 2 with USB diagnostics enabled. |
| STM32Cube | HAL tick and HAL or LL GPIO reads | Verify both GPIO backends and any low-power tick restrictions. |
| Native AVR C | Validated timebase for the selected clock and timer configuration | Prevent resource conflicts with PWM, compare outputs and existing Timer1 use. Disable this feature with an explanation when no suitable timebase is available. |

Phase 6 acceptance matrix

Use deterministic input traces with the proposed defaults. Times refer to accepted edges unless the test explicitly uses raw samples. Simulated traces must run without a serial port.

| Input trace | Expected result |
|---|---|
| Raw input bounces for 20 ms, then stays pressed | One accepted press after 30 ms of stability. |
| Input held through reset for six seconds | No gesture until a new press after release. |
| Short release at 100 ms, no further activity, multi-click enabled | One Single at 450 ms or the first poll thereafter. |
| Three short clicks with gaps below 350 ms and Triple enabled | One Triple, no Single or Double. |
| Next press exactly 350 ms after release | Previous sequence closes before the new press. |
| Release at 999, 1,000, 4,999 and 5,000 ms in separate runs with both hold thresholds enabled | Short, Long, Long and Very long respectively. Each run produces one confirmed gesture. |
| Short click followed within the window by a six-second hold | Very long only. No pending click or Long callback. |
| Two buttons pressed concurrently across clock rollover | Independent event streams with correct elapsed times. |
| Repeating hold interrupted by a delayed poll | No burst of queued repeats. No repeat after release. |
| Save, rename, export, edit callbacks, regenerate and reopen | Timings and bindings survive. User edits are byte-for-byte unchanged. |
| Existing plain-input project opened and exported without edits | No button runtime, new timer dependency or diagnostic ID change. |

PHASE 7 — ADVANCED PWM AND CAPACITIVE TOUCH

- Add a waveform preview with requested and achievable frequency, resolution and duty cycle. Support percent and raw counts, minimum and maximum duty, polarity, timer and channel allocation, phase, alignment, dead time, complementary outputs, fades and soft start where available.
- Warn when changing a shared timer affects other channels. Validate ranges and show rounding before export. Include LED, RGB/RGBW, dimming, breathing, fan, motor, servo and buzzer presets.
- Add native touch and external touch-controller profiles such as MPR121. Configure calibration, baseline drift, sensitivity, hysteresis, filtering, press and release thresholds, gestures, sliders, hold and wake-up. Graph raw values and thresholds on compatible diagnostic firmware.

PHASE 7 DESIGN NOTES — PROPOSED BEHAVIOUR

7A. Advanced PWM editor

1. Select a PWM-capable pin and choose a preset or Custom. Show the selected board, framework, output pin and assigned timer and channel. Keep common settings visible and put timer details under Advanced.
2. Enter frequency or period. Choose a duty unit from percent, raw counts or pulse width. The last edited unit determines what stays fixed when the frequency changes. In servo mode preserve pulse width. If preserving it becomes impossible, explain why and block Apply.
3. Show requested and achievable values side by side. Include frequency error, period, resolution, active time, inactive time and duty step. Draw the achievable waveform over two periods with a time axis. Label it as a calculated preview. Distinguish active time from electrical HIGH time for inverted signals.
4. Show every pin affected by a shared timer change. Offer to keep the current timer, move to a compatible free timer or apply to the whole group. Preview the effect on each output and commit the group as one undoable edit. Respect locked assignments.
5. Apply to the offline configuration, test temporarily on compatible firmware or export. These are separate user actions. Never drive a pin by opening the editor, previewing a waveform or changing a preset.

| Setting | Proposed behaviour |
|---|---|
| Timer and channel | Auto by default. Allow manual selection and locking where the framework exposes the resource. |
| Frequency and resolution | Offer priorities for closest frequency or highest resolution within a user tolerance. Display the clock source, divider, period counts and effective duty steps. |
| Duty and limits | Define logical minimum, maximum, startup, idle and current target. Reject values outside the configured range. Show endpoint limitations explicitly. |
| Polarity and alignment | Support active high or low and edge or centre alignment where available. Show both edges for centre-aligned operation. |
| Phase | Enter degrees or time relative to a named reference channel. Require a verified synchronization mechanism. |
| Complementary output | Require a valid hardware pair. Display both signals and rising and falling dead time in nanoseconds and timer ticks. Reject overlap after rounding. |
| Ramps and fades | Support soft start, fade in/out, linear or eased transitions, breathing, repeat count, cancellation and final state. Indicate hardware or non-blocking software implementation. |
| Fault handling | Where supported, configure break input, polarity, inactive output levels and explicit rearm. Never assume that zero duty is the safe state for every load. |

Timing and resource rules

- Use the target's clock tree and counting mode. For a simple edge-aligned up-counter with N ticks per period, frequency equals timer clock divided by the effective divider and N. Use the actual backend formula for centre alignment, fractional dividers and special endpoint modes.
- Distinguish counter period, register maximum and API command range. Preserve full precision internally and round once at the backend boundary. Show the selected rounding and any minimum pulse restriction. Never silently wrap a full-duty request to zero.
- Recalculate after any clock, framework, timer or pin change. Check shared resources against other PWM outputs, capture/compare, servo and tone libraries, DMA and the Phase 6 timebase. Retain the previous valid plan when a replacement cannot be allocated.
- If a framework controls the timer internally and its actual parameters cannot be determined, display “Framework managed” and avoid claiming an exact frequency. Offer only verified controls.

Preset behaviour

| Preset | Settings and preview |
|---|---|
| LED and dimmer | Brightness, optional gamma correction, fade and breathing. Show logical brightness and electrical duty separately. |
| RGB and RGBW | Group channels, colour preview, per-channel limits and common polarity. Addressable LEDs use a separate protocol driver. |
| Servo | Frame period, minimum, centre and maximum pulse widths, travel limits and direction. Require a valid pulse range inside the frame. |
| Fan and DC motor | Driver type, startup and running limits, ramp and stop state. Offer tachometer feedback only with a compatible input. |
| Buzzer | Tone frequency, duration, silence, repeat and cancellation. Distinguish a passive transducer from a switched active buzzer. |
| Complementary pair | Linked outputs, synchronized update, dead time and fault handling. Require explicit confirmation before live output tests. |

7B. Capacitive touch editor

1. Select Native touch or External controller. For native touch show only supported electrodes. For an external controller such as MPR121, select the I²C instance, address, electrode and optional IRQ. Check address collisions, bus ownership and duplicate electrode assignments.
2. Name each electrode and choose a button, slider or wheel. Show ordered electrode positions, orientation, optional guard electrodes and unavailable channels. A profile must declare whether raw, filtered, baseline or only digital state data is available.
3. Offer a guided calibration. Capture untouched samples, measure idle noise and drift, then ask for repeated intentional touches. Show both distributions. Refuse to suggest thresholds if samples are missing, saturated or insufficiently separated. Allow manual thresholds and a retry.
4. Display raw value, filtered value, baseline, touch strength, thresholds and current state on a scrolling graph where supported. Display gaps on missing samples. Include pause, zoom, clear and timestamped CSV export. Keep example traces visibly separate from live data.
5. Allow a temporary test, then explicitly save the accepted settings. Record the board, electrode mapping, measurement settings and calibration date. Mark calibration stale after relevant changes. Provide recalibrate and restore-default actions.

Touch detection rules

- Normalize signal direction per sensor. For a falling signal use baseline minus filtered reading. For a rising signal use filtered reading minus baseline. Show the underlying sensor units and direction. Do not assume thresholds transfer between boards.
- For software detection require a press threshold above the release threshold. Enter touched state when strength stays at or above the press threshold for the configured press time. Release when it stays at or below the release threshold for the release time. Retain state inside the hysteresis band and reset an interrupted qualification interval.
- Configure sample period, smoothing, baseline tracking speed, drift limits and separate press and release timing. Freeze baseline adaptation during candidate touches and confirmed holds. Resume only after stable release. Avoid double filtering when the controller already debounces.
- Suppress gestures during calibration, startup with a covered electrode, disconnection and recovery. Treat stale input as unavailable. Cancel pending holds and repeats without manufacturing a click or release. Require a stable idle state before rearming.
- Send qualified transitions through the Phase 6 gesture engine. Reuse single, double, triple, long, very long, hold and repeat rules. Expose touch strength and slider position to Phase 8. Keep qualifying a touch separate from executing an action.
- For sliders and wheels specify the output range, minimum signal, dead band, smoothing, direction and wraparound. Define how to handle simultaneous or separated contact groups. Report ambiguous contact when a valid position cannot be resolved.
- Expose wake-on-touch only for supported sleep modes and electrodes. Validate wake thresholds separately, report the wake source and prevent the wake contact from firing an application gesture until released.

7C. Framework, export and live integration

- Begin with an Arduino ESP32-S3 N16R8 example combining an LED PWM output and a native touch button. Confirm support against the selected core version. Add an external I²C touch example on a board without native touch.
- Verify shared PWM resources for ESP32 LEDC, Pico SDK slices and STM32 timers. Check advanced timer features individually. Extend other Arduino and native AVR profiles only where the available API and timer ownership are known.
- Preserve existing 0–255 duty, inversion, global frequency and Pico resolution settings on load. Show the equivalent waveform before converting a legacy project. Keep existing diagnostic IDs stable for untouched projects.
- Store requested values, units, resource locks, channel groups and calibration metadata separately from derived timer values. Generate initialization, non-blocking updates and protected callbacks. Report achieved timing, pin connections, dependencies and warnings in all relevant exports.
- Extend BF1 capability discovery for individual PWM writes, grouped updates, readback and touch streaming. Keep legacy PWM and shared-frequency commands compatible. Show which channels a command affects before sending. Distinguish requested, acknowledged and measured values.
- Require a matching configuration and explicit live enable. Define output behaviour on timeout, disconnect and firmware restart. Only offer a communication-loss fallback if device-side firmware enforces it. Never replay the last output command automatically on reconnect.

Phase 7 acceptance matrix

| Test | Expected result |
|---|---|
| Ideal 1 MHz timer, divider 1, 1,000 ticks, 25% active high | Preview shows 1 kHz, 250 µs active and 750 µs inactive. Inversion swaps electrical levels while preserving active duration. |
| Request 0%, 100% and a non-representable duty | Correct endpoint or explicit limitation. Quantization is visible and repeated edits do not accumulate rounding error. |
| Change a servo frame from 20 ms to 10 ms with a 1,500 µs pulse | Pulse remains 1,500 µs. Duty changes from 7.5% to 15%. Reject a frame shorter than the pulse. |
| Change frequency on a shared timer containing a locked output | Show affected pins and feasible alternatives. Cancel leaves assignments unchanged. Undo restores the whole group. |
| Request unsupported complementary outputs or overlapping edges | Block export and live activation for the invalid pair. Explain the resource or timing conflict. |
| Cancel a fade while a Phase 6 button is held | Apply the selected cancellation state. Button timing and serial responsiveness continue. |
| Rising and falling touch sensors with equal normalized strength | Both produce the same confirmed gesture with the same normalized thresholds. |
| Press threshold 30, release threshold 15, strength 0 → 32 → 22 → 14 | With sufficient dwell, emit one press and one release. The middle reading retains touched state. |
| Noisy samples, slow drift, covered startup and a sustained hold | No startup click or repeated false edges. A long hold is not absorbed into the baseline. |
| Duplicate external electrode, I²C failure or missing data | Identify the conflict or unavailable sensor. Suppress gestures until recovery and stable idle. |
| Slide across a wheel boundary or touch two separated groups | Position wraps smoothly for a valid wheel contact. Ambiguous input follows the selected policy. |
| Load an older project, export, edit user code and regenerate | Legacy output settings remain equivalent and user edits survive. Unsupported firmware exposes no new live controls. |
| Bench verification | Compare predicted PWM timing against a scope or logic analyser. Test touch calibration and false triggers on physical electrodes. Record board, framework, wiring and measured results separately from simulation. |

PHASE 8 — EVENTS, CONDITIONS AND ACTIONS

- Start with a rule table, then add a graphical editor using the same data model. Each rule has a trigger, optional conditions and one or more actions.
- Include GPIO, touch, timers, sensor thresholds, serial messages and connectivity events. Support output changes, PWM ramps, callbacks, messages, delayed sequences and cancellation.
- Add state machines and periodic scheduling, with FreeRTOS tasks where supported. Define ordering, retrigger behaviour and ownership of outputs. Detect cycles, missing references and conflicting actions.
- Example acceptance case — a short press toggles an LED, a three-second hold starts pairing, and release stops a repeating action. A temperature rule starts a fan above 40 °C and stops it below 35 °C.

PHASE 8 DESIGN NOTES — PROPOSED BEHAVIOUR

8A. Rule workflow and shared model

1. Open Logic from MCU Configurator or choose Add rule on a configured pin, component or peripheral. Preselect that source and show the events it can produce under the current framework.
2. Choose When, optional If, Then and optional Else. Give the rule a name, review the plain-language summary and inspect the affected resources before enabling it. New rules start as disabled drafts.
3. Switch between Rules and Diagram without converting or duplicating the logic. Both views edit one versioned model. The table shows enabled state, name, trigger, condition summary, actions, priority and validation status. Expand a row to edit nested branches and sequences.
4. Allow search, filtering by resource, duplication, undo, redo and a “Where used” list. Duplicating a rule creates new rule and node IDs while preserving references to hardware. Keep copied rules disabled until reviewed.
5. Validate, preview generated code and export. Editing, opening a diagram or previewing a trace must never operate hardware.

Store stable IDs for rules, nodes, links, states, variables and referenced resources. Save layout coordinates, zoom, groups and comments separately from execution settings. Moving a node or sorting the table must leave generated code, execution order and the firmware compatibility ID unchanged.

8B. Events

| Source | Trigger choices | Relevant data |
|---|---|---|
| Button or digital input | Accepted edge, press, release, confirmed click count, hold, repeat, toggle or latch change | Source ID, logical state, duration, click count |
| Touch | Qualified touch, release, gesture, slider movement, wheel movement | Electrode, strength, position and validity |
| Sensor or ADC | New sample, threshold crossing, range entry or exit, stale data, recovery | Value, unit, age and quality |
| Timer or clock | One-shot expiry, periodic tick, RTC alarm, elapsed time in state | Timer ID, scheduled time and elapsed time |
| Peripheral or network | Complete serial frame, matching CAN frame, connection change, received message | Interface, bounded payload, identifier and origin |
| Application | Initialization complete, state entered or exited, variable changed, sequence completed, fault or timeout | Previous value, new value, sequence ID or fault code |

- Reuse the qualified events from Phases 6 and 7. Never reinterpret a confirmed long press as a short click. Expose raw edges separately for advanced users.
- Distinguish a crossing from a continuously true condition. Let the user specify direction, inclusive or exclusive thresholds, hysteresis, minimum dwell, cooldown and whether a valid first sample may trigger a rule. Default to no synthetic crossing at startup.
- For serial and network input, configure framing, maximum length, timeout and exact or masked matching. Reject incomplete or oversized frames. Treat incoming data as values and allow only explicitly configured commands.
- Timestamp and sequence events at capture. Interrupt handlers capture minimal data and defer evaluation and callbacks. Display only triggers supported by a configured source.

8C. Conditions and variables

- Provide nested All, Any and Not groups. Support comparisons, ranges, bit masks, state membership, input state, elapsed time, data freshness and connection status. Show parentheses in the readable summary.
- Support Boolean, bounded integer, fixed-point or floating-point, enumeration and bounded text values where available. Define units, initial values, scope and reset behaviour. Require explicit unit conversion and reject invalid ranges, overflow and division by zero.
- Evaluate each event against one snapshot of inputs, variables and state. Preserve the triggering payload through delays. Offer an explicit recheck step for current conditions immediately before a delayed action.
- Use True, False and Unknown. Missing, invalid or stale values are Unknown. False dominates All and True dominates Any. Negating Unknown leaves it Unknown. Run Else only on False. By default skip both branches on Unknown and record the reason. Offer a separate On unavailable branch.
- Support rule-local variables and named project variables. Use volatile runtime state by default. Enable persistent storage only when Phase 9 provides a compatible storage policy.

8D. Actions, sequences and resource ownership

| Action group | Configurable behaviour |
|---|---|
| GPIO | Set logical on/off, toggle, pulse for a duration or restore a specified idle state. Respect active-low mappings. |
| PWM and touch feedback | Set duty, ramp, fade, set servo pulse width or update a synchronized channel group within Phase 7 limits. |
| Data and communication | Set or increment a variable, format bounded text, log, send a serial frame, publish a message or update a display. |
| Timing and control | Wait, wait until with timeout, start or cancel a timer, branch, repeat a bounded count, enter a state or cancel a named sequence. |
| User extensions | Invoke a named callback through a typed interface. Show parameters, completion and error handling. Preserve the user's implementation on regeneration. |

- Execute steps in an explicit order. Use non-blocking timers. A waiting sequence must leave button polling, serial processing and unrelated rules responsive. Make parallel branches explicit and require a join policy, timeout and cleanup for unfinished branches.
- Give each sequence a retrigger policy. Ignore while running is the default. Alternatives are restart after cleanup, queue one pending run or queue up to a configured limit. Allow concurrent instances only when their resources are independent.
- Define what happens on completion, cancellation, timeout, failure and state exit. Cancel pending writes and ramps before releasing ownership. A cancelled pulse must never restore an old value over a newer owner's command.
- Detect conflicts across logical aliases, physical pins, shared timers and grouped outputs. Block conflicting writers unless the user defines mutually exclusive states or an explicit arbitration policy. A priority override must describe the losing action and any cleanup.
- Treat fault interlocks as explicit guards. Recheck them before activation and after waits. Require a defined response to a lost sensor or communication link. Never infer that an electrical LOW is safe for every load.

8E. Graphical logic editor

Use an expandable workspace with a searchable node palette on the left, a zoomable canvas in the centre, selected-node properties on the right and collapsible validation, trace and code panels below. Keep the rule table available for keyboard use and smaller displays.

- Group nodes under Events, Conditions, Actions, Timers, Variables, States and User callbacks. Drag from the palette or use a keyboard-accessible Add menu. Permit insertion on an existing connection.
- Use labelled ports and distinct line styles for execution paths and data values. Label condition exits True, False and Unavailable. Show units and data types on compatible ports. Explain a rejected connection beside the affected port.
- Support pan, zoom, fit selection, snap to grid, optional automatic layout, box selection, alignment, comments, collapsed groups, copy/paste and undo/redo. Preserve manual placement unless the user requests rearrangement.
- Offer reusable subflows with named inputs, outputs and parameters. Prohibit recursive references. Show which rules depend on a subflow before changing or deleting it.
- Highlight missing references, unreachable nodes, invalid loops, incompatible types and conflicting outputs. Selecting an issue focuses its node and offers navigation to the affected pin or peripheral. Use text and symbols alongside colour in both themes.
- Provide an offline step-through preview with an event timeline, input values, branch results, timers, skipped steps and proposed output changes. Show the generated source location for a selected node. Phase 16 adds recorded playback and the full simulator.

Example diagram — hallway lighting

    Motion detected
        └── All of [Night mode enabled, Light level below threshold]
              ├── True → Fade lamp to 70% → Wait 30 s → Recheck occupancy
              │                                         ├── Vacant → Fade off
              │                                         ├── Occupied → Restart wait
              │                                         └── Unavailable → Run configured fallback
              ├── False → End
              └── Unavailable → Record sensor fault

Use a named one-shot timer for the wait. A new qualifying motion event restarts that timer. The occupancy recheck uses a fresh reading. An expired timer from a previous run must not switch the lamp off.

8F. State machines, scheduling and export

- Define one initial state per machine, entry and exit actions, guarded transitions, timeouts and optional fault states. Execute exit actions, transition actions and entry actions in that order. Define self-transitions explicitly. Flag unreachable states and ambiguous transitions.
- Order events by timestamp and then capture sequence. Within an event, evaluate enabled rules by descending priority and a saved explicit order for ties. Resolve resource conflicts before dispatch. Queue events produced by actions for the next dispatch pass to avoid recursive execution.
- Use cooperative scheduling by default. Offer FreeRTOS tasks only where supported, with stack budgets, priorities and synchronized access to shared resources. Handle counter rollover. Skip missed periodic ticks by default and report missed deadlines.
- Require bounded queues, payload sizes, repeat counts and work per dispatch pass. Detect zero-delay feedback cycles across rules and subflows. Permit recurring behaviour through an explicit timer or external event with cancellation. Report queue overflow and apply the configured recovery policy.
- Estimate RAM for rule state, queues, timers and task stacks before export. Distinguish estimates from compiled usage. Generate only enabled rules, preserve user callbacks and produce a rule-to-source map. Round-trip existing projects without adding an event runtime when no rules are enabled.
- Include a rule summary, state transitions, resource ownership, warnings and a printable diagram in configuration reports. Preserve unresolved mappings as disabled drafts during import or migration. Block export of invalid enabled rules.

Phase 8 acceptance matrix

| Scenario | Expected result |
|---|---|
| Short press and three-second hold on the same button | Short press toggles the LED once. The hold starts pairing once without toggling the LED. Release cancels any repeating action. |
| Temperature samples 38, 41, 40, 37, 35, 34 °C with strict thresholds above 40 and below 35 | Fan starts at 41 and stops at 34. No intermediate retriggers. |
| A sensor becomes stale during a delay | A fresh guard evaluates to Unknown. The configured unavailable branch runs without entering Else. |
| Motion repeats 20 seconds into a 30-second light timer | The previous expiry is ignored. Occupancy is rechecked at 50 seconds. |
| Two rules target the same PWM timer with incompatible settings | Identify both rules and affected pins. Block export until ownership or settings are resolved. |
| A pulse is cancelled and another rule takes ownership | The original timer cannot change the new owner's output. |
| Two same-priority rules observe a variable that one updates | Both evaluate the original snapshot. The variable change is processed in the next dispatch pass. |
| A state transition and timeout compete | The configured ordering selects one valid transition. Exit and entry callbacks each run once. |
| A circular chain of immediate events or recursive subflows | Validation highlights the entire cycle and blocks export. |
| Event burst exceeds queue capacity | Memory stays bounded. Overflow is visible and the selected recovery policy runs. |
| A serial frame is fragmented, malformed or oversized | Only a complete, valid, explicitly matched frame triggers its action. |
| A rule is edited in the table and rearranged on the canvas | Both views show identical behaviour. Layout-only edits leave firmware and its compatibility ID unchanged. |
| Rename a pin, duplicate a rule, delete a referenced resource and undo | Bindings survive renaming. The copy starts disabled. Missing references are visible and undo restores them. |
| Export, edit a callback in VS Code, reopen and regenerate | User edits survive. Trace entries still resolve to the correct rule, node and generated source. |
| Run an offline preview while a physical board is connected | No serial commands, output changes or flash operations occur. |
| Compare a small AVR target and an ESP32-S3 build | Unsupported options are explained. Representative builds compile within declared budgets. Hardware observations are recorded separately. |

PHASE 9 — PERIPHERALS, POWER AND PERSISTENCE

- Extend ADC calibration, scaling, averaging and thresholds, DAC waveforms, timer capture and compare, RTC alarms, watchdogs, DMA priority, request routing and circular buffers.
- Expand UART buffering, RS485 and Modbus, I²C timeout and recovery, SPI chip selects, CAN timing and filters, USB classes and host modes, Ethernet PHY and IP settings, Wi-Fi provisioning, BLE services, SDIO and filesystem logging.
- Configure sleep and wake sources, estimated power use with documented assumptions, and persistent settings through EEPROM, NVS or flash. Define defaults, write limits, reset behaviour and safe startup states.

PHASE 9 DESIGN NOTES — PROPOSED BEHAVIOUR

9A. Configuration workflow and hardware capabilities

1. Select the exact board, package, framework and build environment. Open Peripherals, Power or Persistent settings from the configurator. Provide a summary of active resources, estimated memory use, wake sources and unresolved conflicts.
2. Add a peripheral instance or choose one already assigned on the pinout. Group settings under Basic, Timing, Pins, Transfers and Recovery. Show only applicable controls. Explain unavailable features and link to the supporting device or framework reference.
3. Preview the proposed pin, clock, interrupt, DMA, memory and power changes together. Show every affected component and Phase 8 rule. Offer alternative routes without changing locked assignments. Apply or undo the complete change as one operation.
4. Distinguish hardware capability, framework support and generator support. A peripheral present on the chip may be inaccessible on the board. Record the source and revision used to validate each supported combination.
5. Preserve existing configurations on load. Keep advanced features opt-in. Opening a project, scanning a folder or viewing a preview must never connect, write settings, erase storage or change hardware state.

9B. Peripheral configuration and validation

| Peripheral | Editable settings | Preview and checks |
|---|---|---|
| ADC | Reference, attenuation, resolution, sample time, trigger, channels, averaging, calibration points, units and thresholds | Show raw counts, calibrated range, conversion rate and latency. Flag invalid calibration, clipping and unavailable channels. |
| DAC | Output range, offset, amplitude, waveform, frequency, sample table and trigger | Show achieved update rate, waveform bounds, buffer memory and any timer or DMA dependency. |
| Timers and RTC | Clock source, prescaler, capture edge, compare, overflow, encoder mode, alarm and repeat schedule | Show tick period, measurable interval, rollover and wake capability. Check Phase 6 timing and Phase 7 PWM ownership. |
| DMA | Request, direction, channel or stream, widths, alignment, increment, priority, burst, circular or double buffer | Show legal routes, buffer placement, total RAM and half/full completion events. Check shared requests, accessible memory and cache requirements. |
| UART and RS485 | Framing, baud, flow control, RX/TX buffers, timeout, direction pin, polarity and turnaround | Calculate baud error and buffer duration. Reserve the programming or diagnostic UART when in use. |
| Modbus RTU | Client or server, device address, register map, scaling, byte and word order, access permissions, polling and retries | Detect overlapping registers, invalid addresses, incompatible framing and excessive bus use. Default imported registers to read-only pending review. |
| I²C | Instance, role, speed, address width, pull-ups, clock stretching, timeout and recovery | List devices by bus and address. Detect duplicates. Offer recovery only when compatible with bus ownership and connected devices. |
| SPI and I²S | Clock, data format, chip select polarity and timing, transaction limits, audio sample rate, slots and buffers | Check shared-device settings, chip select idle states, clock accuracy and sustained transfer capacity. |
| CAN and CAN FD | Transceiver, nominal and data timing, sample point, identifiers, masks, listen-only mode and bus-off policy | Show achieved rates and example accepted or rejected frames. Require compatible controller and transceiver profiles for FD. |
| USB | Device or host role, supported classes, descriptors, endpoints, buffers and power control | Check endpoint budgets, shared pins, host power requirements and conflicts with upload or diagnostic USB. |
| SDIO and storage | Bus width, clock, card detection, mount policy, filesystem, log rotation and flush interval | Check pin groups and memory. Specify behaviour on removal, full media and write errors. Never format automatically on mount failure. |
| Ethernet and Wi-Fi | PHY, interface, clock, DHCP or static IP, DNS, station or access point, provisioning, retry and fallback | Validate addresses, reserved interfaces and reconnect limits. Keep credentials out of ordinary project exports. |
| Bluetooth LE | Role, advertising, services, characteristics, permissions, notification rate and pairing policy | Check identifiers, payload limits, memory budget and coexistence with other radios and sleep modes. |

For every enabled instance, generate initialization, bounded timeouts, error reporting and cleanup where supported. Expose ready, completion, timeout, overflow, unavailable and recovery events to Phase 8. Define whether failed transfers are safe to retry. Never automatically repeat a command with side effects simply because its acknowledgement was lost.

9C. Power profiles, sleep and wake

Define named operating profiles such as Active, Idle, Periodic sampling and Shipping. Map each to a verified mode on the selected target. Show which clocks, memory regions, outputs, peripherals and communication links remain available. Distinguish resume from execution restart.

| Stage | Required behaviour |
|---|---|
| Entry request | Identify the triggering rule, minimum idle time and blockers. Allow critical work to defer sleep. Show why a request was rejected. |
| Prepare | Stop new transfers, finish or cancel DMA safely, flush required data within a deadline and put outputs in explicitly selected states. Abort entry on a mandatory save failure. |
| Arm wake sources | Validate timer, RTC, GPIO, touch, serial or other supported sources against the chosen mode. Recheck pending events before sleeping. Warn about already-active levels and immediate wake loops. |
| Sleep | Show output retention, pull settings and expected loss of USB or serial connectivity. Require a documented recovery path for profiles without a normal wake source. |
| Wake or restart | Record the cause, restore clocks and dependencies in order, validate retained state, reinitialize peripherals and rearm inputs. Suppress synthetic button and touch events until stable. |
| Resume rules | Choose whether each timer pauses, expires once or skips missed intervals. Do not replay queued actuator commands after a restart. Report unknown elapsed time when no retained clock is available. |

- Define startup, sleep, wake, watchdog reset and fault states independently for each controlled output. Identify intervals before firmware takes control where external circuitry determines pin levels.
- Configure watchdog timeout, monitored tasks, permitted feed window and reset policy. Feed only after required work demonstrates progress. Validate blocking calls, storage writes and sleep duration against watchdog behaviour. Retain existing target-specific restrictions until verified.
- Track repeated resets and offer a recovery profile that leaves designated outputs inactive and exposes diagnostics. Define how the user exits recovery. Avoid writing a flash counter on every rapid reset.
- Keep live diagnostics and sleep mutually exclusive when the current backend requires it. For future supported combinations, display expected disconnection and require a fresh handshake after restart.

9D. Power budget and measurement

- Provide a per-state table of current, voltage, duration, repetition rate and source of each value. Separate datasheet estimates, user measurements and unknown loads. Include sensors, radios, regulators, indicators and USB bridges when applicable. Avoid double-counting parts already included in a board measurement.
- Calculate average current on a common supply rail as total current multiplied by time for each state, summed and divided by cycle time. For mixed rails use energy and conversion efficiency. Include transition costs, peak demand and usable battery capacity. Display missing assumptions before offering a runtime estimate.
- Example calculator check — 100 ms at 50 mA and 900 ms at 1 mA gives 5.9 mA average over one second. These are illustrative inputs. Hardware verification requires measured current at a documented supply point.
- Export assumptions and measured traces separately. A disconnected monitor or missing current sensor must never appear as a zero-current reading.

9E. Persistent settings editor

Keep project defaults, unsaved runtime values and committed device values distinct. Show them side by side when compatible firmware permits readback. A change to the project default must not silently replace a stored device value.

| Field | Purpose |
|---|---|
| Stable key and namespace | Identify a setting across label changes, code regeneration and migration. Reject duplicates and backend-specific key violations. |
| Type and bounds | Boolean, integer, enum, fixed-point, bounded string or byte array. Define units, length, range and validation. |
| Default and fallback | Supply a valid initial value and explicit behaviour for a missing, invalid or unsupported record. |
| Storage backend | Select native EEPROM, emulated EEPROM, NVS, dedicated flash region or supported external storage. Show capacity, erase units and reserved space. |
| Write policy | Manual save, deferred save after inactivity, periodic checkpoint or explicit rule action. Skip unchanged values and combine related updates. |
| Protection and reset scope | Classify ordinary preferences, calibration, provisioning and secrets. Specify who can read, change, export or reset each group. |

- Phase 8 variables remain volatile unless explicitly bound to a setting. Track dirty values, last successful commit, pending changes and failures. Keep raw sensor streams and high-rate counters out of preference storage by default.
- Preview worst-case storage use including metadata, alignment, redundant copies and migration space. Check overlap with bootloader, application slots, OTA metadata, filesystem and existing vendor partitions. Block unsafe layouts and show which data a partition change would affect.
- Estimate write and erase frequency using the selected policy and documented device endurance. Show uncertainty when wear levelling or workload is unknown. Warn on excessive write rates and offer longer intervals or explicit saves.
- Use backend-supported transactions or a verified redundant record scheme. Include schema version, length, generation and integrity checks. Retain the last valid record until a complete replacement is verified. Recover consistently after power loss. Never erase an unreadable or newer schema automatically.
- Define migration steps for renamed keys, changed types, units and defaults. Preview additions, conversions, removals and incompatible records. Preserve unknown keys where possible. Offer a backup and recovery plan before destructive changes or firmware downgrade.
- Keep secrets out of source code, ordinary JSON, reports, serial logs, trace files and backups. Store references in project files. Use supported secure provisioning and storage. Clearly flag unavailable protection and prevent silent fallback to plaintext.

9F. Device operations, export and integration

- Provide separate Read device, Compare, Apply temporarily, Commit selected settings, Restore backup and Reset selected groups actions. Show the connected target, affected keys, reboot requirements and irreversible effects before writing. Require explicit confirmation for persistent changes and resets.
- Extend diagnostic capability discovery for supported operations. A matching project ID indicates compatibility only. Require appropriate authorization for protected operations. Disable writes for incompatible firmware, stale sessions or an unexpected device change.
- Report success only after backend acknowledgement and verification where available. On a lost reply, mark the outcome unknown and reread before retrying. Never assume a disconnected write failed or succeeded.
- Generate modular initialization, power-transition handlers, typed settings accessors, defaults and migrations. Preserve user callbacks and isolate generated code from manual edits. Expose sleep requested, sleep blocked, wake cause, settings changed, save completed and save failed events to Phase 8.
- Export a peripheral allocation table, DMA routes, clock and memory budgets, power transition diagram, wake matrix, storage map and redacted settings schema. Include warnings and source references. Preserve existing firmware output when no new options are enabled.

Phase 9 acceptance matrix

| Scenario | Expected result |
|---|---|
| ADC calibration points are identical or a sample exceeds the valid range | Reject the invalid calibration and flag out-of-range readings without triggering a normal threshold action. |
| Two peripherals request the same exclusive DMA channel | Identify both owners, offer only valid alternatives and preserve locked assignments. |
| A timer change affects PWM and button timing | Preview both dependencies. Cancel leaves the previous configuration intact. |
| RS485 acknowledgement is lost after a write | Report an uncertain outcome. Do not repeat a non-idempotent operation automatically. |
| Two I²C components use the same address | Flag the collision on one bus and accept separate independent buses. |
| USB host mode conflicts with the diagnostic interface | Block the incompatible combination and identify an alternative where available. |
| SD card removed during logging | Report the write failure, stop unsafe writes and preserve recoverable data. |
| Sleep requested during a required settings commit | Defer entry until verified or abort after the configured deadline. |
| Wake pin is already active or a touch pad remains covered | Avoid a sleep loop and suppress unintended Phase 6 or 7 gestures. |
| Watchdog continues running in the selected sleep mode | Reject an incompatible timeout and explain the conflict. |
| Wake restarts firmware with overdue actions | Restore validated settings, record the cause and prevent replay of stale output commands. |
| Power model has missing loads or mixed supply rails | Identify incomplete assumptions and avoid an unsupported battery-life estimate. |
| A slider changes 100 times before one deferred save | Commit the final value once. Reapplying the same value causes no additional write. |
| Power fails at each stage of a settings transaction | Recover either the previous or the complete new record. Never load mixed values. |
| An older firmware encounters a newer settings schema | Preserve the record and report incompatibility without formatting storage. |
| Reset preferences while retaining calibration | Only the confirmed group changes. Protected calibration and provisioning remain intact. |
| Export a project containing network credentials | Verify that no secret values appear in generated files, logs, reports or ordinary backups. |
| Switch boards between comparison and commit | Invalidate the pending operation and require identification and review again. |
| Verify representative AVR, ESP32-S3, STM32 and Pico projects | Compile supported configurations. Record physical wake, current, watchdog and interrupted-write tests separately from simulated results. |

PHASE 10 — COMPONENT AND LIBRARY MANAGER

- Create reusable profiles with pin requirements, bus addresses, voltage constraints, setup options, dependencies, sample intervals, events and callbacks. Preview wiring and conflicts before assigning pins.
- Prioritise common sensors, OLED/LCD/TFT and LVGL displays, relays, MOSFETs, motor drivers, servos, addressable LEDs, cellular, LoRa, GPS, RFID and Zigbee modules.
- Detect existing libraries, show required versions and conflicts, and offer explicit install and update actions. Preserve user-selected versions during regeneration.

PHASE 10 DESIGN NOTES — PROPOSED BEHAVIOUR

10A. Component catalogue and project workflow

Provide two connected views. The Component catalogue describes physical devices, connections and available drivers. The Library manager describes software dependencies for the selected project and build environment. Keep both distinct from the existing firmware image library and programming tool manager.

1. Open Parts in MCU Configurator or launch the full catalogue in a separate resizable window. Show Browse, In this project, Favourites and My profiles. Search by manufacturer, part number, module name, alias, interface or measurement type.
2. Filter by selected board, framework, voltage, available interfaces, driver support, offline availability and verification status. Explain why an item is incompatible. Allow inspection of its documentation even when generation is unavailable.
3. Choose the exact module revision, interface and driver. Show a pin diagram, required and optional connections, supply requirements, dependencies, example use and documentation. Distinguish a bare chip from a breakout board that adds regulators, pull-ups or level conversion.
4. Name the instance, configure its settings and preview proposed assignments on the pinout. Show existing signals that would change. Allow manual assignment, automatic suggestions and pin locks. Apply the component, connections and dependency declarations as one undoable edit.
5. Review the resulting wiring, initialization order, resource usage and available events. Adding a component must not download packages, execute code, connect to hardware or energize outputs.

10B. Reusable component profiles

| Profile section | Required information |
|---|---|
| Identity | Stable profile ID, version, manufacturer, part number, module revision, aliases, reference documents and source revision |
| Electrical | Supply and logic voltage ranges, peak and idle current where known, polarity, external driver, pull-up, isolation and level conversion requirements |
| Connections | Named terminals, directions, mandatory and optional signals, legal interfaces, address choices, chip selects, interrupt lines and shared connections |
| Configuration | Typed fields, units, defaults, bounds, dependencies between options, calibration, sampling and startup delays |
| Driver | Supported board and framework combinations, driver API version, package identity, version constraints, initialization, shutdown and recovery behaviour |
| Runtime | Measurements, commands, events, units, validity, timeouts, required buffers, timer and DMA claims, sleep and wake support |
| Evidence | Wiring reference, generated example, compile results, physical test status, known limitations and licence information |

- Keep the profile, project instance and driver version separate. Two sensors may share one profile and library while using different addresses, calibration, labels and sampling rates.
- Store each instance under a stable ID. Preserve Phase 8 bindings when a label changes. Preview affected rules, settings and dependencies before replacing or removing a component.
- Allow users to duplicate a profile, create a custom module with a form, validate it, and import or export versioned data files. Provide a wiring-only profile when no supported driver exists. Imported profiles cannot run scripts or inject source code. Integrate custom drivers through explicitly reviewed adapters.
- Preserve existing Parts configurations, including optional driver generation and auxiliary pins. Never silently switch a saved project to a newer profile or different driver. Provide a migration preview showing changed defaults, pins and dependencies.

10C. Catalogue expansion and release order

The following are candidate families. Track wiring support, code generation, successful compilation and physical verification separately for each board and framework.

| Group | Initial candidates | Important settings |
|---|---|---|
| Inputs and sensing | Buttons, rotary encoders, PIR, DHT11/22, DS18B20, BME280, MPU6050, HX711 and MPR121 | Pulls, address or unique ID, calibration, units, interrupt, conversion time and sampling |
| Displays and touch | I²C LCD, SSD1306, ILI9341, ST7789, XPT2046 and Nextion | Geometry, rotation, colour order, reset, backlight, touch transform and buffers |
| Lighting and motion | LEDs, RGBW, WS2812, relays, MOSFET drivers, servos, stepper and DC motor drivers | Active level, startup state, external supply, PWM limits, enable, direction and stop behaviour |
| Storage and identification | SD modules, serial EEPROM, RTC and MFRC522 | Bus speed, chip select, write policy, backup supply, card detection and error handling |
| Communication | RS485 transceivers, Modbus devices, GPS, LoRa, SIM800L, SIM7600 and Zigbee modules | Transport, flow control, reset, power sequencing, protocol role, regional settings and reconnect policy |

Start with existing Parts templates and one complete sensor-to-display example. Add LVGL as an optional graphics library bound to compatible display and input drivers. Add further modules only after their individual capabilities and dependencies are documented.

10D. Wiring, resource allocation and generated behaviour

- Build a connection table with component terminal, board header position, MCU signal, peripheral function, electrical notes and assignment status. Highlight a selected connection in both diagrams. Include external supply and ground connections that cannot be assigned as GPIO.
- Detect I²C address collisions per bus and multiplexer channel, duplicate SPI chip selects, incompatible shared bus settings, reserved pins, unsuitable voltage levels and unavailable timers or DMA routes. Show address alternatives only when the module supports them and explain any required jumper change.
- Include display buffers, sensor queues, bus occupancy and power demand in the Phase 9 budgets. Preserve unknown values as unknown. Flag an unverified power budget and distinguish it from a confirmed electrical conflict.
- Initialize dependencies before consumers. Provide non-blocking sampling where supported and disclose blocking driver calls and their timing impact. Propagate missing, stale or faulted readings to Phase 8 as unavailable. Never substitute zero for a failed measurement.
- Expose Phase 6 gestures, Phase 7 PWM and touch controls, Phase 8 events and actions, and Phase 9 calibration and persistence through named instance properties. Generate callbacks separately from driver code and preserve user edits.

10E. Project library manager

Show the active project and environment prominently. Provide tabs for Required, Installed, Updates, Conflicts and Offline cache. Each dependency row should show its publisher, source, requested range, resolved version, installed version, installation scope and the component or package that requires it.

- Read existing manifests and lockfiles before proposing changes. Support PlatformIO library declarations, Arduino libraries, ESP-IDF components and CMake or Pico SDK dependencies through separate adapters. Distinguish framework-provided drivers, local source folders and externally managed packages.
- Resolve direct and transitive requirements together. Deduplicate compatible requests. Preserve explicit user pins. When requirements conflict, show both dependency chains and offer compatible driver versions, an alternative driver or separate environments. Never select a similarly named package solely by name.
- Separate Available, Cached, Installed, Incompatible, Missing and Unknown states. Show an update only after confirming a newer compatible release. A failed network check must display its reason and retry option. Keep offline use available.
- Before Install, Update, Update all compatible, Remove or Roll back, show the exact package and file changes, download size when known, affected projects or environments, licence and any package build steps. Require explicit approval. Default to project-local changes.
- Prefer native lockfiles. Where unavailable, record the resolved source, exact version or immutable revision and integrity information in a project dependency snapshot. Verify cached packages before reuse. Support offline bundle export only where redistribution is permitted.
- Stage changes and retain the previous manifests and resolution snapshot. Run installation and optional verification builds in the background with progress, logs and cancellation. On failure restore project files, identify any external changes that could not be reversed and offer a retry.
- Removing one instance must retain a library still used by another instance or user code. Flag apparently unused packages for review. Never automatically uninstall shared tools, delete local source folders or clear another project's cache.

10F. Example workflow and export

Configure a BME280 and an SSD1306 on one compatible I²C bus. Select verified addresses for the actual modules, review bus speed and pull-ups, choose a temperature sampling interval and assign a display refresh rate. Bind the temperature reading to the display and a Phase 8 fan rule. Define a sensor-unavailable branch before enabling the rule.

Export the project with its component inventory, terminal-to-pin wiring table, bill of materials with quantities, setup instructions, versioned profiles, dependency snapshot, initialization order and troubleshooting notes. Include a VS Code guide identifying editable files. Exclude credentials, machine-specific paths and unlicensed third-party source. Phase 11 should reuse the same package identities and profile IDs when analysing an existing folder.

Phase 10 acceptance matrix

| Scenario | Expected result |
|---|---|
| Open an existing Parts project | Preserve instance settings, auxiliary pins, library choices and generated behaviour without downloading anything. |
| Select a bare chip and a breakout with the same sensor | Show the correct electrical requirements and terminal map for each revision. |
| Add two identical sensors with distinct addresses | Generate independent instances and reuse one compatible driver. |
| Assign duplicate addresses on one bus | Identify both owners and suggest only valid address, bus or multiplexer alternatives. |
| Add a display that exceeds available RAM | Show the buffer calculation and supported lower-memory options before export. |
| Add a wiring-only component | Include it in wiring and inventory reports without creating fictitious driver functions. |
| Rename a sensor used in a rule, then replace it | Preserve bindings on rename. Flag incompatible measurements or units before replacement. |
| Two components require incompatible library versions | Show both dependency chains and leave the project unchanged until resolved. |
| A local library shares a name with a registry package | Retain its source and require review before replacement. |
| Switch build environments | Recalculate dependencies for the selected environment without changing the others. |
| Work offline with a complete or incomplete cache | Reuse verified packages and list exact missing versions. Never claim that an unchecked package is current. |
| Cancel an update or simulate an interrupted download | Preserve the previous working project and exclude incomplete packages from the cache. |
| Remove one of two components sharing a library | Keep the dependency and identify the remaining consumer. |
| Import a malformed profile or one containing executable hooks | Reject it with a field-specific explanation and leave the catalogue unchanged. |
| Disconnect a sensor during the example workflow | Display unavailable data and execute only the configured fault response. |
| Export, edit user callbacks, reopen and regenerate | Preserve user edits, instance IDs and pinned versions. Reproduce the wiring table and dependency snapshot. |
| Build on a clean machine and a prepared offline machine | Verify representative projects against the recorded dependencies and report physical test results separately. |

PHASE 11 — IMPORT AND ANALYSE EXISTING PROJECTS

- Add Open Project Folder and Rescan. Recognise Bench Flasher exports, PlatformIO environments, Arduino sketches, ESP-IDF projects, CMake, Pico SDK and STM32Cube projects incrementally.
- Inspect platformio.ini, CMakeLists.txt, sdkconfig and defaults, partition CSVs, board definitions, dependency manifests, headers and source files. Respect selected environments and conditional compilation. Exclude build outputs and avoid following links outside the project by default.
- Resolve supported constants, macros, aliases and API calls across files. Recover board, framework, memory layout, pin modes, peripherals, PWM, interrupts, libraries, components and recognisable event handlers.
- Display each finding with its evidence, file and line, environment and status. Use Confirmed for explicit settings, Inferred for recognised patterns, Unresolved for values requiring review, Conflict for incompatible assignments and Unknown for insufficient evidence.
- Preview findings on the pinout before accepting them. Let users correct or exclude individual findings. Keep dynamic values and unsupported code intact. Never guess a physical board variant from a generic chip name.

PHASE 11 DESIGN NOTES — PROPOSED BEHAVIOUR

11A. Open a project folder

1. Offer Open Project Folder from Saved projects and MCU Configurator. Protect unsaved work and keep the current configuration available until the user accepts the import.
2. Discover project roots and build targets. Group overlapping formats under one root when they describe the same project. For a repository with several independent firmware folders, ask which one to inspect.
3. Show the detected framework, board identifier, build environment and relevant options before analysis. Allow comparison of environments side by side. Import one target at a time.
4. Scan in the background with progress, cancellation and a coverage summary. List skipped files, missing dependencies, unsupported syntax and incomplete stages. A partial scan must never imply that an unobserved pin is free.
5. Review findings beside the package diagram. Accept selected items into a new draft, save a separate Bench Flasher project or cancel. Opening, scanning and accepting must leave the original folder untouched.

11B. Project readers and rollout

| Delivery order | Evidence to inspect | Limits to explain |
|---|---|---|
| Bench Flasher exports | Configuration schema, board ID, generated file inventory, component instances and recorded dependency versions | Flag changed or missing files. Preserve unfamiliar fields and offer inspection only for incompatible schemas. |
| PlatformIO | Selected environment, inherited settings, board manifests, build flags, source filters and library declarations | Track inherited values to their definitions. Mark values supplied by build scripts unresolved. |
| Arduino | Sketch tabs, local headers, board options, sketch metadata and library includes | Ask for the board and variant if absent. An include alone cannot establish wiring. |
| ESP-IDF | Component manifests, selected target, active sdkconfig, defaults and partition tables | Distinguish active values from defaults. Keep chip, module and physical board identity separate. |
| CMake and Pico SDK | Target sources, definitions, local includes, board headers and existing compilation database | Read supported declarations statically. Flag stale build metadata and computed expressions. |
| STM32Cube | .ioc selections, package, clock tree, pin labels, alternate functions, DMA and generated initialization | Compare declared settings with source and surface disagreements for review. |

Keep a capability table for each reader and framework version. Distinguish project recognition, configuration extraction, pin mapping and supported regeneration. A recognised project can still be inspection-only.

11C. Read-only analysis and evidence

- Treat project files as data. Never run build scripts, configure CMake, invoke a compiler, download packages, access a device or execute commands from a compilation database during import.
- Skip generated build directories, caches, version control data and binaries by default. Read specific existing metadata when selected. Resolve paths before access, avoid symlink and junction loops and request explicit inclusion of external source roots. Bound file size, include depth and total work. Explain every limit reached.
- Resolve local includes, aliases, constants, simple expressions and conditional branches in the selected target. Record the chain from use to definition. Keep uncertain branches separate and show the missing condition. Do not combine mutually exclusive assignments into a conflict.
- Record each finding with a stable identity, target, logical resource, value and unit, evidence type, relative path, line range, source fingerprint and explanation. Keep source excerpts local and redact credentials from previews and reports.
- Confirmed means explicit evidence for the selected target. Inferred means a recognised pattern needs review. Unresolved identifies a known expression with a missing value. Unknown means there is insufficient evidence to identify the setting. Conflict retains competing claims and their locations. Track user approval separately from evidence status.

11D. What the configurator should recover

| Area | Show when supported | Require review when |
|---|---|---|
| Board and memory | MCU, package, clock, flash, PSRAM, partitions and reserved regions | Multiple variants match or physical capacity is unspecified |
| GPIO and inputs | Direction, pulls, polarity, interrupt edge, debounce, long press and touch thresholds | Pin selection or timing depends on runtime data |
| PWM and timers | Channel, timer, frequency, resolution, duty units and initial value | A later duty change could be mistaken for startup configuration |
| Peripherals | Bus instance, pins, speed, address, chip select, alternate function, DMA and IRQ | Shared resources have incompatible owners or routing is ambiguous |
| Logic and power | Recognised events, conditions, actions, sleep modes, wake sources and settings keys | Custom callbacks or stored runtime values determine behaviour |
| Components and libraries | Driver, declared version range, resolved version if recorded, instance and bus binding | Several modules share a driver or an address is assigned dynamically |

Reuse the validators from earlier phases. Link component candidates to the Phase 10 catalogue without installing libraries. Preserve custom logic as a source reference and indicate which parts cannot be represented in the graphical editor.

11E. Review, rescan and handoff

- Provide filters by status, resource, file and target. Selecting a row highlights the pin or bus and opens the relevant lines in a read-only viewer. Selecting a pin lists all claims, including uses in other environments labelled separately.
- Let users accept, correct, defer or exclude individual findings. Preview dependent changes together, such as a sensor and its I2C bus. Block acceptance of incompatible claims for the same resource. Allow an incomplete draft with unresolved items clearly listed and prevent generation of affected modules.
- Keep manual corrections alongside the detected values and record why they differ. Before acceptance, check whether the inputs changed. Mark stale findings and require a fresh review of affected items.
- Rescan against the last accepted snapshot. Group results as added, changed, missing or unchanged. Preserve decisions for unchanged evidence even when line numbers shift. Reopen changed dependencies for review. Missing evidence never automatically deletes a saved setting.
- Save the selected target, scan coverage, accepted values, unresolved references, decisions and source fingerprints with the draft. Phase 12 owns file comparisons and writes back to the source project. Offer a local report with relative paths and no raw secrets.

11F. Example workflow

Open a PlatformIO folder with development and production targets. Both use an I2C display, but each target defines a different SDA pin in a board header. Select production and follow the display initialization to the active SDA definition. Show the development mapping only in comparison view. A fan PWM duty read from persistent storage remains unresolved, with its fallback displayed separately. Accept the display and bus, defer the fan setting and save a draft. After a VS Code edit changes the production header, Rescan highlights the affected bus and display while retaining unrelated decisions.

Phase 11 acceptance matrix

| Test | Expected result |
|---|---|
| Open a repository containing two firmware roots | Offer both roots without merging their settings. |
| Import an unchanged Bench Flasher export | Recover supported configuration and stable component IDs without duplicates. |
| Edit a generated file outside Bench Flasher | Show the discrepancy alongside the recorded configuration. |
| Switch between mutually exclusive build targets | Show only active assignments and no false cross-target conflicts. |
| Follow a macro through two headers | Show the use, definition chain and resolved value. |
| Open a sketch with an ambiguous board | Request variant selection before physical pin mapping. |
| Read active ESP-IDF settings and differing defaults | Identify the effective value and its origin. |
| Encounter computed CMake settings or a build hook | Report unresolved values without executing project code. |
| Compare conflicting Cube pin assignments | Show both sources and block the conflicting selection. |
| Find a driver include without an instance | List the dependency without inventing a connected device. |
| Scan dynamic PWM, custom callbacks and stored settings | Separate known defaults from runtime values and retain source references. |
| Encounter a junction loop, unreadable header or scan limit | Finish with explicit coverage gaps and avoid declaring uncertain pins free. |
| Cancel midway or reject the preview | Preserve the open configuration and original project files. |
| Modify a header during review | Invalidate dependent findings before acceptance. |
| Rescan after moving lines or removing a definition | Keep unchanged decisions and flag missing evidence without deleting saved values. |
| Save and reopen a partial draft | Restore target, corrections, deferred items and generation restrictions. |
| Inspect a project with credentials while offline | Produce a redacted report without network activity or source changes. |

PHASE 12 — TWO-WAY SYNCHRONISATION AND SAFE REGENERATION

- Compare the last accepted configuration, current source files and proposed changes. Detect external edits, including changes made while a preview is open. Preserve user decisions across rescans.
- Show file and line differences, allow selective application, and require explicit conflict resolution. Offer a separate export folder when ownership is uncertain.
- Record generated file hashes, create a recoverable backup before applying changes, stage and validate writes, and support rollback after failure. Never delete unrelated files or replace user callbacks during regeneration.

PHASE 12 DESIGN NOTES — PROPOSED BEHAVIOUR

12A. Compare before synchronising

1. Open Compare Changes from the configurator or a Phase 11 rescan. Show the project root, active build target, last successful sync and pending draft changes. File notifications may prompt a comparison but must never trigger writes.
2. Compare three versions of each setting side by side. Show the last agreed value, current value detected on disk and proposed configurator value. Include units, source locations, affected pins, components and generated files.
3. Choose Import into draft, Apply to project, Review individually or Defer. Show arrows with explicit destinations. Importing changes only the draft. Applying requires a separate review of the actual file changes.
4. Group dependent changes together. Moving an I2C bus should show affected sensors, pin assignments, initialization and wiring reports. Explain why a partial selection would break a dependency and allow the entire group to be deferred.
5. Preview creates, edits, removals and untouched files with line differences. Show backup location and validation results before confirmation. Offer Export to new folder whenever the user prefers an independent copy.

12B. Baseline and conflict rules

Store a versioned snapshot per project and build target. Record stable setting and component IDs, agreed values, source evidence, generator and schema versions, file ownership, exact file hashes and the previous generated text needed for comparison. Share file ownership records across targets that use the same file. A Phase 11 import establishes evidence about existing code without granting permission to overwrite it.

| Change since the last agreement | Proposed decision |
|---|---|
| Neither side changed | Skip the write and preserve timestamps. |
| Only source changed | Offer to import the supported value with its evidence. Preserve custom code. |
| Only the draft changed | Preview regeneration for owned content after checking the current file. |
| Both sides reached the same value | Mark the setting aligned after review. Avoid rewriting equivalent source. |
| Both sides chose different values | Require an explicit choice of source, draft, corrected value or defer. Never choose by timestamp. |
| Different settings changed in the same file | Combine only independently verifiable edits and show the resulting file. |
| A setting disappeared or became dynamic | Keep the prior value for comparison. Ask whether to detach, investigate or defer. |
| No trusted baseline exists | Run a read-only comparison and offer a separate export. Require explicit scope review before adopting existing content. |

Compare normalized values only when units, resolution and meaning are known. Keep byte-level differences visible even when a setting is equivalent. Revalidate merged values against routing, timer, power and component constraints. Two individually valid changes can still compete for one resource.

12C. Ownership and regeneration boundaries

| Content | Allowed behaviour |
|---|---|
| Fully generated file | Replace only when recorded ownership and prior contents match. Treat unrecognised edits as conflicts even inside a generated directory. |
| Shared file | Patch only a uniquely identified managed region with verified boundaries and reviewed contents. Preserve all bytes outside it. Missing, nested or duplicate markers block the patch. |
| User callbacks, custom drivers and entry points | Offer new stubs only at unused paths. Preserve existing implementations and show manual integration instructions when signatures change. |
| Existing build files and editor settings | Show suggested changes separately. Leave unmanaged content untouched. Never silently replace project-wide settings. |
| Obsolete generated file | List as a removal candidate only when unchanged, exclusively owned and unused by other targets. Require explicit selection and backup. |
| Unknown, renamed or externally linked path | Do not infer ownership from a filename. Resolve the mapping or export separately. |

Preserve encoding, byte order mark, newline style and final newline in shared files. Block ambiguous encoding, case-insensitive path collisions, path traversal and writes through links or junctions. Validate all destinations against the selected root, including paths supplied by an imported manifest. Never treat a manifest alone as proof of ownership.

12D. Safe application and recovery

1. Freeze the reviewed draft revision, target, generator inputs and fingerprints of source dependencies and destinations, including paths expected to be absent. Explain that disk comparison cannot see unsaved editor buffers. Ask users to save affected buffers before applying.
2. Stage only the approved changes in an isolated location. Validate the merged configuration, references, file boundaries and resulting differences. Do not execute project scripts during preview. Report any separately requested build check independently.
3. Check available space, permissions and file locks. Create a private, recoverable backup of every affected original, including configuration and ownership records. Record newly created paths and verify backup hashes before the first replacement. Stop if backup verification fails.
4. Prevent overlapping applies to the same project. Recheck the reviewed inputs before committing and each destination immediately before replacement. Abort stale previews, including unexpected new files. Use same-volume temporary files and atomic replacement per file where supported.
5. Maintain a durable operation journal with before and after hashes. Verify written files and rescan affected settings. Commit the updated snapshot only after the selected group succeeds. Keep deferred values and their earlier baselines pending. Never mark an entire shared file as regenerated because one region changed.
6. On failure, restore completed writes in reverse order. Restore or remove a path automatically only if it still matches the transaction output. Preserve intervening user edits and offer a comparison with the backup. Keep the journal until recovery is verified.
7. On restart, detect interrupted operations before another apply. Show completed, pending and uncertain paths with recovery options. Provide Restore previous sync with the same conflict checks. Show backup size and retention controls and protect backups needed for unfinished recovery.

12E. Example workflow

The last sync recorded fan PWM on pin 5 at 40% duty. In VS Code the developer moves the fan to pin 6 and edits a custom callback. In Bench Flasher the user changes duty to 60%. Compare Changes proposes importing pin 6 and exporting 60% after checking that pin 6 supports the selected timer. The callback stays untouched. If the developer also changed duty to 50%, show 40%, 50% and 60% together. Let the user resolve duty or defer the fan group while applying an independent display change.

12F. Delivery order

Start with read-only comparison, conflict review and draft import. Next enable verified whole-file regeneration with backups, interruption recovery and rollback. Add shared-region patches and explicit cleanup only after preservation tests pass. Use the same ownership records for Phase 13 exports and the same comparison workflow for Phase 14 editor integration.

Phase 12 acceptance matrix

| Test | Expected result |
|---|---|
| Compare twice without changes | Produce an empty diff and leave project files and timestamps unchanged. |
| Import a source-only pin change | Update the draft and its evidence without writing source files. |
| Apply a draft-only PWM change | Modify only approved owned content and verify the resulting value. |
| Set equivalent values in different units | Recognise agreement when conversion is exact and preserve formatting. |
| Change the same setting differently on both sides | Show all three values and block unresolved writes. |
| Merge independent changes that collide on one timer | Report the resource conflict before writing. |
| Apply one group and defer another | Keep deferred differences visible on the next comparison. |
| Import a project with no trusted ownership history | Offer read-only review and separate export without overwriting existing files. |
| Edit a generated file manually | Preserve unrecognised edits and require review. |
| Patch a shared file with custom callbacks and Windows line endings | Verify byte-for-byte preservation outside the managed region. |
| Remove or duplicate a region marker | Block the patch and identify the affected file. |
| Disable a component used by another target | Retain shared files and identify the dependent target. |
| Supply a path escape, junction or case collision | Reject the affected operation before any project write. |
| Change a header or create a destination after preview | Invalidate the preview and request a fresh comparison. |
| Cancel before confirmation or fail backup verification | Leave the original project and baseline unchanged. |
| Interrupt a multi-file apply | Detect the journal on restart and recover without claiming partial success. |
| Edit a written file before rollback | Preserve the newer edit and present the backed-up version for review. |
| Restore a completed sync | Recover prior files and baseline together and verify the next comparison. |

PHASE 13 — MODULAR PROJECT EXPORT

- Generate only enabled modules. Use framework-native layouts and build files. A PlatformIO example may include include/board_config.h, include/pin_definitions.h, src/generated/ for drivers and event dispatch, src/user/ for editable callbacks, a small main.cpp and docs/ for reports.
- Include the versioned configuration, ownership manifest, dependency versions, build instructions, wiring CSV, Markdown summary and printable PDF pinout. Preserve existing entry points and avoid duplicate setup or loop definitions.

PHASE 13 DESIGN NOTES — PROPOSED BEHAVIOUR

13A. Export workflow

1. Open Export Project from the configurator or code preview. Show the project name, board and variant, framework, build target, configuration revision and destination together.
2. Choose an output mode below. Default to a new project folder for the first export. Remember preferences per target without reusing a previous overwrite decision.
3. Review modules in a tree. Distinguish explicitly selected modules, required dependencies and optional examples. Selecting a required item shows which features need it. Deselecting it offers to remove the dependent features together.
4. Preview the actual folder tree, generated code, wiring, dependencies and validation results. Label each file as new, managed, user-owned, unchanged or blocked. Link errors to the relevant setting.
5. Freeze the reviewed configuration for generation. If the draft, target or destination changes, refresh the preview. Stage and validate the output before publishing. Route all changes to existing project files through Phase 12.
6. Show the output path, build instructions, editable files and remaining manual steps. Offer Open Folder and Copy Build Command. Phase 14 adds direct editor actions. Export must work without an editor installed.

| Output mode | Deliverable | When to use it |
|---|---|---|
| Complete project | Native build files, one entry point, selected modules, editable hooks, configuration and documentation | Start firmware development in a new folder. |
| Selected modules | Source, headers, required dependencies, integration guide and an optional isolated example | Add features to an existing application that already owns startup and scheduling. |
| Update linked project | Reviewed changes to the existing target using the Phase 12 ownership records | Regenerate after changing the configuration or editing code externally. |
| Documentation only | Pinout, wiring, component inventory and configuration summary with unresolved items clearly marked | Review hardware before the firmware is ready. Leave source and the sync baseline unchanged. |

13B. Module boundaries and dependencies

Each module declares a stable ID, supported targets, public interface, required resources, dependencies, generated paths, initialization steps, runtime service requirements and user extension points. Keep IDs stable across display name changes. Report collisions after converting labels into valid C or C++ identifiers and filenames.

| Module group | Examples | Export rules |
|---|---|---|
| Board and pins | Logical names, active levels, safe startup states, clock and memory selections | Emit only settings supported by the exact target. Preserve physical pin and logical signal names in the wiring report. |
| Inputs and outputs | Buttons, long press, capacitive touch, GPIO, PWM and fades | Keep timing, thresholds and duty units explicit. Share a timer only when routing and timing agree. |
| Buses and peripherals | I2C, SPI, UART, ADC, RTC, Ethernet, SDIO, USB host and DMA | Generate one owner per shared resource. Explain required clock, interrupt and DMA assignments. |
| External components | Sensors, displays, expanders and storage | Reuse the Phase 10 driver selection and create separate state for each physical instance. |
| Events and actions | Conditions, timers, state transitions and callbacks | Preserve Phase 8 rule order and timing. Keep application callbacks in user-owned files. |
| Power and settings | Sleep, wake sources, retained values and persistent storage | Document restore order, fallback values and the resources that must be reinitialized after wake. |
| Diagnostics | Optional logging, self-tests and runtime counters | Keep disabled unless selected. Check for conflicts with application ports and exclude test-only dependencies from production. |

Resolve dependencies before generating files. For example, selecting a display may require its driver and an existing I2C bus. Include the bus once, even if a sensor also uses it. Show the full dependency path for a missing driver or cycle. Block only outputs that depend on unresolved requirements. Never substitute an empty implementation for an unsupported feature.

Define a predictable startup sequence from resource dependencies. Establish safe output levels before enabling actuators, initialize buses before devices and register handlers before dispatching events. Expose initialization failures to user code. Document which functions run in the main loop, a task or an interrupt, and how often the host must service them. A module export must not silently take over the host scheduler.

13C. Framework-specific layouts

Treat build system and framework as separate choices. PlatformIO projects still follow the selected framework's entry point and runtime conventions. Publish support separately for each tested board, framework, build system and output mode.

| Target | Planned output | Integration check |
|---|---|---|
| PlatformIO | platformio.ini, include/, src/generated/, src/user/ and a framework-specific entry file | Build the selected environment with its recorded board options and dependency versions. |
| Arduino sketch | A sketch matching the folder name, supporting source files and a library requirements list | Compile for the selected board options and verify exactly one setup and loop pair. |
| ESP-IDF | Project and component CMake files, component manifests, main/ and applicable configuration defaults | Verify the selected chip, partition layout, component registration and single app_main. |
| Pico SDK | CMake target, board selection, generated sources and explicit SDK library links | Verify the selected board and SDK version without embedding a local SDK path. |
| STM32Cube projects | Initially export an integration module with include paths, initialization hooks and peripheral ownership notes | Preserve Cube-generated startup, clock setup and interrupt handlers. Offer complete projects only for validated templates. |
| Other or partially supported targets | Supported portable modules or documentation with an explicit list of missing integrations | Do not present inspection support as a buildable project. |

13D. Example complete project

For an Arduino application built with PlatformIO, a long press toggles a PWM fan and a display shows its duty cycle. A temperature sensor and the display share one bus. The following paths illustrate the ownership boundaries.

    FanController/
      platformio.ini
      README.md
      .benchflasher/
        configuration.json
        ownership.json
        dependencies.json
      include/
        board_config.h
        pin_definitions.h
        controller.h
      src/
        main.cpp
        generated/
          controller.cpp
          button.cpp
          fan_pwm.cpp
          i2c_bus.cpp
          temperature.cpp
          display.cpp
          events.cpp
        user/
          callbacks.h
          callbacks.cpp
      docs/
        configuration.md
        wiring.csv
        components.csv
        pinout.pdf

Create main.cpp and callback stubs once, then treat them as user-owned. Keep the public initialization and service functions stable so routine configuration changes stay inside generated files. If an interface changes, show the old and new signatures and provide migration steps. A module-only export omits main.cpp and shows exactly where the host calls initialization and periodic service functions.

If the display is removed later, preview removal of its managed driver and unused dependency. Keep the bus for the temperature sensor. Preserve any user-written display callback and flag references that need manual review before building.

13E. Portable output and verification

- Record the configuration schema, generator version, selected target, module IDs, ownership boundaries and relative paths. Use the Phase 12 manifest format. Keep machine-specific paths, private credentials, local backups and editor history out of distributable files.
- Record declared and resolved dependency versions separately, including toolchain and SDK requirements. Use native lock files where available. For offline builds, list which packages are available locally and which are missing. Keep third-party licence notices with redistributed items.
- Generate the README from the selected target. Include prerequisites, working directory, build command, expected artifacts, editable callbacks, initialization order and troubleshooting steps. Identify application, bootloader, partition and OTA images separately when applicable. Only mark an artifact as produced after verifying it exists.
- Generate wiring CSV, component quantities, Markdown summary and printable pinout from the same frozen snapshot. Include board revision, connector labels, signal direction, bus addresses and unresolved connections. Check that every reported signal matches the generated pin definitions.
- Keep file ordering, identifiers and dependency ordering deterministic. Avoid rewriting unchanged files solely to refresh timestamps. Reopening an export through Phase 11 must recover supported settings, module selections and stable IDs.
- Report generation, static validation, compilation and physical testing separately. A successful export does not establish that firmware compiled or ran on hardware. Run a build only when explicitly selected. Never flash a device as part of export.

13F. Delivery order

Start with a complete PlatformIO Arduino project and a module-only export of the same configuration. Verify both in clean folders and exercise regeneration after a user edit. Add documentation-only output and linked updates, then qualify the remaining framework layouts individually. Require a representative build for each combination advertised as buildable.

Phase 13 acceptance matrix

| Test | Expected result |
|---|---|
| Export a single button | Include its required input support without unrelated drivers, diagnostics or libraries. |
| Select two devices on one I2C bus | Generate one bus initialization and two independent device instances. |
| Remove a dependency or introduce a cycle | Identify the affected modules and block incomplete firmware output. |
| Use two labels that map to one identifier | Highlight both labels and require a stable resolution before generation. |
| Export selected modules into a host application | Compile with the host entry point and scheduler intact. |
| Export a complete project for each supported target | Build in a clean folder with exactly one framework entry point. |
| Request an unsupported peripheral on a partially supported board | Explain the limitation and offer only viable outputs. |
| Open a populated destination with unrelated files | Route changes through Phase 12 or offer a new folder. Preserve unrelated files. |
| Edit a callback and regenerate after a timing change | Keep user files byte-for-byte intact and verify the revised project builds. |
| Remove a display while retaining a sensor | Retain the shared bus and preview only obsolete managed files. |
| Export twice from identical inputs | Produce stable source and manifests with no unnecessary rewrites. |
| Move the project to another machine and a path containing spaces | Build with documented dependencies and no references to the original machine. |
| Export with missing offline packages | List missing versions and leave build status unverified. |
| Generate documentation from a partial draft | Mark unresolved wiring and leave firmware and the sync baseline untouched. |
| Compare the pinout, wiring CSV and firmware | Match every selected logical signal to the same physical connection. |
| Interrupt staging or change the draft during preview | Avoid publishing partial or stale output. Preserve the previous project. |
| Reopen the exported folder and rescan | Recover target, module IDs, settings and ownership without duplicate instances. |
| Export without building or flashing | Report only completed checks and leave connected hardware untouched. |

PHASE 14 — VISUAL STUDIO CODE INTEGRATION

- Add Open in VS Code, Open Source at Line and Compare Changes. Support a configurable editor path and a fallback to the system editor or file manager.
- Detect external changes and offer rescan or comparison. Preserve existing .vscode settings, tasks, launch configurations and unsaved work. Do not require VS Code for normal Bench Flasher operation.

PHASE 14 DESIGN NOTES — PROPOSED BEHAVIOUR

14A. Open a project and find the right code

Keep editor actions close to the item being edited. Use a single Open in VS Code action with a small menu for related choices. Show the linked project folder, active build target and last comparison status before sending the user to the editor.

| Starting point | Action | Destination |
|---|---|---|
| Saved projects | Open in VS Code | The selected firmware root, even when the repository contains several projects. |
| Phase 13 export results | Start editing | The successfully published project and its first editable callback or integration guide. |
| Pin, component or event rule | Go to definition or Edit callback | The selected target's definition or user-owned handler. Offer a list when several locations match. |
| Phase 11 finding | Open evidence | The relevant file and line, with separate choices for a macro definition and its use. |
| Build output | Open diagnostic | A verified local source location with line and column when available. Keep the original diagnostic visible. |
| Phase 12 comparison | View diff in VS Code | Labelled copies of the chosen versions. Return to Bench Flasher to resolve conflicts and apply changes. |

For an unsaved draft, offer Export Project or open the internal code preview. Never open an older export as though it contains the current draft. For module-only exports, show the integration guide and leave the host application's entry point untouched.

14B. Editor discovery and launch

- Add an Editor preference with automatic detection, Browse, Test launch and Reset. Show the resolved editor path and distinguish installations when several are available. Start with local Windows folders and offer a new window or reuse of the current window.
- Resolve the editor from trusted user preferences or installed locations. Never take an executable or launch arguments from an imported project. Pass paths as separate arguments without constructing shell commands. Test spaces, Unicode, long paths and shell punctuation.
- Open the selected folder by default. Offer an existing workspace file only as an explicit choice and identify additional roots before opening it. Preserve the editor's trust prompts. Never grant trust, install extensions or start project tasks automatically.
- If the editor cannot launch, retain the project and selection. Offer Retry, Choose editor, Open containing folder and Copy location. Provide the internal viewer for source and comparison. Distinguish a launch request from confirmation that a file opened.
- Keep the basic workflow independent of extensions. Treat remote workspaces, containers and paths without a verified local mapping as unsupported for direct navigation in the first release. Show the original location for manual use.

14C. Reliable navigation between configuration and source

Reuse Phase 11 evidence for imported code. For Phase 13 exports, record a source index connecting each stable configuration ID to its target, relative path, symbol, location, ownership and file fingerprint. Refresh the index after a successful scan or regeneration. Keep navigation metadata separate from permission to modify a file.

1. Resolve the selected item for the active target. Label generated definitions, user callbacks and references separately. Prefer the editable handler for Edit callback and the actual declaration for Go to definition.
2. Check that the path remains within an approved source root and the file still matches its recorded fingerprint. If lines moved, locate the symbol again or offer Rescan. If several candidates remain, show the matching snippets instead of guessing.
3. For diagnostics, resolve relative paths against the recorded build directory. Reject command links and unapproved external paths. If only the file is known, open it without inventing a line number.
4. Provide Find in configuration in the internal source viewer. List matching pins, components and rules for a selected source location. A future optional editor extension could expose the same lookup from VS Code.

14D. Returning from VS Code

Monitor saved changes for the linked project. Combine rapid edits into one review prompt, ignore build outputs and temporary editor files, and check content hashes so a Bench Flasher export does not trigger a rescan loop. Recheck inputs on focus or manual refresh when file watching is unavailable. Stop watching when the project closes.

| Observed state | What Bench Flasher should offer |
|---|---|
| No saved differences | Show the last disk check time. Never claim all editor buffers are saved. |
| Draft differs from the last export | Offer Preview export and identify the revision currently on disk. |
| Saved source changed | Show changed files and offer Rescan, Compare Changes or Later. Preserve the current draft. |
| Both sides changed | Open the Phase 12 three-way comparison with the affected settings selected. |
| Project moved, deleted or inaccessible | Pause monitoring. Offer Locate folder and verify project identity and target before relinking. |
| Review became stale | Disable Apply for the affected changes and refresh the comparison before writing. |

The basic integration sees saved files only. Ask the user to save affected buffers before regeneration. Never force a save, close an editor window or discard changes. When a user chooses Later, retain a visible pending review indicator. A filesystem notification alone must never trigger regeneration, a build, a flash or a device connection.

For external comparisons, let the user choose baseline versus disk, disk versus proposal or baseline versus proposal. Use private temporary snapshots with clear revision labels. Explain that edits to these copies are not applied. Exclude snapshots from monitoring and exports, offer cleanup after review and handle locked copies on a later cleanup pass.

14E. Build and debug setup

- Show the framework, target, expected toolchain, dependency status and build command from Phase 13. Explain which folder to open and which target to select in VS Code. Warn when the editor target cannot be verified.
- Offer optional setup suggestions for PlatformIO, Arduino, ESP-IDF, Pico SDK and STM32 workflows only where supported. Separate required build tools from optional editor extensions. Provide a usable path without extensions.
- Preview suggested tasks, include paths, debug profiles and extension recommendations individually. Default to a setup guide. Create or update workspace files only after explicit selection through Phase 12. Preserve comments, existing task labels, custom launch profiles, unrelated settings and user-level preferences. If a safe merge cannot be verified, provide a snippet for manual integration.
- Keep local executable paths, credentials and device identifiers out of shared templates. Do not guess a debug probe or serial port. Explain how to release a port held by the monitor before an upload. Never terminate an external editor process to free a resource.

14F. Example workflow and delivery order

Export the Phase 13 fan controller and open its user callback in VS Code. Add a custom long-press action and save. Return to Bench Flasher, review the changed callback and adjust PWM frequency in the configurator. Preview the generated timer changes while keeping the callback intact. If the same frequency also changed on disk, resolve the conflict in Phase 12. After regeneration, follow a build diagnostic back to the correct source line and verify the custom action remains unchanged.

Deliver local folder launch and fallback actions first. Add source navigation and diagnostics next, followed by saved-change monitoring and comparison. Qualify optional workspace setup independently for each supported framework. Defer extension-based features such as unsaved-buffer awareness until a separate integration can verify editor state.

Phase 14 acceptance matrix

| Test | Expected result |
|---|---|
| Open a repository with several firmware roots | Open only the selected project unless the user explicitly chooses a workspace. |
| Export a complete project and a module-only project | Navigate to the editable callback or integration guide appropriate to each output. |
| Open a draft newer than its export | Identify the older on-disk revision and offer preview or export. |
| Select a missing editor or remove it after setup | Keep the project usable with internal navigation and folder fallback. |
| Launch from a path with spaces, Unicode and shell punctuation | Pass the intended path intact without interpreting it as a command. |
| Import a project specifying a custom editor executable | Ignore the project-supplied launcher and retain trusted preferences. |
| Select an event with several handlers | Show target-specific candidates and distinguish generated code from editable callbacks. |
| Move a definition after indexing | Resolve the new position or request a rescan without jumping to an unrelated line. |
| Follow a relative compiler diagnostic | Resolve it from the build directory and open the verified file and location. |
| Encounter an external path or command link in build output | Keep the diagnostic readable without executing it or opening an unapproved file. |
| Save several files rapidly or regenerate from Bench Flasher | Group external changes and avoid repeated prompts for the app's own writes. |
| Leave an unsaved editor buffer open | Describe disk-only visibility and request a save before applying affected changes. |
| Change one setting in both applications | Show all three values and require a Phase 12 decision. |
| Edit source while an external diff is open | Invalidate stale approval and keep snapshot edits separate from project files. |
| Decline workspace setup or encounter custom tasks | Preserve existing editor files and offer manual instructions. |
| Move a project or lose file notifications | Offer verified relinking or manual refresh without losing draft changes. |
| Open a project with a connected board | Leave builds, flashing, serial sessions and debug probes untouched. |

PHASE 15 — MIGRATION, TEMPLATES AND HISTORY

- Save reusable hardware and behaviour templates. Compare board profiles and project revisions. Suggest compatible pin and peripheral remapping when changing controllers.
- Preserve logical names and event references. Flag voltage, boot pin, timing, memory and peripheral incompatibilities. Preview the migration and require approval before applying it.
- Maintain configuration history, named snapshots and restorable backups. Allow exporting a migrated copy while retaining the original project.

PHASE 15 DESIGN NOTES — PROPOSED BEHAVIOUR

15A. Migrate a project to another board

1. Choose Migrate from the active draft, a saved revision or a named snapshot. Show the source board, package, framework, build target and pending edits. Offer to include unsaved configuration changes in a named snapshot. Identify source files that have changed since the last Phase 12 comparison.
2. Choose the destination board, exact variant, framework and build environment. Compare capabilities side by side. Distinguish a board revision change from a framework change or a move to another controller family. Explain which differences require rewiring, software changes or further hardware information.
3. Open a candidate draft with the source and destination pinouts linked by logical signal. Selecting a signal highlights both physical connections, its component, dependent rules and any resource conflicts. Keep the original project open and unchanged.
4. Review suggested mappings, lock preferred assignments and recalculate remaining choices. Show which previous suggestions changed and why. Allow an incomplete migration to be saved as a draft with outstanding decisions.
5. Preview the wiring changes, module and dependency differences, affected callbacks, memory estimates and unresolved items. Require explicit approval before creating the migrated project. Default to a new folder with an independent project identity and a reference to the source revision.
6. Generate through Phase 13. Use Phase 12 for any changes to an existing destination. Never reuse the source project's write permissions, sync baseline or editor link for a new copy. Offer to open the new project through Phase 14 only after successful export.

15B. Mapping decisions and compatibility

Preserve stable logical IDs across a migration so a button can move to another pin without breaking its long-press rule. Map by required behaviour and electrical characteristics. Equal pin numbers or matching header labels alone are insufficient evidence.

| Resource | Compare before proposing a mapping |
|---|---|
| GPIO and wiring | Exposed contacts, direction, voltage compatibility, pull resistors, active polarity, reset state, boot straps and reserved pins. |
| Analog and touch | Input range, reference, attenuation, resolution, touch capability and calibration requirements. Flag raw thresholds that need new measurements. |
| PWM and timers | Frequency, duty units, resolution, shared timer constraints, channel count and achievable timing error. Show requested and achievable values together. |
| Buses and peripherals | Complete signal groups, alternate functions, instance availability, addresses, chip selects, clock sources, interrupts and DMA routes. |
| Memory and storage | Flash, RAM, external memory, partitions, OTA image space, persistent key types and schema compatibility. Label estimates and unknowns separately from measured build sizes. |
| Power and behaviour | Wake sources, retained state, safe startup outputs, timing assumptions and event dependencies. |
| Framework and libraries | Driver availability, pinned versions, generated interfaces, build flags and custom code that uses board-specific APIs or literal pin numbers. |

Apply hard constraints first. Reserve locked assignments, then solve shared resources together before ranking alternatives. Prefer verified routes that preserve wiring and minimize changes to existing behaviour. Use stable ordering for equivalent candidates. Explain rejected alternatives and identify the smallest known conflicting group when no complete mapping is found. Distinguish incomplete search from a proven incompatibility.

| Review status | Required action |
|---|---|
| Compatible | Show evidence and include in the approval preview. |
| Rewire | Show old and new connector contacts and require acknowledgement. |
| Adapt | Present the proposed change in units, timing, driver or behaviour for explicit selection. |
| Unknown | Identify missing board data, calibration or code review. Preserve the unresolved requirement. |
| Blocked | Explain the incompatible requirement. Offer another target, an explicit redesign or removal of the affected feature with its dependents. |

Keep independent documentation and draft saving available. Block a complete firmware export while required mappings remain unresolved. Never silently replace capacitive touch with a digital input, reduce timing precision or disable a safety condition. Migrating settings definitions must never copy live device values or erase storage.

15C. Reusable templates

Offer Save as template for a complete configuration or a selection of components, signals and rules. Preview everything the selection depends on. Let users include required resources or expose them as named inputs that must be bound when applying the template.

| Template type | Example | Binding on reuse |
|---|---|---|
| Hardware | Display and temperature sensor sharing one I2C bus | Select an existing bus or allocate a compatible instance and verify addresses. |
| Behaviour | Long press toggles a fan and a second press cancels a timer | Bind a button event, a PWM output and timing parameters to compatible project objects. |
| Combined subsystem | Temperature-controlled fan with a manual override | Map the sensor, fan, limits, failure action and override rules as one group. |
| Board starter | A known board revision with reserved pins and project defaults | Verify the exact board profile or enter the migration review before applying. |

- Record template ID, version, description, schema, source profile, required capabilities, parameter types, units, ranges, defaults, dependency versions and editable placeholders. Distinguish fixed wiring from portable signal requirements.
- Keep credentials, local paths, serial numbers, device readings, personal history and source ownership records out of reusable templates. Treat imported templates as data. Validate the schema and references before preview without running scripts or installing packages.
- Assign fresh instance IDs on each insertion and rewrite internal references together. Require explicit binding for external references. Offer rename, reuse or cancel for collisions. Recheck addresses, timers and pin ownership before merging.
- Record the applied template version and local overrides. Updating the library must leave existing projects unchanged. Compare the original template, local instance and proposed version before accepting updates. Let users detach an instance while preserving its current configuration.

15D. History, comparison and recovery

Keep configuration revisions, named snapshots and file backups distinct in the History view. Show what each entry can actually restore before the user makes a choice.

| Record | Captured content | Restore behaviour |
|---|---|---|
| Saved revision | Configuration, target, template versions, dependency references, validation results and parent revision | Open a preview or restore as a new draft without discarding later history. |
| Named snapshot | A pinned revision with a user label, notes and optional migration report | Compare against any revision or start a separate project from that point. |
| Phase 12 backup | Verified file contents and ownership records for a specific write operation | Use the existing recovery workflow and check for subsequent user edits before restoring files. |

- Record meaningful checkpoints on save and before approved migrations, template updates and restores. Avoid duplicate entries for unchanged saves. Keep failed operations separate from successful revisions.
- Compare revisions by stable ID. Group changes by board, wiring, peripherals, behaviour, components and dependencies. Distinguish a renamed signal from a removed and recreated one. Provide a printable old-to-new wiring table and a list of manual follow-up steps.
- Restore configuration into a preview first. Show differences from the active draft and current disk state. Preserve unsaved work before replacing the draft. Restoring an older configuration must not rewind source files, install old packages or mark current source as synchronized.
- Verify snapshot integrity and schema compatibility. Upgrade a copy when a supported conversion exists. Keep the original readable and explain unavailable board profiles, missing dependency versions or unsupported fields. Never claim an exact build can be reproduced from configuration alone.
- Show local storage use and configurable retention. Preview cleanup, protect named snapshots and recovery dependencies, and preserve the baseline needed for template comparisons. Keep history private unless the user deliberately exports it.

15E. Example migration

Move the Phase 13 fan controller to a board with different I2C pins and fewer PWM timer choices. Lock the manual override button to the connector used by the enclosure. Propose a complete bus route for the display and sensor, then show the available fan frequency and duty resolution. If the locked button prevents a valid route, explain the conflict and offer alternative wiring without unlocking it automatically.

Save the original as a named snapshot. Approve the revised wiring, retain the long-press rule and flag any board-specific callback for review. Export to a new folder with a wiring change sheet. Later, reuse the fan subsystem in another project by binding its sensor and override inputs. Compare both revisions without changing either project's source files.

15F. Delivery order

Start with revision storage, named snapshots and read-only comparison. Add same-family migration and independent copy export, then template creation, insertion and version review. Expand cross-family and framework migration only for verified capability combinations. Test recovery and preservation of custom code at each stage.

Phase 15 acceptance matrix

| Test | Expected result |
|---|---|
| Start from an unsaved draft and cancel migration | Preserve the draft, source folder and active project link. |
| Select a generic chip with several board variants | Request the missing variant before claiming a physical mapping. |
| Move a button to another pin | Retain the logical ID, event bindings and long-press timing. |
| Lock a pin needed by a peripheral group | Keep the lock and explain alternatives or the unresolved group. |
| Route two devices sharing one bus | Allocate one valid bus and check both device addresses. |
| Target an incompatible voltage or reserved boot pin | Flag the wiring problem before approving firmware generation. |
| Lose touch support or PWM precision | Require a reviewed redesign or explicit adaptation. |
| Change framework with a board-specific callback | Preserve the original code and identify manual integration work. |
| Change storage layout or reduce OTA space | Flag compatibility and capacity risks without accessing hardware. |
| Export a migrated copy | Preserve original files, history and sync baseline. Give the copy its own identity. |
| Insert a behaviour template twice | Allocate independent IDs and preserve references within each instance. |
| Apply a template with a missing input or conflicting resource | Request binding or correction before merging the affected group. |
| Update a template with local overrides | Show competing changes and preserve overrides until explicitly resolved. |
| Import an unsupported or malformed template | Explain the issue without executing content or changing the draft. |
| Compare a renamed signal across revisions | Show the rename and related wiring changes without a false deletion. |
| Restore an older snapshot after a VS Code edit | Create a new draft revision and leave the edited file untouched. |
| Open a damaged or newer snapshot | Preserve the original and report recovery or compatibility limits. |
| Clean up history during an incomplete recovery | Protect named snapshots, required comparison records and recovery backups. |

PHASE 16 — LIVE INSPECTION AND OFFLINE SIMULATION

- Extend the versioned diagnostic protocol with capability discovery for button and touch events, PWM settings, sensor streams, peripheral state and event traces. Support graphs, timestamped capture and CSV export.
- Provide a clearly labelled offline logic simulator for button timelines, sensor inputs, threshold crossings and state transitions. Keep simulated data separate from physical measurements. Simulation must never send device commands.
- Require matching firmware and an explicit connection for live operations. Distinguish temporary runtime changes from saved configuration and firmware generation.

PHASE 16 DESIGN NOTES — PROPOSED BEHAVIOUR

16A. Inspection workspace

Extend the Live test area with a resizable inspection window. Put the signal list beside a shared timeline and show details for the selected sample or event below it. Keep the operating mode, data source, board, configuration revision and session state visible even when panels collapse.

| Mode | Source | Available actions |
|---|---|---|
| Live inspection | Explicitly connected, compatible diagnostic firmware | Subscribe to supported signals, inspect events and record observations. Temporary controls require a separate enable step. |
| Recorded playback | An immutable capture from a previous session | Seek, pause, filter and inspect what was recorded at the time. No device connection. |
| Offline simulation | A frozen configuration and a scenario of supplied inputs | Step through rules, vary inputs and check predicted outputs against expectations. No device connection. |

Open disconnected. Keep playback and simulation independent of the serial transport, including port discovery, reconnect timers and queued commands. Before leaving live mode, finish or cancel pending operations, release temporary overrides where possible and close the inspection connection. Report any unconfirmed device state. Returning to Live requires a new explicit connection.

16B. Live connection and capability discovery

1. Select the target, expected firmware build and port. Check whether the monitor, uploader or another session owns the port. Offer a deliberate handoff without interrupting a build, flash or external process.
2. After Connect, use the existing versioned diagnostic protocol to identify the device, protocol version, firmware build, active configuration fingerprint and session ID. Compare against the selected deployed revision. A newer unsaved draft must never relabel readings from older firmware.
3. Require a verified match before starting inspection. On mismatch, show expected and reported values and offer to select the matching snapshot. If older firmware cannot establish compatibility, explain which capability is missing. Never flash firmware automatically.
4. Discover available signals, stable IDs, units, ranges, read or control permissions, sample rate limits, event types and supported override expiry behaviour. Enable only advertised capabilities. Show why a signal is unavailable instead of substituting zero.
5. Negotiate subscriptions within device and transport limits. Report requested and effective sample rates, missed records and stale values. Distinguish a display pause from stopping capture and from stopping a device operation.
6. On reset, timeout or disconnect, invalidate the session, mark cached readings stale and discard queued writes. Ignore replies from earlier sessions. Reconnect only on request and repeat discovery without restoring overrides.

16C. Signals, traces and temporary controls

| Group | Inspect | Interpret carefully |
|---|---|---|
| GPIO and buttons | Raw level, accepted edge, debounce interval, gesture, hold and repeat events | Show rejected edges separately from accepted input events. |
| Capacitive touch | Raw reading, baseline, threshold, hysteresis and active state | Identify calibration periods and unavailable samples. |
| PWM and timers | Requested duty, applied register value, configured frequency, resolution and timer sharing | A firmware setting does not verify the waveform at a physical pin. |
| Sensors and buses | Value, unit, sample age, device address, transfer status and error counters | Separate passive reports from active probes such as an I2C scan. |
| Rules and actions | Trigger, condition result, branch, scheduled timer, action result and state transition | Link each trace to its rule and source revision. Distinguish skipped, failed and unobserved actions. |
| Power and memory | Sleep requests, wake reason, reset cause and available memory counters | Mark gaps during sleep or reset. Never infer current consumption from software state. |

Start read-only. Require an explicit action for an active probe or output change. Before applying an override, show the physical pin, logical function, current and requested values, units, affected channels, expiry and release behaviour. Check both project constraints and firmware limits. Block reserved resources, conflicting owners and controls without a verified device-side timeout and fallback.

Associate every command with the session and a request ID. Show pending, acknowledged, rejected, expired or unknown status. Never retry a toggle automatically after a lost reply. Read back the applied state when supported. Provide Release overrides and distinguish confirmed release from an unreachable device. Host disconnection alone cannot guarantee output state.

Keep runtime changes out of saved settings, generated source and device storage. Offer Copy to draft for compatible tunable values with a reviewed difference and normal validation. Never copy a transient output level into a startup setting by default.

16D. Capture, graphs and recorded playback

- Let users pin signals, select units, zoom, add markers and measure time between cursors. Align digital edges, analog traces and rule events on one timeline. Link a selected event to Phase 8 logic and Phase 14 source evidence when the matching revision is available.
- Record session metadata, stable signal IDs, units, sequence numbers, device timestamps when available, host receipt times and quality flags. Mark clock resets, missing samples and rate changes. Do not draw continuous lines across gaps or imply precision beyond the source clock.
- Use a bounded display buffer and a separate recording limit. Show elapsed time, estimated storage use and dropped records. If storage fills, stop recording visibly and retain the readable portion. Graph downsampling must preserve the original recorded values.
- Save a versioned capture with a signal dictionary and revision references. Export selected intervals to CSV with explicit source mode, timestamps, units, quality and event IDs. Exclude credentials and raw serial payloads by default.
- Playback reproduces the recorded sequence without executing rules. To test a different configuration, create a separate simulation scenario from selected recorded inputs. Keep observed outputs as comparison evidence only. Flag missing inputs, unit mismatches and ambiguous signal mappings before running.

16E. Offline logic simulator

Extend the Phase 8 step-through preview using the same event ordering, timing rules, units and validation as generated firmware. Run against a frozen draft or Phase 15 snapshot. A scenario records the configuration revision, initial state, input timeline, expected outcomes, timing tolerances and any random seed used for repeatable noise.

1. Choose input sources per signal. Provide editable button press and release times, bounce patterns, touch samples, sensor ramps, threshold crossings, bus failures and wake events. Choose raw samples or accepted events explicitly to avoid applying debounce twice.
2. Define initial timer state, retained settings and sensor availability. Keep simulated storage in memory and reset it on demand. Mark unspecified inputs unknown unless the configuration defines a default.
3. Run with a virtual clock. Support pause, single event, next timer, run to cursor, breakpoint on a rule or state change, and restart. Rewind by restoring a checkpoint and replaying inputs. Limit runaway event loops and show the responsible rule chain.
4. Inspect each transition with its input, previous state, condition values, selected branch, scheduled work and predicted output. Represent unsupported callbacks or hardware effects as unknown. Allow explicit scenario assumptions and list them in the result.
5. Check expected values, event counts, ordering, timing windows and forbidden actions. Report pass, fail or inconclusive per check. Missing evidence must never count as a pass. Highlight the earliest divergence with links to the responsible rule and input.
6. Run the same scenario against two revisions or a migrated board. Match logical IDs and review changed units or capabilities. Save results separately from the original capture and configuration.

Limit simulation claims to modeled logic. Electrical compatibility, physical touch sensitivity, actual PWM waveforms, bus timing, power consumption and hardware reliability still require separate verification. Never present predicted results as measurements.

16F. Example and delivery order

Use the Phase 13 fan controller. Start with the fan off and hold the simulated override button just below, exactly at and just beyond its configured long-press threshold. Check the configured boundary rule and verify a qualifying hold toggles the fan only once when repeat is disabled. Raise the temperature across the configured limit, then inject a missing sensor reading. Check the configured priority and failure action rather than assuming a particular fan speed.

Record the same inputs on a compatible board. Replay the capture, then run its inputs against a revised threshold in a separate simulation. Compare the first differing event and verify the original recording remains unchanged. Report configured PWM duty separately from any external waveform measurement.

Deliver read-only discovery and inspection first. Add capture and playback, then deterministic scenarios and revision comparisons. Enable temporary controls only for targets with verified release and timeout behaviour. Publish a per-target matrix separating compiled support, simulated cases and physical test results.

Phase 16 acceptance matrix

| Test | Expected result |
|---|---|
| Start simulation with no serial driver or board | Run the scenario without creating a transport or issuing device commands. |
| Select a busy port or incompatible firmware | Explain the conflict and leave live operations disabled. |
| Inspect a deployed revision while a newer draft exists | Label readings with the deployed revision and show the draft difference. |
| Connect firmware with partial capabilities | Show supported signals and explicit reasons for unavailable controls. |
| Exceed the available streaming rate | Show the negotiated rate, sequence gaps and stale values. |
| Reset the board during capture | Mark the discontinuity and reject delayed replies from the old session. |
| Request an override beyond limits or without device expiry | Block the request before sending it. |
| Lose a toggle acknowledgement | Show unknown status without repeating the toggle. |
| Disconnect during an override | Verify device-side expiry on a physical target and distinguish unconfirmed host state. |
| Switch from live inspection to playback | Close the live session and verify no replayed event reaches hardware. |
| Fill recording storage | Preserve readable data and report the incomplete capture. |
| Export an interval containing missing samples | Preserve timestamps, units, source labels and gaps in CSV. |
| Replay a capture against a changed project | Keep recorded observations intact and require explicit mapping for a new simulation. |
| Compare raw bounce samples with accepted edges | Apply input filtering exactly once and show the accepted gesture sequence. |
| Test a timer boundary and simultaneous events | Match the earlier phases' ordering rules across repeated runs. |
| Reach an unsupported callback or missing input | Mark dependent checks inconclusive and identify the missing evidence. |
| Trigger a zero-delay event cycle | Stop at the execution limit and identify the cycle without freezing the interface. |
| Rewind and repeat a seeded scenario | Reproduce the same transitions, event times and results. |
| Compare two snapshots with different thresholds | Highlight the first divergent event without changing either snapshot. |
| Copy a live tuning value into a draft | Preview only the selected setting and leave firmware and persistent storage unchanged. |

PHASE 17 — CUSTOM MCU AND BOARD DESIGNER

Priority — High. Extends the Phase 15 migration workflow.

1. Start from a verified MCU and exact package, duplicate an existing board profile or import a versioned definition. Keep custom revisions separate from built-in profiles. For a new MCU, record manufacturer references, package pins, memory, clocks, capabilities and supported generator adapters. Keep unverified combinations inspection-only.
2. Draw connectors and headers in physical order. Map contacts to package pads, logical signals, supply rails, grounds and unconnected positions. Show orientation, pin one and top or bottom view. Permit several exposed contacts on the same electrical net without counting them as independent GPIOs.
3. Define crystal and oscillator sources, external flash and RAM, regulators, power domains, onboard LEDs, buttons, displays and fixed peripherals. Reserve boot, programming and debugging connections. Explain which constraints come from the MCU and which come from board wiring.
4. Validate against the selected package and framework. Review a pinout, resource map, source references and unresolved assumptions before publishing a local board revision. Import and export portable definitions without executing scripts.
5. Pin projects to the selected profile revision. Compare newer revisions and migrate deliberately. Never silently change the wiring in existing projects.

Acceptance — Create a custom ESP32-S3 board, expose one signal on two headers and reserve a display bus. Reject an invalid pad and conflicting assignment. Reopen the exported profile on another machine and verify the same connector ordering, reservations and memory settings.

PHASE 18 — VARIABLES, REUSABLE FUNCTIONS AND TASK MANAGEMENT

Priority — High. Builds on Phase 8 rules and Phase 9 persistence.

18A. Variable manager

- Support Boolean, bounded integer, floating-point, fixed-point, string, enum and fixed-size array values where the target allows them. Specify scope, units, initial value, constraints, reset policy and persistence. Include global, component, function and state-machine scopes.
- Add calculated variables with an expression editor, dependency view and Where used search. Validate types, dimensions, bounds, conversions, division by zero and circular references. Show RAM and storage costs.
- Display current values only for supported live sessions. Route permitted runtime edits through Phase 16 controls and require a separate reviewed action to change defaults.

18B. Function editor

- Create reusable visual functions with typed parameters, return values, local variables, branches, actions, non-blocking waits and error paths. Allow an explicit user-owned C/C++ implementation with a documented signature.
- Distinguish immediate calls from long-running operations. Define completion, cancellation, timeout, cleanup and re-entry behaviour. Show the call graph, generated source links and resource ownership. Reject unbounded recursion and blocking calls in restricted contexts.
- Provide examples such as ReadTemperature, UpdateDisplay, StartMotor, StopMotor and EmergencyShutdown. Document required external protection for physical equipment. Software examples alone cannot establish a hardware safety function.

18C. Scheduler

- Configure periodic, one-shot and background tasks. Show deadlines, priority, stack budget, allowed CPU cores, shared resources, dependencies, watchdog supervision and missed-run policy. Expose RTOS-specific controls only for verified targets.
- Display planned execution on a timeline. Overlay measured durations and missed deadlines when available. Keep estimates separate from actual measurements. Flag overlapping resource ownership, starvation risks and unsupported task combinations.

Acceptance — Invoke a shared function from two events, rename a referenced variable and trace the result. Test invalid array access, a cyclic expression, cancellation during a wait, timer rollover and a missed deadline. Compile a cooperative example on a constrained target and an RTOS example on a supported target.

PHASE 19 — COMMUNICATION PROTOCOL DESIGNER

Priority — High. Bind protocol endpoints to Phase 9 peripherals and Phase 18 variables.

| Protocol | Configuration and tests |
|---|---|
| UART and RS485 | Frames, delimiters, escaping, direction control, addressing, turnaround and timeouts. Test fragmented and back-to-back messages. |
| Modbus RTU and TCP | Roles, coils, register maps, address conventions, signedness, word order, polling and exceptions. Test invalid ranges and unavailable devices. |
| CAN and CAN FD | Message IDs, filters, signal positions, scaling, byte order and bus timing. Test overlapping fields, unknown IDs and unavailable transceivers. |
| MQTT | Broker profiles, topics, payload mappings, subscriptions, reconnect and retained-message handling. Test duplicates and stale deliveries. |
| HTTP | Endpoints, request fields, response parsing, status handling and bounded retries. Test partial responses and timeouts. |
| BLE | Services, characteristics, permissions, notifications and connection events. Test disconnect and unavailable properties. |
| ESP-NOW | Peer definitions, message versions and field layout. Test missing peers and incompatible payload versions. |
| USB | Supported CDC, HID and other verified classes, endpoints and role selection. Test enumeration and conflicting USB ownership. |

Start with framed serial and Modbus, then qualify other adapters independently. Provide a message preview, offline parser, recorded frames and mappings from received fields to variables and events. Let actions construct outgoing messages. Validate lengths, ranges and permissions before dispatch. Bound buffering and retries. Require explicit handling of stale, repeated and malformed commands. Keep credentials in provisioning references and redact captures.

Acceptance — Replay known valid and invalid frames without a transport. Verify the same decoded fields on a supported bench setup. Confirm malformed or duplicate control messages cannot accidentally repeat an action. Record unsupported protocol and board combinations in the matrix.

PHASE 20 — ADVANCED SENSOR CALIBRATION AND MEASUREMENT

Priority — High. Extend the component and live inspection editors.

- Build a processing view from raw sample through scaling, calibration, filtering and unit conversion to the published value. Show intermediate values, sample rate, latency and threshold behaviour. Record the selected processing order.
- Support two-point and multipoint calibration, linear and nonlinear curves, lookup tables, interpolation and explicit out-of-range policy. Preview the fitted curve, residuals, valid range, reference units and uncertainty where known.
- Offer moving average, median and low-pass filters with memory and delay estimates. Flag disconnection, saturation, stale data and implausible readings. Preserve quality flags through expressions and rules.
- Version calibration records by sensor instance, board revision, reference equipment and date. Compare, restore or invalidate a record after replacing a sensor. Preview changes offline before explicitly writing supported settings.

Acceptance — Use reference samples with known results. Test duplicate calibration points, boundary values, noise, sensor loss and replacement. Compare generated calculations against the reference within declared tolerances. Verify a prior calibration remains recoverable.

PHASE 21 — INTEGRATED HARDWARE DEBUGGING

Priority — Medium. Deliver separately from normal serial diagnostics.

- Maintain a tested matrix of SWD and JTAG targets, ST-LINK, J-Link and compatible probes, supported GDB servers and launch profiles. Start with one verified board and probe pair. Support VS Code handoff before a full integrated debugger.
- Select the exact probe, target, executable, symbols and build revision. Check target identity and shared pin ownership. Explain whether attachment will halt or reset the device. Never initiate flashing or reset merely by opening the debugger.
- Provide source breakpoints, step into, step over, continue, call stack, variable watches, register and memory inspection, reset cause and fault context. Identify optimized-out values and unavailable symbols. Keep inspection read-only by default and flag reads with known side effects.
- Coordinate with flashing and live inspection. Warn about watchdogs and active outputs before halting. Define disconnect behaviour and report an unknown target state after probe loss. Close only tools started by the current session.

Acceptance — Reject mismatched symbols, resolve a breakpoint to the matching source, inspect a known variable and capture a controlled test fault. Verify probe contention, detach and reconnect on designated hardware without accidental reflashing.

PHASE 22 — WIRING DESIGNER AND ENGINEERING DOCUMENTATION

Priority — High. Extend Phase 13 reports using the same configuration snapshot.

- Draw interactive component-to-controller connections, named nets, connector contacts, cable labels, shared buses and power distribution. Cross-select a wire, package pad, component or code definition. Separate manual layout edits from electrical changes.
- Check supply compatibility, missing ground references, connector orientation, conflicting outputs, unassigned terminals and incomplete power budgets. Show unverified external circuitry explicitly.
- Produce printable assembly instructions, wiring tables, connector schedules, power diagrams, a bill of materials with quantities, datasheet references and revision differences. Export SVG and PDF with legends, orientation and revision labels.
- Evaluate optional KiCad exchange as a later deliverable. Start with explicit symbol and net mappings, preview unmatched fields and preserve existing design files. Do not claim complete schematic or PCB verification.

Acceptance — Move a shared bus and compare the old and new drawings, cable list and firmware definitions. Verify quantities, readable print layout and consistent pin labels. Moving an illustration alone must leave generated firmware unchanged.

PHASE 23 — FIRMWARE RELEASES, DEPLOYMENT AND PRODUCTION MANAGEMENT

Priority — High. Link Phase 13 build profiles, Phase 15 revisions and the existing programming tools.

1. Create a release from a verified build. Record version, build ID, source and configuration revisions, target compatibility, dependencies, build profile, release notes and artifact hashes. Keep previous releases immutable.
2. Label each artifact by role, destination, offset or partition and compatible update route. Distinguish application, bootloader, partition table, merged image, OTA image and vendor package. Permit browsing all available images while explaining incompatible selections.
3. Use supported vendor tools and key references for signing and secure provisioning. Keep private material outside project exports, logs and release history. Review irreversible provisioning operations separately from ordinary programming.
4. Preview device identity, current firmware, intended release and recovery options before deployment. Support a designated pilot device before a batch, explicit cancellation, per-device results and a configurable stop-on-failure policy.
5. Track device serial numbers, firmware associations, OTA and wired update history, verification, retries and rollback outcomes. Distinguish transfer success from verified startup. Offer rollback only when bootloader, version policy and persistent settings are compatible.

Acceptance — Build development and production variants, reject an incompatible OTA image and verify the running build after reboot. Interrupt a disposable batch, resume only unresolved devices and confirm no duplicate production records. Test both supported rollback and an explicitly unavailable rollback path.

PHASE 24 — CUSTOM DRIVER DEVELOPMENT AND EXTENSIBILITY

Priority — Medium. Phase 10 provides declarative profiles first.

- Provide a wizard for manufacturer, model, electrical requirements, terminals, protocols, libraries, initialization parameters, functions, events, actions, settings, examples, documentation and licence information.
- Define versioned driver interfaces for initialization, periodic service, data quality, error reporting, cancellation, resource release and optional simulation. Declare memory, timing, framework and board requirements.
- Provide profile validation, example projects, compatibility reports and an offline test harness. Support portable packages with dependency and integrity records. Track installation, updates, rollback and references from existing projects.
- Keep declarative data separate from executable extensions. Import and preview must never run code. Any future executable extension requires a separate trust decision, declared access, isolation, disable and removal controls. Defer executable extensions if those boundaries cannot be enforced.

Acceptance — Create a sensor profile, export it, import it into a clean workspace and build a supported example. Reject invalid references and incompatible interface versions. Verify that a disabled or missing extension preserves the project and offers inspection without executing it.

PHASE 25 — PERFORMANCE, ACCESSIBILITY, STABILITY AND RELEASE QUALIFICATION

Priority — Essential throughout development and before release.

| Area | Qualification work |
|---|---|
| Performance | Establish baseline hardware and small, medium and large fixtures. Record startup, project open, scan, generation, graph redraw, peak memory and cancellation latency. Set measurable budgets before accepting a release candidate. |
| Long-duration operation | Run extended serial recording, reconnect, repeated builds, simulation batches and project switching. Track memory growth, file handles, dropped samples and orphaned background processes. |
| Accessibility | Complete a project by keyboard, verify focus order, labels, shortcuts, high contrast, both themes, text scaling and non-colour status cues. Check screen-reader access and a list alternative to graphical editing. |
| Recovery | Exercise disk-full, permission loss, process interruption, stale locks, corrupted settings, missing tools and disconnected devices. Verify rollback and recovery without losing user work. |
| Windows installation | Test clean install, offline tools, upgrade from supported versions, repair, interrupted update and uninstall. Preserve projects, user-owned SDKs, custom paths and preferences. Check tool update detection after restart. |
| Regression | Repeat the board and framework matrix below. Include the packaged executable, legacy projects, new workspace layouts and a machine without development tools preinstalled. |

Before each release, record thresholds, test duration, environment and responsible reviewer. Compare with the previous accepted build. Investigate regressions, repeat failed cases and publish remaining limitations. Block release for data loss, unintended hardware operations, broken recovery or unsupported verification claims.

END-TO-END ACCEPTANCE CHECKS

- Configure a button, PWM output and event rule, export the project, compile it, edit a user callback in VS Code, reopen the folder, change a timing setting and regenerate. Verify the callback remains byte-for-byte intact and the project still builds.
- Import a third-party project with multiple environments, conflicting assignments and a runtime-selected pin. Verify source links, environment isolation, unresolved findings and zero changes during scanning.
- Verify that cancelling a preview leaves the project unchanged, repeated generation produces no unnecessary differences, and a failed write can be restored from backup.
- Exercise representative controllers from different families. Record which features were compiled, simulated or verified on physical hardware.

END-TO-END TEST PLAN — PROPOSED COVERAGE

A. Coverage inventory

Use the board catalogue in scripts/mcu_devices.py and scripts/mcu_extra.py as the starting inventory. The current planning baseline contains 30 profiles. At each release, enumerate actual board IDs, variants, declared frameworks, build environments and supported output modes. Compare that inventory with the previous release. Flag missing test rows, newly disabled features and removed profiles for review. Retain historical results against their original versions.

Create a separate result for each board, framework, feature and verification method. Run catalogue checks on every profile, including those with limited generation support. Compile every advertised buildable combination. For unsupported combinations, verify that the interface explains the limitation and prevents misleading output. Keep proposed future devices outside the supported count until a profile exists.

| Controller group | Profiles in the baseline | Additional checks per profile where applicable |
|---|---|---|
| ESP8266 | NodeMCU v2 | Header aliases, boot restrictions, memory limits, serial upload and OTA image selection. |
| ESP32 | DevKitC V4 | Reserved pins, ADC and touch mapping, PWM resources and partition selection. |
| ESP32-S3 | DevKitC-1 N8, N8R8, N16, N16R2, N16R8 and N32R8V | Test each memory variant independently. Compare generated flash and PSRAM settings, reserved signals, partition bounds and live memory reports. Exercise Arduino and ESP-IDF wherever offered. |
| Other ESP32 variants | S2 Saola-1, C3 DevKitM-1 and C6 DevKitC-1 | Verify target selection, toolchain, pin restrictions and available touch, USB and peripheral options independently. |
| AVR | Uno R3, Nano Classic, Mega 2560 and Pro Mini 16 MHz | Analog aliases, timer sharing, clock selection, serial ports, flash and SRAM budgets. |
| AVR USB | Leonardo and Micro | USB console versus hardware UART, connector differences and port changes after reset. |
| Renesas RA4M1 | Uno R4 Minima | Check variant-specific PWM, analog capabilities and rejection of AVR-only settings during migration. |
| SAM3X | Arduino Due | Check voltage constraints, analog resolution, DAC mapping and upload port selection. |
| STM32F1 and F4 | Blue Pill F103C8 and Black Pill F401CC | Package numbering, alternate functions, remapping, timer channels, DMA conflicts and debug pin preservation. |
| STM32 Nucleo | F072RB, F767ZI, G071RB, H743ZI and L476RG | Test each package, clock tree, bus routing and DMA model independently. Include RTC, Ethernet, SDIO, USB host and wake tests only on declared combinations with the necessary hardware. |
| RP2040 and RP2350 | Pico and Pico 2 | Verify SDK target, GPIO versus header numbering, shared PWM resources, UF2 selection and BOOTSEL workflow. |
| PIC32 | uno_pic32 | Check board aliases, selected core, peripheral mapping and explicit limits on generation and live diagnostics. |
| Nordic | Adafruit Feather nRF52840 | Check GPIO port mapping, reserved resources, memory layout, bootloader compatibility and supported upload routes. |

Maintain separate programming fixtures for ESP serial and OTA, ST-LINK, Nordic probes, BOOTSEL, USB DFU, MCUboot images and Nordic DFU packages. Record the actual target, format and tool version. Test additional programming-only families, including Nordic 51, 52, 53 and 91 targets where offered, independently of the configurator. Creating a package, transferring it and successfully booting it are separate outcomes.

B. Repeatable test projects

Keep small versioned fixtures with expected behaviour, input timelines, deliberate faults and independent reference data. Use board documentation and reviewed wiring diagrams for expected physical mappings. Avoid deriving expected results solely from the catalogue being tested.

| Fixture | Positive path | Fault to introduce |
|---|---|---|
| Minimal project | Select a target, save, reopen, generate and compile the smallest supported project. | Unknown board revision or unavailable framework. |
| Button and light | Debounce, long press, event rule and PWM fade with a user callback. | Bounce at the threshold, duplicate action or shared timer conflict. |
| Touch control | Calibrate a supported input and trace threshold crossings and release. | Missing calibration or a target without touch support. |
| Sensor and display | Share a bus, pin driver versions and export the wiring table. | Duplicate address, unavailable library or missing sensor reading. |
| Advanced peripherals | Configure a supported peripheral with its clocks, interrupts and DMA route. | Reserved pin, incompatible alternate function or duplicate DMA ownership. |
| Power and settings | Save a preference, sleep, wake and restore the expected state. | Invalid stored version, unsupported wake source or interrupted save on a designated test device. |
| Imported application | Scan multiple environments, follow definitions and preserve custom code. | Ambiguous macros, dynamic values, changed files and conflicting assignments. |
| Migration and replay | Move the fan controller to another target and compare logical behaviour using the same inputs. | Missing capability, changed duty resolution or a stale source reference. |

When a fixture needs a feature absent from a board, run the unsupported-feature check and record the positive case as not applicable with a reason. Do not silently replace touch with a button or substitute a different board.

C. End-to-end journeys

1. Install and start. On a clean Windows test machine, install the packaged application and advertised offline tools. Disconnect the network and build a prepared project using only bundled or explicitly cached dependencies. Include the Pico SDK where advertised. Repeat with a missing dependency and verify the exact remedy is shown. Check an upgrade with existing projects, preferences and custom tool paths.
2. Configure and validate. Select the exact board and framework. Compare package and header views against reference pins. Configure the fixture and verify the pinout, resource summary, code preview, wiring CSV and printable report agree. Save, close and reopen. Confirm stable logical IDs, units and event references.
3. Export and build. Generate a complete project and a module-only integration where supported. Build from a clean folder and from a path containing spaces and Unicode. Record resolved dependencies, toolchain versions, image types and memory use. Verify the expected entry point and inspect the actual produced artifacts.
4. Edit and synchronise. Modify a user callback in VS Code, change a separate timing setting in the configurator and compare. Regenerate, verify the callback bytes and rebuild. Repeat with conflicting edits to one setting, a stale preview and a second unchanged export. Expect explicit review and no unnecessary writes.
5. Import and recover. Scan a third-party folder offline without running its scripts. Compare file inventories and hashes before and after scanning and cancellation. Interrupt an approved multi-file update in a disposable copy. Restart, recover the prior baseline and verify newer external edits survive.
6. Reuse and migrate. Insert a template twice, update one instance and preserve local overrides. Migrate within a family and across families. Resolve wiring differences, export independently and compare event traces. Restore a named snapshot and verify the original source and newer history remain available.
7. Simulate and inspect. Run the same timed input sequence without a device and on matching diagnostic firmware. Compare event order, timing windows and outputs using tolerances defined before the run. Exercise stale readings, missing samples, resets and override expiry. Keep playback, simulation and physical observations separately labelled.
8. Program and verify. On a designated test board, confirm device identity, destination, image role and recovery route. Exercise supported wired, probe, removable-drive or OTA paths. Verify the running build identity after reboot. Reject mismatched targets, oversized images and ambiguous destinations before writing. Use disposable fixtures for interruption tests.
9. Repeat from the installer. Run the critical workflow in the installed application without a development checkout. Check sidebar access, resizable code and inspection panes, keyboard navigation, display scaling and separate tool windows. Confirm current tools stop showing pending updates and a failed update leaves the previous working setup recoverable.

D. Evidence and result reporting

| Verification method | Required evidence | What it establishes |
|---|---|---|
| Catalogue and validation | Profile ID, reference revision, expected assignments and observed warnings | Configuration rules and documented mappings for the tested case. |
| Generation and import | File inventory, reviewed differences, ownership records and round-trip comparison | Output structure, source preservation and supported recovery of settings. |
| Compilation | Clean build log, exact environment, artifact hashes and size report | The selected project compiled and linked for the named target. |
| Simulation | Scenario version, seed, virtual timestamps and expected versus observed trace | Behaviour of the modeled rules for the supplied inputs. |
| Programming | Destination identity, tool log, image hash and post-reset build identity | The intended image reached the selected device and started. |
| Physical inspection | Board and module revision, wiring, firmware fingerprint, instruments, tolerances and captured readings | Only the measured behaviours under the recorded conditions. |

Record a case ID, phase and requirement, application and installer version, host environment, board ID, framework, fixture, verification method, expected outcome, actual outcome, evidence location and issue reference. Exclude credentials, signing material and unnecessary personal identifiers from shared logs.

Use Pass, Fail, Blocked, Not run, Inconclusive and Not applicable. A missing board or tool is Blocked. A trace missing the decisive event is Inconclusive. A verified rejection of an unsupported feature can pass its negative test without granting positive support. Report counts per family and method, retaining blocked and untested cases in the applicable total.

E. Bench coverage and release decisions

- Run catalogue and fixture validation whenever profiles or shared rules change. Rebuild affected combinations after generator, framework or dependency changes. Before release, repeat the complete advertised build matrix and installed Windows workflows.
- Schedule at least one physical reference board per supported controller family. Add separate hardware runs for differences in package routing, memory configuration, bootloader, upload transport or peripheral implementation that affect a claim. Never extend a physical result to untested variants.
- Define the bench setup before connecting. Record power and logic levels, test loads, reference instruments and expected tolerances. Use isolated test projects and designated boards. Keep simulation and routine automated tests disconnected from real programming and output controls.
- Treat source loss, uncontrolled hardware writes, wrong-target programming, failed recovery and misleading verification labels as release blockers. Resolve failed required cases and rerun affected journeys. For unavailable hardware, publish the exact coverage gap and withhold the corresponding physical verification claim.
- Publish a release summary with tested combinations, unsupported features, open issues, blocked cases, evidence links and changes since the previous run. Keep a separate list of planned families and regression cases discovered during testing.

F. Integrated reference project — greenhouse controller

Use this scenario to connect the earlier fixtures across Phases 5A–25. Qualify features individually when a particular board or driver cannot support the entire project.

1. Create a custom ESP32-S3 board revision. Connect temperature, humidity and soil sensors, a fan, lighting, a pump control interface and manual buttons. Check wiring, power assumptions and reserved resources.
2. Configure button gestures, PWM, calibrated readings, thresholds, schedules, persistent settings and reusable control functions. Define sensor failure behaviour and the priority of manual overrides.
3. Configure Wi-Fi and MQTT through credential references. Simulate temperature changes, disconnected sensors, repeated messages and loss of connectivity. Verify expected transitions and denied actions.
4. Export development firmware, wiring instructions and the component inventory. Edit a callback in VS Code, rescan, change a pin and regenerate. Verify the callback survives, the wiring report changes and the project builds.
5. On an approved fixture with test loads, compare live readings with the scenario and inspect a selected fault. Record physical evidence separately. Repeat with a changed calibration and restore the prior revision.
6. Produce a production release, review the OTA artifact and verify startup on a pilot device. Inspect the deployment history, recovery options and redacted release report. Reopen the project after a Windows upgrade.

G. Implementation handoff

Begin with the Phase 5A audit when implementation is requested. Use the existing application's verified behaviour as the regression baseline. Track each milestone against its acceptance checks and update the compatibility matrix as evidence becomes available.
