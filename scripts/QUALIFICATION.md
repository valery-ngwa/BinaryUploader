# Qualification of Bench Flasher 1.25.0

Run on 2026-12-25 with Python 3.11.9 on Windows 10.0.26200. Responsible reviewer: not named.

No physical board was connected. Programming and physical results are blocked for every board, and no such result is claimed.

Boards: 30. Board and framework combinations: 44.

## Results by method

| Method | Pass | Fail | Blocked | Not run | Not applicable |
|---|---:|---:|---:|---:|---:|
| Catalogue | 201 | 0 | 0 | 0 | 19 |
| Generation | 201 | 0 | 0 | 0 | 19 |
| Compilation | 44 | 0 | 0 | 157 | 19 |
| Simulation | 132 | 0 | 0 | 0 | 88 |
| Programming | 0 | 0 | 201 | 0 | 19 |
| Physical | 0 | 0 | 201 | 0 | 19 |

## Results by controller family

| Family | Pass | Fail | Blocked | Not run | Not applicable |
|---|---:|---:|---:|---:|---:|
| ESP | 232 | 0 | 160 | 62 | 86 |
| AVR | 104 | 0 | 72 | 28 | 36 |
| STM32 | 52 | 0 | 36 | 14 | 18 |
| ESP8266 | 14 | 0 | 10 | 4 | 2 |
| AVR USB | 28 | 0 | 20 | 8 | 4 |
| Renesas RA4M1 | 14 | 0 | 10 | 4 | 2 |
| SAM3X | 14 | 0 | 10 | 4 | 2 |
| Nucleo | 70 | 0 | 50 | 20 | 10 |
| Pico | 24 | 0 | 16 | 6 | 14 |
| PIC32 | 12 | 0 | 8 | 3 | 7 |
| Nordic | 14 | 0 | 10 | 4 | 2 |

No case failed.

## Speed

Projects with 2 (small), 12 (medium), 32 (large) rules and as many variables. Best of three runs.

| Step | small | medium | large | Limit |
|---|---:|---:|---:|---:|
| open | 0.3 ms | 0.3 ms | 0.5 ms | 500 ms |
| check | 0.4 ms | 1 ms | 2.7 ms | 500 ms |
| generate | 1.7 ms | 4.2 ms | 8.7 ms | 1500 ms |
| wiring | 0.3 ms | 0.3 ms | 0.3 ms | 300 ms |
| simulate one minute | 26.2 ms | 150.6 ms | 480.1 ms | 3000 ms |
| save | 0.6 ms | 0.7 ms | 0.8 ms | 1000 ms |

Memory after 60 more rounds of generation, drawing and simulation: +8.4 KiB.

## Debug probes

| Board | Probes | State |
|---|---|---|
| Blue Pill / reference headers | ST-LINK, CMSIS-DAP, J-Link | Settings are generated. Not tried with a probe. |
| WeAct Black Pill V1.2 | ST-LINK, CMSIS-DAP, J-Link | Settings are generated. Not tried with a probe. |
| NUCLEO-F072RB | ST-LINK, CMSIS-DAP, J-Link | Settings are generated. Not tried with a probe. |
| NUCLEO-F767ZI | ST-LINK, CMSIS-DAP, J-Link | Settings are generated. Not tried with a probe. |
| NUCLEO-G071RB | ST-LINK, CMSIS-DAP, J-Link | Settings are generated. Not tried with a probe. |
| NUCLEO-H743ZI | ST-LINK, CMSIS-DAP, J-Link | Settings are generated. Not tried with a probe. |
| NUCLEO-L476RG | ST-LINK, CMSIS-DAP, J-Link | Settings are generated. Not tried with a probe. |
| Raspberry Pi Pico | CMSIS-DAP, J-Link | Settings are generated. Not tried with a probe. |
