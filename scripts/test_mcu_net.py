"""CAN and network messages: rules, generated C against the Python version, private values and generated projects."""

import random
import shutil
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import mcu_codegen as gen
import mcu_link as link
import mcu_logic_c
import mcu_model as m
import mcu_net as net
import mcu_project as project
import mcu_sim
import test_mcu_logic
from bench_mcu_link import LinkDialog, MessageDialog
from mcu_devices import BOARDS
from test_mcu_link import add, errors, field, rule, toggles, value, variable, warnings


def make(board="esp32dev", fw="Arduino", *buses, **pins):
    d = dict(m.new(board), framework=fw)
    if buses:
        d = m.assign(d, list(buses))
    d["pins"].update(pins)
    d.update(variables=[], links=[], rules=[])
    return project.fill_ids(d)


def sample(kind, board="esp32dev", fw="Arduino", **settings):
    d = make(board, fw, *["TWAI"] * (kind == "CAN" and board != "uno_r4_minima"), **{next(p for p in ("IO18", "IO10", "GP18") if p in BOARDS[board].pins and p not in BOARDS[board].reserved): m.pin_config("Output")}) if board != "uno_r4_minima" else make(board, fw, D7=m.pin_config("Output"))
    if board == "uno_r4_minima":
        d["ports"] = dict(can=3)
    speed, level = variable(d, "speed"), variable(d, "level", 0, 200)
    k = add(d, kind, [
        dict(name="drive", code=1, fields=[field("speed", "i16", speed), field("level", "u8", level)]),
        dict(name="report", code=2, send=True, fields=[field("speed", "i16", speed), field("fixed", "u8", "", 7)]),
    ], bus=settings.pop("bus", "TWAI" if kind == "CAN" else kind), **settings)
    pin = next(c["id"] for c in d["pins"].values() if c["mode"] == "Output")
    rule(d, dict(type="Frame", source=k["messages"][0]["id"]), [dict(do="Output", target=pin, value="Toggle")])
    if kind != "HTTP server":
        rule(d, dict(type="Timer", ms=1000), [dict(do="Transmit", target=k["messages"][1]["id"])], "send")
    if link.states(k):
        rule(d, dict(type="Connection", source=k["id"], up=False), [dict(do="Variable", target=level, value=0)], "lost")
    return d, k


def play(d, text, length=2500):
    return mcu_sim.run(d, mcu_sim.parse(d, text), length)


