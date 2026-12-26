"""Where stored variables live: two places that are written in turn, so an interrupted write leaves the other one intact.

NVS on ESP32, EEPROM on ATmega and the Uno R4, two small files on the ESP8266 and the nRF52840, and two reserved
flash areas on STM32 and Pico. In flash the records are appended, and an area is only erased when it is full.
"""

from mcu_devices import BOARDS

RECORD = 268
# board: (first area, area size, program size limit, erase data). The areas are at the end of the flash.
STM32 = {
    "bluepill_f103c8": (0x0800F800, 1024, 63488, "page"),
    "blackpill_f401cc": (0x08010000, 65536, 65536, "sector 4"),
    "nucleo_f072rb": (0x0801F000, 2048, 126976, "page"),
    "nucleo_g071rb": (0x0801F000, 2048, 126976, "page of bank 1"),
    "nucleo_l476rg": (0x080FF000, 2048, 1044480, "page of bank 2"),
}
# The last sector of the Black Pill has 128 KB. Only its first half is used.

NVS = """#include "nvs.h"
#include "nvs_flash.h"
static uint16_t bf_load(uint8_t slot, uint8_t *data, uint16_t size) {
  nvs_handle_t h;
  size_t n = size;
  if (nvs_open("bench", NVS_READONLY, &h) != ESP_OK) return 0;
  if (nvs_get_blob(h, slot ? "slot1" : "slot0", data, &n) != ESP_OK) n = 0;
  nvs_close(h);
  return (uint16_t)n;
}
static void bf_save(uint8_t slot, const uint8_t *data, uint16_t size) {
  nvs_handle_t h;
  if (nvs_open("bench", NVS_READWRITE, &h) != ESP_OK) return;
  if (nvs_set_blob(h, slot ? "slot1" : "slot0", data, size) == ESP_OK) nvs_commit(h);
  nvs_close(h);
}"""
EEPROM = """#include <avr/eeprom.h>
static uint16_t bf_load(uint8_t slot, uint8_t *data, uint16_t size) {
  eeprom_read_block(data, (const void *)(uintptr_t)(slot * 272u), size);
  return size;
}
static void bf_save(uint8_t slot, const uint8_t *data, uint16_t size) {
  eeprom_update_block(data, (void *)(uintptr_t)(slot * 272u), size);
}"""
# The data flash of the RA4M1 is erased in blocks of 1024 bytes.
DATA_FLASH = """#include <EEPROM.h>
static uint16_t bf_load(uint8_t slot, uint8_t *data, uint16_t size) {
  for (uint16_t i = 0; i < size; ++i) data[i] = EEPROM.read(slot * 1024 + i);
  return size;
}
static void bf_save(uint8_t slot, const uint8_t *data, uint16_t size) {
  for (uint16_t i = 0; i < size; ++i) EEPROM.update(slot * 1024 + i, data[i]);
}"""
FILES = """%s
static uint16_t bf_load(uint8_t slot, uint8_t *data, uint16_t size) {
  %s
  if (!f) return 0;
  int n = f.read(data, size);
  f.close();
  return n > 0 ? (uint16_t)n : 0;
}
static void bf_save(uint8_t slot, const uint8_t *data, uint16_t size) {
  const char *name = slot ? "/bench1.bin" : "/bench0.bin";
  %s
  if (!f) return;
  f.write(data, size);
  f.close();
}"""
ESP8266 = FILES % ("#include <LittleFS.h>", 'File f = LittleFS.open(slot ? "/bench1.bin" : "/bench0.bin", "r");', 'File f = LittleFS.open(name, "w");')
NRF = FILES % (
    "#include <Adafruit_LittleFS.h>\n#include <InternalFileSystem.h>",
    'Adafruit_LittleFS_Namespace::File f = InternalFS.open(slot ? "/bench1.bin" : "/bench0.bin", Adafruit_LittleFS_Namespace::FILE_O_READ);',
    "InternalFS.remove(name);\n  Adafruit_LittleFS_Namespace::File f = InternalFS.open(name, Adafruit_LittleFS_Namespace::FILE_O_WRITE);",
)

# Records are appended to an area of flash. BF_CELL bytes belong to one record. Empty flash reads as 0xff.
LOG = """static const uint8_t *bf_cell(uint8_t slot, uint32_t n) {
  return (const uint8_t *)(uintptr_t)(BF_FLASH + slot * BF_AREA + n * BF_CELL);
}
static uint8_t bf_blank(const uint8_t *p) {
  for (uint32_t i = 0; i < BF_CELL; ++i) if (p[i] != 0xff) return 0;
  return 1;
}
/* Number of cells up to the last one in use. An interrupted write also uses its cell. */
static uint32_t bf_cells(uint8_t slot) {
  uint32_t n = BF_AREA / BF_CELL;
  while (n && bf_blank(bf_cell(slot, n - 1))) --n;
  return n;
}
static uint16_t bf_load(uint8_t slot, uint8_t *data, uint16_t size) {
  uint32_t n = bf_cells(slot);
  if (!n) return 0;
  memcpy(data, bf_cell(slot, n - 1), size);
  return size;
}
static void bf_save(uint8_t slot, const uint8_t *data, uint16_t size) {
  static uint8_t cell[BF_CELL] __attribute__((aligned(8)));
  uint32_t n = bf_cells(slot);
  memset(cell, 0xff, sizeof cell);
  memcpy(cell, data, size);
  if (n >= BF_AREA / BF_CELL) {
    if (!bf_erase(slot)) return;
    n = 0;
  }
  bf_program((uint32_t)(uintptr_t)bf_cell(slot, n), cell);
}"""
PICO = """#include <string.h>
#include "hardware/flash.h"
#include "hardware/sync.h"
/* The last two sectors of the flash. A write stops all interrupts for up to about 0.4 s. */
#define BF_AREA FLASH_SECTOR_SIZE
#define BF_CELL (2 * FLASH_PAGE_SIZE)
#define BF_FLASH (XIP_BASE + PICO_FLASH_SIZE_BYTES - 2 * FLASH_SECTOR_SIZE)
extern char __flash_binary_end;
static uint8_t bf_fits(void) { return (uintptr_t)&__flash_binary_end <= BF_FLASH; }
static uint8_t bf_erase(uint8_t slot) {
  if (!bf_fits()) return 0;
  uint32_t s = save_and_disable_interrupts();
  flash_range_erase(BF_FLASH - XIP_BASE + slot * BF_AREA, BF_AREA);
  restore_interrupts(s);
  return 1;
}
static void bf_program(uint32_t at, const uint8_t *cell) {
  if (!bf_fits()) return;
  uint32_t s = save_and_disable_interrupts();
  flash_range_program(at - XIP_BASE, cell, BF_CELL);
  restore_interrupts(s);
}
""" + LOG


