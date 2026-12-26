# Qualification of Bench Flasher 1.26.0

Run on 2026-12-26 with Python 3.11.9 on Windows 10.0.26300. Responsible reviewer: not named.

No physical board was connected. Programming and physical results are blocked for every board, and no such result is claimed.

Boards: 30. Board and framework combinations: 44.

## Results by method

| Method | Pass | Fail | Blocked | Not run | Not applicable |
|---|---:|---:|---:|---:|---:|
| Catalogue | 400 | 0 | 0 | 0 | 128 |
| Generation | 400 | 0 | 0 | 0 | 128 |
| Compilation | 44 | 0 | 0 | 356 | 128 |
| Simulation | 216 | 0 | 0 | 0 | 312 |
| Programming | 0 | 0 | 400 | 0 | 128 |
| Physical | 0 | 0 | 400 | 0 | 128 |

## Results by controller family

| Family | Pass | Fail | Blocked | Not run | Not applicable |
|---|---:|---:|---:|---:|---:|
| ESP | 518 | 0 | 410 | 187 | 181 |
| AVR | 168 | 0 | 120 | 52 | 236 |
| STM32 | 84 | 0 | 60 | 26 | 118 |
| ESP8266 | 22 | 0 | 16 | 7 | 27 |
| AVR USB | 44 | 0 | 32 | 14 | 54 |
| Renesas RA4M1 | 22 | 0 | 16 | 7 | 27 |
| SAM3X | 19 | 0 | 14 | 6 | 33 |
| Nucleo | 104 | 0 | 76 | 33 | 147 |
| Pico | 40 | 0 | 28 | 12 | 64 |
| PIC32 | 17 | 0 | 12 | 5 | 38 |
| Nordic | 22 | 0 | 16 | 7 | 27 |

No case failed.

## Speed

Projects with 2 (small), 12 (medium), 32 (large) rules and as many variables. Best of three runs.

| Step | small | medium | large | Limit |
|---|---:|---:|---:|---:|
| open | 0.5 ms | 0.9 ms | 1.3 ms | 500 ms |
| check | 0.9 ms | 2.5 ms | 6.9 ms | 500 ms |
| generate | 3.8 ms | 10.4 ms | 26 ms | 1500 ms |
| wiring | 0.6 ms | 0.7 ms | 0.7 ms | 300 ms |
| simulate one minute | 57 ms | 354.9 ms | 1230.3 ms | 3000 ms |
| save | 1.1 ms | 1.5 ms | 1.4 ms | 1000 ms |

Memory after 60 more rounds of generation, drawing and simulation: +10.4 KiB.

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