class Rules(unittest.TestCase):
    def test_can(self):
        d, k = sample("CAN")
        self.assertEqual(errors(d), [])
        e = play(d, f"10 {k['name']} drive 0C 00 05\n20 {k['name']} 0x123 01\n30 {k['name']} drive 01\n1500 {k['name']} down")
        self.assertEqual((value(e, d, "speed"), value(e, d, "level"), toggles(e)), (12, 0, 1))  # The lost connection sets level to 0.
        self.assertEqual((e.ports[0].count["bad"], e.ports[0].count["unsent"]), (1, 1))
        self.assertEqual([x[3] for x in e.log if x[1] == "tx"], [b"\x0c\x00\x07"])

    def test_text(self):
        d, k = sample("MQTT")
        self.assertEqual(errors(d), [])
        name = k["name"]
        e = play(d, f"10 {name} drive -40, 5\n20 {name} drive 5\n30 {name} drive 1,999\n40 {name} drive 7,7 kept\n50 {name} drive 1,x", 1500)
        self.assertEqual((value(e, d, "speed"), value(e, d, "level"), toggles(e)), (-40, 5, 1))
        self.assertEqual([e.ports[0].count[x] for x in ("bad", "rejected", "repeated")], [2, 1, 1])
        self.assertEqual([x[3] for x in e.log if x[1] == "tx"], [b"-40,7"])
        k["stale"] = True
        self.assertEqual(value(play(d, f"40 {name} drive 7,7 kept", 100), d, "speed"), 7)

    def test_checks(self):
        for kind, change, text in (
            ("CAN", dict(listen=True), "only listens"), ("ESP-NOW", dict(peer="12:34"), "hardware address"), ("ESP-NOW", dict(channel=14), "channel"),
            ("MQTT", dict(sequence=True), "cannot have a frame number"), ("MQTT", dict(bus="UART2"), "UART bus"), ("Start bytes", dict(bus="TCP", peer="1.2.3"), "192.168"),
        ):
            d, k = sample(kind, **change)
            self.assertIn(text, " ".join(errors(d)), (kind, change))
        d, k = sample("CAN")
        k["messages"][0]["code"] = 0x800
        self.assertIn("0 to 2047", " ".join(errors(d)))
        k["extended"] = True
        self.assertEqual(errors(d), [])
        k["messages"][0]["fields"] *= 1
        k["messages"][0]["fields"] = [field(f"f{i}", "u32") for i in range(3)]
        self.assertIn("more than the 8 bytes", " ".join(errors(d)))
        d, k = sample("MQTT")
        k["messages"][0]["topic"] = "home/#"
        self.assertIn("topic or path", " ".join(errors(d)))
        d["rules"].append(dict(d["rules"][0], id=project.fresh("rule"), name="z", then=[dict(do="Sleep", mode="Light", ms=100)]))
        self.assertIn("lose its connection in light sleep", " ".join(errors(d)))
        d, k = sample("HTTP server")
        rule(d, dict(type="Start"), [dict(do="Transmit", target=k["messages"][1]["id"])], "x")
        self.assertIn("only answers", " ".join(errors(d)))
        d, k = sample("MQTT")
        d["pins"]["IO25"] = dict(m.pin_config("ADC"), id=project.fresh("signal"))
        self.assertIn("ADC1", " ".join(errors(d)))
        d, k = sample("ESP-NOW")
        rule(d, dict(type="Connection", source=k["id"]), [], "x")
        self.assertIn("cannot tell", " ".join(errors(d)))
        self.assertIn("not encrypted", warnings(d))
        self.assertEqual(link.carriers(make("esp32-s2-saola-1", "ESP-IDF"), "BLE"), [])
        self.assertEqual(link.carriers(make("uno"), "MQTT"), [])

    def test_private_values_stay_out(self):
        d, k = sample("MQTT")
        files = gen.files(d)
        self.assertIn('BENCH_MQTT_URI ""', files["src/bench_secrets.example.h"])
        self.assertNotIn("src/bench_secrets.h", files)
        self.assertNotIn("HTTP", files["src/bench_secrets.example.h"])
        d, k = sample("BLE")
        self.assertNotIn("src/bench_secrets.example.h", gen.files(d))

    def test_identifiers_are_stable(self):
        d, k = sample("BLE")
        self.assertEqual(net.uuid_text(k, 1), net.uuid_text(dict(k, name="other"), 1))
        self.assertEqual(len({net.uuid(k), net.uuid(k, 1), net.uuid(k, 2)}), 3)
        self.assertRegex(net.uuid_text(k), r"^[0-9a-f]{8}-0000-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$|^[0-9a-f]{4}0000-")

    def test_every_kind_generates(self):
        for fw in ("Arduino", "ESP-IDF"):
            for kind in link.PACKETS:
                with self.subTest(fw=fw, kind=kind):
                    d, k = sample(kind, fw=fw)
                    self.assertEqual(errors(d), [])
                    self.assertIn("bf_packet_read", "\n".join(str(x) for x in gen.files(d).values()))
            for kind in link.KINDS[:2]:
                self.assertIn("bf_tcp_poll();", "\n".join(str(x) for x in gen.files(sample(kind, fw=fw, bus="TCP")[0]).values()))


MAIN = r"""
#include <stdio.h>
#include <string.h>
#include <stdint.h>
#define BF_PACKET 200
TYPE
static uint32_t clock_ms; static bf_packet_data in[4][64]; static unsigned head[4], tail[4]; static uint8_t up[4] = {1, 1, 1, 1};
static uint32_t bf_now(void) { return clock_ms; }
static uint8_t bf_packet_read(uint8_t i, bf_packet_data *p) { if (head[i] == tail[i]) { head[i] = tail[i] = 0; return 0; } *p = in[i][head[i]++]; return 1; }
static uint8_t bf_packet_send(uint8_t i, uint8_t index, uint32_t code, const uint8_t *p, uint16_t n) {
  if (!up[i]) return 0;
  printf("%lu tx %u %u %lu ", (unsigned long)clock_ms, i, index, (unsigned long)code); while (n--) printf("%02x", *p++); puts(""); return 1;
}
static uint8_t bf_link_up(uint8_t i) { return up[i]; }
#include "bench_logic.h"
static void user_event(const bench_event *e) { (void)e; }
static inline void user_action(uint32_t id) { (void)id; }
int main(void) {
  char kind; unsigned long a; long b, n, stale; unsigned i, x;
  while (scanf(" %c %lu %ld", &kind, &a, &b) == 3) {
    if (kind == 'q') {
      bf_packet_data *p = &in[a][tail[a]++];
      if (scanf("%ld %ld", &n, &stale) != 2) return 1;
      p->code = (uint32_t)b; p->n = (uint16_t)n; p->stale = (uint8_t)stale;
      for (i = 0; i < (unsigned)n; ++i) { if (scanf("%u", &x) != 1) return 1; p->data[i] = (uint8_t)x; }
    }
    if (kind == 'u') up[a] = (uint8_t)b;
    if (kind == 'x') bench_invalidate((uint32_t)a);
    if (kind == 'p') {
      clock_ms = (uint32_t)a; bench_poll();
      for (i = 0; i < VARS; ++i) printf(" %ld/%u", (long)bf_variables[i].value, bf_variables[i].known);
      for (i = 0; i < BF_LINKS; ++i) printf(" %u,%u,%u,%u,%u,%u", bench_links[i].good, bench_links[i].bad, bench_links[i].repeated, bench_links[i].rejected, bench_links[i].unsent, bench_links[i].silent);
      puts("");
    }
  }
  return 0;
}
"""