def _stm32(board):
    first, area, _, kind = STM32[board]
    width = 8 if "bank" in kind else 4
    if board == "blackpill_f401cc":
        erase = "e.TypeErase = FLASH_TYPEERASE_SECTORS; e.Sector = slot ? FLASH_SECTOR_5 : FLASH_SECTOR_4; e.NbSectors = 1; e.VoltageRange = FLASH_VOLTAGE_RANGE_3;"
    elif "bank" in kind:
        bank = int(kind[-1])
        page = (first - 0x08000000 - (bank - 1) * 0x80000) // area
        erase = f"e.TypeErase = FLASH_TYPEERASE_PAGES; e.Banks = FLASH_BANK_{bank}; e.Page = {page}u + slot; e.NbPages = 1;"
    else:
        erase = "e.TypeErase = FLASH_TYPEERASE_PAGES; e.PageAddress = BF_FLASH + slot * BF_AREA; e.NbPages = 1;"
    kind, word = ("DOUBLEWORD", "uint64_t") if width == 8 else ("WORD", "uint32_t")
    clear = ""
    if board == "nucleo_l476rg":  # A flag left by an earlier program would block every write.
        clear = "  __HAL_FLASH_CLEAR_FLAG(FLASH_FLAG_ALL_ERRORS);\n"
    return f"""#include <string.h>
/* Two flash areas after the program. The program limit in platformio.ini keeps them free. */
#define BF_FLASH 0x{first:08X}UL
#define BF_AREA {area}UL
#define BF_CELL 272
static uint8_t bf_erase(uint8_t slot) {{
  FLASH_EraseInitTypeDef e;
  uint32_t bad = 0;
  HAL_StatusTypeDef done;
  memset(&e, 0, sizeof e);
  {erase}
  HAL_FLASH_Unlock();
{clear}  done = HAL_FLASHEx_Erase(&e, &bad);
  HAL_FLASH_Lock();
  return done == HAL_OK;
}}
static void bf_program(uint32_t at, const uint8_t *cell) {{
  uint32_t i;
  HAL_FLASH_Unlock();
{clear}  for (i = 0; i < BF_CELL; i += {width}) {{
    {word} x;
    memcpy(&x, cell + i, sizeof x);
    if (HAL_FLASH_Program(FLASH_TYPEPROGRAM_{kind}, at + i, x) != HAL_OK) break;
  }}
  HAL_FLASH_Lock();
}}
""" + LOG


def supported(d):
    b = BOARDS[d["board"]]
    return b.family in ("ESP", "ESP8266", "AVR", "AVR USB", "Renesas RA4M1", "Nordic", "Pico") or d["board"] in STM32


def note(d):
    """What the user has to know about the place, or an empty string."""
    b = BOARDS[d["board"]]
    if b.family.startswith("AVR"):
        return "Stored variables use EEPROM addresses 0 to 543. Keep other EEPROM data above them."
    if b.family == "Renesas RA4M1":
        return "Stored variables use EEPROM addresses 0 to 267 and 1024 to 1291. Keep other EEPROM data away from these two blocks."
    if b.family in ("ESP8266", "Nordic"):
        return "Stored variables use two files in the internal file system, which is created when it does not exist."
    if b.family == "Pico":
        return "Stored variables use the last 8 KB of the flash. A write stops the interrupts for up to about 0.4 s."
    if d["board"] in STM32:
        text = f"Stored variables use flash from address 0x{STM32[d['board']][0]:08X}. The program can have up to {STM32[d['board']][2] // 1024} KB, and it stands still during a write."
        return text + (" Erasing a sector takes up to 2 s. It happens about once in 240 writes." if d["board"] == "blackpill_f401cc" else "")
    return ""


def code(d, init):
    """The functions bf_load and bf_save. Adds what they need at the start to init."""
    b = BOARDS[d["board"]]
    if b.family == "ESP":
        if d["framework"] == "ESP-IDF":
            init.append("nvs_flash_init(); /* A failure is reported as BENCH_EVENT_SAVE_FAILED. */")
        return NVS
    if b.family == "ESP8266":
        init.append("LittleFS.begin();")
        return ESP8266
    if b.family == "Nordic":
        init.append("InternalFS.begin();")
        return NRF
    if b.family.startswith("AVR"):
        return EEPROM
    return DATA_FLASH if b.family == "Renesas RA4M1" else PICO if b.family == "Pico" else _stm32(d["board"])


def limit(d):
    """Lines for platformio.ini."""
    return f"board_upload.maximum_size = {STM32[d['board']][2]}\n" if d["board"] in STM32 else ""
