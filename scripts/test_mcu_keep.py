"""Stored variables: the flash log keeps the previous values whatever moment the power fails."""

import shutil
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import mcu_codegen as gen
import mcu_keep as keep
import mcu_logic as logic
import mcu_model as m
import mcu_project as project
from mcu_devices import BOARDS

HARNESS = r"""
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#define BF_AREA %d
#define BF_CELL %d
static uint8_t flash[2 * BF_AREA];
#define BF_FLASH ((uintptr_t)flash)
static long budget = -1; /* Bytes that can still change before the power fails. */
static long erases;
static int spend(void) { if (budget == 0) return 0; if (budget > 0) --budget; return 1; }
static uint8_t bf_erase(uint8_t slot) {
  ++erases;
  for (uint32_t i = 0; i < BF_AREA; ++i) { if (!spend()) return 0; flash[slot * BF_AREA + i] = 0xff; }
  return 1;
}
static void bf_program(uintptr_t at, const uint8_t *cell) {
  for (uint32_t i = 0; i < BF_CELL; ++i) { if (!spend()) return; ((uint8_t *)at)[i] &= cell[i]; }
}
%s
static int read_slot(int slot, uint32_t *v) {
  uint8_t d[268]; uint32_t sum = 0;
  if (!bf_load(slot, d, 268)) return 0;
  memcpy(v, d + 4, 4);
  for (int i = 4; i < 200; ++i) sum += d[i];
  return d[0] == 'B' && !memcmp(d + 200, &sum, 4);
}
static void write_slot(int slot, uint32_t v) {
  uint8_t d[204]; uint32_t sum = 0;
  memset(d, (int)(v & 0x7f), sizeof d); d[0] = 'B'; memcpy(d + 4, &v, 4);
  for (int i = 4; i < 200; ++i) sum += d[i];
  memcpy(d + 200, &sum, 4); bf_save(slot, d, 204);
}
static int newest(uint32_t *v) {
  uint32_t a = 0, b = 0; int x = read_slot(0, &a), y = read_slot(1, &b);
  if (!x && !y) return -1;
  if (x && (!y || a > b)) { *v = a; return 0; }
  *v = b; return 1;
}
int main(void) {
  uint32_t v = 0, want = 0, seed = 7, lost = 0;
  memset(flash, 0x5a, sizeof flash); /* Remains of an older program. */
  if (newest(&v) >= 0) return 1;
  for (int round = 0; round < 3000; ++round) {
    int slot = newest(&v) == 0;
    seed = seed * 1103515245u + 12345u;
    budget = (seed >> 16) %% 3 ? -1 : (long)((seed >> 8) %% (BF_AREA + BF_CELL));
    write_slot(slot, want + 1);
    budget = -1;
    int found = newest(&v);
    if (found >= 0 && v == want + 1) want = v;
    else if (want && (found < 0 || v != want)) return 2;
    else ++lost;
  }
  printf("%%lu %%lu %%ld\n", (unsigned long)want, (unsigned long)lost, erases);
  return want < 1500;
}
"""


class Keep(unittest.TestCase):
    @unittest.skipUnless(shutil.which("g++"), "needs g++")
    def test_power_failure_at_any_byte(self):
        for area, cell in ((1024, 272), (2048, 272), (4096, 512)):
            with self.subTest(area=area), TemporaryDirectory() as tmp:
                path = Path(tmp) / "t.cpp"
                path.write_text(HARNESS % (area, cell, keep.LOG.replace("bf_program((uint32_t)(uintptr_t)", "bf_program((uintptr_t)")), encoding="utf8")
                subprocess.run(["g++", "-Wall", "-Wextra", "-Werror", str(path), "-o", str(path.with_suffix(".exe"))], check=True)
                done = subprocess.run([str(path.with_suffix(".exe"))], capture_output=True, text=True)
                self.assertEqual(done.returncode, 0, done.stdout)
                want, lost, erases = map(int, done.stdout.split())
                self.assertGreater(lost, 100)
                self.assertLess(erases, 3000 / (area // cell) * 1.6)

    def test_every_board(self):
        for board, b in BOARDS.items():
            for fw in b.frameworks:
                d = dict(m.new(board), framework=fw)
                d["variables"] = [dict(logic.fresh_variable(d, "total"), keep=True)]
                project.fill_ids(d)
                errors = [t for level, _, t in m.validate(d) if level == "Error"]
                with self.subTest(board=board, fw=fw):
                    if not keep.supported(d):
                        self.assertIn("no safe place", errors[0])
                        continue
                    self.assertEqual(errors, [])
                    text = "\n".join(t for t in gen.files(d).values() if isinstance(t, str))
                    self.assertEqual(text.count("static void bf_save("), 1)
                    self.assertEqual("maximum_size" in text, board in keep.STM32)

    def test_areas_are_after_the_program(self):
        for first, area, limit, _ in keep.STM32.values():
            self.assertLessEqual(0x08000000 + limit, first)
            self.assertGreaterEqual(area // 272, 3)
            self.assertEqual(272 % 8, 0)


if __name__ == "__main__":
    unittest.main()