@unittest.skipUnless(shutil.which("gcc") and shutil.which("g++"), "needs a host compiler")
class Firmware(unittest.TestCase):
    def test_matches_the_preview(self):
        total = [0] * 5
        for seed in range(24):
            total = [a + b for a, b in zip(total, self.compare(seed))]
        self.assertTrue(all(x > 20 for x in total), total)

    def project(self, rng, seed):
        d = make("esp32dev", "Arduino", "TWAI")
        names = [variable(d, f"v{i}", rng.choice((-40000, 0)), rng.choice((300, 70000)), known=rng.random() < 0.8) for i in range(5)]
        for kind in rng.sample(link.PACKETS, rng.randint(1, 3)):
            own = [
                dict(name=f"m{i}", code=i + 1, send=i % 2 == 1, fields=[
                    field(f"f{n}", rng.choice(link.TYPES[:4]), x if rng.random() < 0.8 else "", rng.randint(0, 99)) for n, x in enumerate(rng.sample(names, rng.randint(0, 3)))
                ]) for i in range(rng.randint(2, 5))
            ]
            sequence = kind not in link.TEXT and rng.random() < 0.5
            k = add(d, kind, own, bus="TWAI" if kind == "CAN" else kind, order=rng.choice(("Little", "Big")), sequence=sequence, window=rng.choice((0, 30)), stale=rng.random() < 0.5)
            for x in k["messages"]:
                if not x["send"]:
                    rule(d, dict(type="Frame", source=x["id"]), [dict(do="Variable", target=names[0], op="Add", value=1)], project.fresh("event"))
                elif kind != "HTTP server":
                    rule(d, dict(type="Timer", ms=rng.randint(15, 60)), [dict(do="Transmit", target=x["id"])], project.fresh("event"))
            if kind != "ESP-NOW":
                for up in (False, True):
                    rule(d, dict(type="Connection", source=k["id"], up=up), [dict(do="Variable", target=names[1], op="Add", value=3)], project.fresh("event"))
        return d

    def content(self, rng, k):
        x = rng.choice([m for m in link.items(k) if not m["send"]])
        code = x["code"] if rng.random() < 0.9 else 77
        if k["kind"] in link.TEXT:
            parts = [str(rng.choice((0, 5, -3, 299, 40000, 2147483648, -2147483648, 99999999999))) for _ in x["fields"]]
            text = rng.choice((",", ",", ", ", " ,", ";")).join(parts) + rng.choice(("", "", "", "x", ",", " "))
            return code, text.encode()
        data = bytes([rng.randrange(3)] * k["sequence"]) + bytes(rng.choice((0, 0, 1, 255)) for f in x["fields"] for _ in range(link.SIZE[f["type"]]))
        return code, data if rng.random() < 0.9 else data[:-1] + b"\0\0"

    def compare(self, seed):
        rng = random.Random(seed)
        d = self.project(rng, seed)
        self.assertEqual(errors(d), [], seed)
        start = rng.choice((0, (1 << 32) - 700))
        engine = mcu_sim.Engine(d, start)
        # The connection of ESP-NOW is never watched, and all others start connected.
        lines, expected, now = [], [], start
        for _ in range(1200):
            now = (now + rng.choice((1, 1, 2, 5))) % (1 << 32)
            i = rng.randrange(len(d["links"]))
            k = link.full(d["links"][i])
            if rng.random() < 0.2:
                code, data = self.content(rng, k)
                stale = k["kind"] == "MQTT" and rng.random() < 0.3
                lines.append(f"q {i} {code} {len(data)} {int(stale)} " + " ".join(map(str, data)))
                engine.ports[i].arriving.append((code, data, stale))
            if rng.random() < 0.02:
                engine.ports[i].up = not engine.ports[i].up
                lines.append(f"u {i} {int(engine.ports[i].up)}")
            if rng.random() < 0.02:
                v = rng.choice(d["variables"])["id"]
                engine.invalidate(v)
                lines.append(f"x {int(v[4:12], 16)} 0")
            before = len(engine.log)
            lines.append(f"p {now} 0")
            engine.poll(now)
            for e in engine.log[before:]:
                if e[1] == "tx":
                    expected.append((f"{e[0]} tx {[x['id'] for x in d['links']].index(e[2])} ", e[3].hex()))
            expected.append(("", "".join(f" {v.value}/{int(v.known)}" for v in engine.variables.values()) + "".join(" " + ",".join(str(p.count[c]) for c in link.COUNTERS) for p in engine.ports)))
        with TemporaryDirectory() as tmp:
            Path(tmp, "bench_logic.h").write_text(mcu_logic_c.generate(d))
            plus = seed % 2
            source = Path(tmp, "main.cpp" if plus else "main.c")
            source.write_text(f"#define VARS {len(d['variables'])}\n" + MAIN.replace("TYPE", link.PACKET_TYPE))
            exe = str(Path(tmp, "run.exe"))
            flags = ["-Wall", "-Wextra", "-Werror", "-Wno-unused-function", "-O1"] + ([] if plus else ["-std=c99"])
            built = subprocess.run([shutil.which("g++" if plus else "gcc"), *flags, "-o", exe, str(source)], capture_output=True, text=True)
            self.assertEqual(built.returncode, 0, built.stderr[:3000])
            actual = subprocess.run([exe], input="\n".join(lines), capture_output=True, text=True, check=True).stdout.splitlines()
        for n, (x, (head, tail)) in enumerate(zip(actual, expected)):
            self.assertTrue(x.startswith(head) and x.endswith(tail), f"seed {seed} line {n}: {x} instead of {head}{tail}")
        self.assertEqual(len(actual), len(expected))
        return [sum(p.count[c] for p in engine.ports) for c in link.COUNTERS[:5]]


class Window(test_mcu_logic.Editors):
    def test_window(self):
        ui = self.ui
        d = make("esp32dev", "Arduino", "TWAI")
        speed = variable(d, "speed")
        self.load(d)
        view = ui.protocols()
        for kind in link.PACKETS:
            dialog = LinkDialog(view, None)
            dialog.form.vars["name"].set(kind.split()[0].replace("-", ""))
            dialog.form.vars["kind"].set(kind)
            dialog.accept()
            i = len(ui.data["links"]) - 1
            self.assertEqual((ui.data["links"][i]["kind"], ui.data["links"][i]["bus"]), (kind, "TWAI" if kind == "CAN" else kind))
            for send in (False, True):
                dialog = MessageDialog(view, i, None)
                dialog.form.vars["send"].set(send)
                dialog.form.vars["name"].set("out" if send else "in")
                if kind == "CAN":
                    dialog.form.vars["code"].set("0x1A0" if send else "0x1A1")
                dialog.vars["name"].set("speed")
                dialog.vars["var"].set("speed")
                dialog.add()
                dialog.accept()
            view.links.selection_set(str(i))
            view.show_items()
            view.items.selection_set("0")
            view.show_layout()
            view.bytes.delete("1.0", "end")
            view.example()
            view.parse()
            self.assertIn("1 accepted", view.summary.cget("text"), kind)
            self.assertEqual(self.errors, [])
        self.assertEqual(ui.data["links"][0]["messages"][1]["code"], 0x1A0)
        self.assertEqual(ui.data["links"][0]["messages"][0]["fields"], [field("speed", "u16", speed)])
        dialog = LinkDialog(view, 1)
        self.assertEqual(list(dialog.form.maps["kind"]), ["MQTT"])
        dialog.win.destroy()
        dialog = LinkDialog(view, None)
        dialog.extra.vars["bus"].set("TCP")
        self.assertIn("port", dialog.extra.vars)
        dialog.win.destroy()
        self.assertEqual(self.errors, [])
        view.win.destroy()


for name in dir(test_mcu_logic.Editors):
    if name.startswith("test_") and name not in vars(Window):
        setattr(Window, name, None)


if __name__ == "__main__":
    unittest.main()
