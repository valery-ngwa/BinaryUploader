"""Protocols: known frames, damage, repeats, Modbus roles, and generated C against the Python version."""

import random
import shutil
import subprocess
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

import mcu_codegen as gen
import mcu_history
import mcu_link as link
import mcu_logic as logic
import mcu_logic_c
import mcu_model as m
import mcu_project as project
import mcu_sim
import mcu_templates
import test_mcu_logic
from bench_mcu_link import LinkDialog, MessageDialog, RegisterDialog


def fresh(kind):
    return project.fresh(kind)


def errors(d):
    return [t for level, _, t in m.validate(d) if level == "Error"]


def warnings(d):
    return " ".join(t for level, _, t in m.validate(d) if level != "Error")


def make(board="esp32dev", fw="Arduino", bus="UART2", **pins):
    d = m.new(board)
    d["framework"] = fw
    d = m.assign(d, [bus])
    d["pins"].update(pins)
    d["variables"] = []
    d["links"] = []
    d["rules"] = []
    return project.fill_ids(d)


def variable(d, name, low=-1000, high=1000, **values):
    v = dict(logic.fresh_variable(d, name), low=low, high=high, **values)
    d["variables"].append(v)
    return v["id"]


def add(d, kind, own, **values):
    k = dict(link.fresh(d), kind=kind, **values)
    k["registers" if kind.startswith("Modbus") else "messages"] = [dict(x, id=fresh("message")) for x in own]
    d["links"].append(k)
    return k


def rule(d, trigger, then, name="r"):
    r = dict(logic.fresh_rule(d, name), enabled=True, trigger=trigger, then=then)
    d["rules"].append(r)
    return r


def field(name, type_="u16", var="", value=0):
    return dict(name=name, type=type_, var=var, value=value)


def framed(kind="Start bytes", **values):
    d = make(IO18=m.pin_config("Output"))
    speed, mode = variable(d, "speed"), variable(d, "mode", 0, 3)
    k = add(d, kind, [
        dict(name="drive", code=1, fields=[field("speed", "i16", speed), field("mode", "u8", mode)]),
        dict(name="report", code=2, send=True, fields=[field("speed", "i32", speed), field("fixed", "u8", "", 7)]),
    ], **values)
    rule(d, dict(type="Frame", source=k["messages"][0]["id"]), [dict(do="Output", target=d["pins"]["IO18"]["id"], value="Toggle")])
    return d, k


def frame(k, *data):
    body = bytes(data) + link.checksum(k["check"], bytes(data))
    return link.slip(body) if k["kind"] == "SLIP" else link.starts(k) + body


def feed(d, *chunks, length=None):
    """chunks are (ms, bytes). Returns the engine after the last one."""
    script = [(at, d["links"][0]["id"], data) for at, data in chunks]
    return mcu_sim.run(d, script, length or chunks[-1][0] + 200)


def toggles(engine):
    return sum(e[1] == "out" for e in engine.log)


def value(engine, d, name):
    known, x = engine.read(next(v["id"] for v in d["variables"] if v["name"] == name))
    return x if known else None


class Frames(unittest.TestCase):
    def test_known_checksums(self):
        self.assertEqual(link.checksum("CRC16", b"123456789"), bytes.fromhex("374B"))
        self.assertEqual(link.checksum("CRC8", b"123456789"), b"\xf4")
        self.assertEqual(link.checksum("Sum8", b"\xff\x02"), b"\x01")

    def test_whole_fragmented_and_joined_frames(self):
        for kind in ("Start bytes", "SLIP"):
            d, k = framed(kind)
            self.assertEqual(errors(d), [])
            a, b = frame(k, 1, 0xC0, 0xFF, 2), frame(k, 1, 0xDB, 0, 1)
            e = feed(d, (1, a[:3]), (20, a[3:]), (100, b + a + b))
            self.assertEqual((value(e, d, "speed"), value(e, d, "mode"), toggles(e)), (219, 1, 4), kind)

    def test_damage_changes_nothing(self):
        for kind in ("Start bytes", "SLIP"):
            for check in link.CHECKS[1:]:
                d, k = framed(kind, check=check)
                good = frame(k, 1, 5, 0, 1)
                for i in range(len(good)):
                    bad = good[:i] + bytes([good[i] ^ 0x10]) + good[i + 1 :]
                    e = feed(d, (1, bad))
                    self.assertEqual((value(e, d, "speed"), toggles(e)), (0, 0), (kind, check, i))
                e = feed(d, (1, good[:-1]), (200, good))  # The first frame never ends.
                self.assertEqual(toggles(e), 1)

    def test_range_is_checked_before_anything_changes(self):
        d, k = framed()
        e = feed(d, (1, frame(k, 1, 5, 0, 9)))
        self.assertEqual((value(e, d, "speed"), toggles(e), e.ports[0].count["rejected"]), (0, 0, 1))

    def test_repeats(self):
        d, k = framed(sequence=True, window=500)
        self.assertNotIn("twice", warnings(d))
        one = frame(k, 1, 0, 5, 0, 1)
        e = feed(d, (1, one), (20, one), (40, frame(k, 1, 1, 5, 0, 1)), (900, frame(k, 1, 1, 5, 0, 1)))
        self.assertEqual((toggles(e), e.ports[0].count["repeated"]), (3, 1))
        self.assertIn("twice", warnings(framed()[0]))
        self.assertIn("no checksum", warnings(framed(check="None")[0]))

    def test_sending(self):
        d, k = framed("SLIP", addressed=True, address=9)
        rule(d, dict(type="Start"), [dict(do="Variable", target=d["variables"][0]["id"], value=-64), dict(do="Transmit", target=k["messages"][1]["id"])], "send")
        self.assertEqual(errors(d), [])
        sent = [e[3] for e in mcu_sim.run(d, [], 10).log if e[1] == "tx"]
        body = bytes([9, 2]) + (-64).to_bytes(4, "little", signed=True) + b"\x07"
        self.assertEqual(sent, [link.slip(body + link.checksum("CRC16", body))])

    def test_mistakes(self):
        d, k = framed()
        k["bus"] = "UART1"
        self.assertIn("needs a configured UART bus", " ".join(errors(d)))
        for change, text in (
            (dict(start="zz"), "start bytes"), (dict(address=0), "invalid address"), (dict(direction=d["pins"]["IO18"]["id"]), "switches the direction"),
        ):
            d2, k = framed()
            if "direction" in change:
                change = dict(direction=d2["pins"]["IO18"]["id"])
            k.update(change)
            self.assertIn(text, " ".join(errors(d2)))
        d, k = framed()
        k["messages"][1].update(send=False, code=1)
        self.assertIn("same code", " ".join(errors(d)))
        d, k = framed()
        d["variables"][0]["calc"] = 5
        self.assertIn("calculated", " ".join(errors(d)))
        d, k = framed()
        d["rules"][0]["trigger"]["source"] = k["messages"][1]["id"]
        self.assertIn("this board sends", " ".join(errors(d)))
        k["messages"] = "x"
        with self.assertRaises(ValueError):
            link.check(d)


def server(**values):
    d = make()
    a, b, c = variable(d, "level", 0, 500), variable(d, "total", -(1 << 29), 1 << 29), variable(d, "on", type="Yes / No")
    k = add(d, "Modbus server", [
        dict(name="level", address=10, var=a, write=True), dict(name="total", address=11, type="i32", var=b, write=True),
        dict(name="on", table="Coil", address=0, var=c, write=True), dict(name="copy", table="Input register", address=10, var=a),
    ], gap=4, **values)
    return d, k


def rtu(*data):
    return bytes(data) + link.checksum("CRC16", bytes(data))


class Modbus(unittest.TestCase):
    def ask(self, d, *data):
        e = feed(d, (1, rtu(*data)), length=30)
        sent = [x[3] for x in e.log if x[1] == "tx"]
        self.assertLessEqual(len(sent), 1)
        if sent:
            self.assertEqual(link.checksum("CRC16", sent[0][:-2]), sent[0][-2:])
        return e, sent[0][:-2] if sent else None

    def test_server(self):
        d, k = server()
        self.assertEqual(errors(d), [])
        ask = lambda *q: self.ask(d, *q)[1]
        self.assertEqual(ask(1, 3, 0, 10, 0, 3), bytes([1, 3, 6, 0, 0, 0, 0, 0, 0]))
        self.assertEqual(ask(1, 3, 0, 10, 0, 4), bytes([1, 0x83, 2]))
        self.assertEqual(ask(1, 7), bytes([1, 0x87, 1]))
        self.assertEqual(ask(1, 6, 0, 10, 0x7F, 0), bytes([1, 0x86, 3]))
        self.assertEqual(ask(1, 6, 0, 11, 0, 1), bytes([1, 0x86, 2]))  # Half of a 32 bit value.
        self.assertIsNone(ask(2, 3, 0, 10, 0, 1))
        e, r = self.ask(d, 1, 16, 0, 10, 0, 3, 6, 0, 7, 0, 1, 0, 2)
        self.assertEqual((r, value(e, d, "level"), value(e, d, "total")), (bytes([1, 16, 0, 10, 0, 3]), 7, 65538))
        e, r = self.ask(d, 1, 16, 0, 10, 0, 3, 6, 0, 7, 0x7F, 1, 0, 2)
        self.assertEqual((r, value(e, d, "level")), (bytes([1, 0x90, 3]), 0))  # Nothing of it is stored.
        e, r = self.ask(d, 0, 5, 0, 0, 0xFF, 0)
        self.assertEqual((r, value(e, d, "on")), (None, 1))
        d["variables"][0]["known"] = False
        self.assertEqual(ask(1, 4, 0, 10, 0, 1), bytes([1, 0x84, 4]))

    def test_word_order(self):
        d, k = server()
        k["registers"][1]["swap"] = True
        e, _ = self.ask(d, 1, 16, 0, 11, 0, 2, 4, 0, 1, 0, 2)
        self.assertEqual(value(e, d, "total"), 131073)

    def client(self, **values):
        d = make()
        a, b = variable(d, "temp"), variable(d, "target", 0, 9000, initial=300)
        k = add(d, "Modbus client", [
            dict(name="temp", table="Input register", address=5, type="i16", var=a), dict(name="target", address=2, var=b, write=True),
        ], **dict(dict(gap=4, period=500, timeout=50, retries=1), **values))
        return d, k

    def test_client(self):
        d, k = self.client()
        rule(d, dict(type="Timer", ms=700), [dict(do="Transmit", target=k["registers"][1]["id"])])
        self.assertEqual(errors(d), [])
        e = feed(d, (10, rtu(1, 4, 2, 0xFF, 0xFE)), (705, rtu(1, 6, 0, 2, 1, 44)), length=990)
        sent = [(x[0], x[3][:-2].hex()) for x in e.log if x[1] == "tx"]
        # The answer to the second poll never comes, so it is asked twice and the value becomes unknown.
        self.assertEqual([x for _, x in sent], ["010400050001", "010400050001", "010400050001", "01060002012c"])
        self.assertEqual((value(e, d, "temp"), e.ports[0].count["silent"], e.ports[0].count["good"]), (None, 1, 2))

    def test_client_ignores_the_wrong_answer(self):
        for answer in (rtu(2, 4, 2, 0, 1), rtu(1, 3, 2, 0, 1), rtu(1, 4, 4, 0, 1, 0, 1), rtu(1, 4, 2, 0, 1)[:-1] + b"x"):
            d, k = self.client()
            self.assertEqual(value(feed(d, (10, answer), length=40), d, "temp"), 0)
        d, k = self.client()
        self.assertIsNone(value(feed(d, (10, rtu(1, 0x84, 2)), length=40), d, "temp"))


MAIN = r"""
#include <stdio.h>
#include <stdint.h>
static uint32_t clock_ms; static uint8_t in[4][4096]; static unsigned head[4], tail[4];
static uint32_t bf_now(void) { return clock_ms; }
static int16_t bf_link_read(uint8_t i) { return head[i] < tail[i] ? in[i][head[i]++] : -1; }
static void bf_link_write(uint8_t i, const uint8_t *p, uint16_t n) { printf("%lu tx %u ", (unsigned long)clock_ms, i); while (n--) printf("%02x", *p++); puts(""); }
#include "bench_logic.h"
static void user_event(const bench_event *e) { if (e->event == BENCH_EVENT_OVERFLOW) puts("overflow"); }
static inline void user_action(uint32_t id) { (void)id; }
int main(void) {
  char kind; unsigned long a; long b; unsigned i;
  while (scanf(" %c %lu %ld", &kind, &a, &b) == 3) {
    if (kind == 'b') { if (head[a] == tail[a]) head[a] = tail[a] = 0; in[a][tail[a]++] = (uint8_t)b; }
    if (kind == 'v') bench_set((uint32_t)a, (int32_t)b);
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


def random_project(rng, seed):
    d = make("megaatmega2560", bus="UART1")
    d = m.assign(d, ["UART2", "UART3"])
    project.fill_ids(d)
    names = [variable(d, f"v{i}", rng.choice((-40000, 0)), rng.choice((300, 70000)), known=rng.random() < 0.8, age=rng.choice((0, 0, 90))) for i in range(5)]
    names.append(variable(d, "flag", type="Yes / No"))
    kinds = [link.KINDS[(seed + i) % 4] for i in range(1 + seed % 3)]
    for kind in kinds:
        settings = dict(
            address=rng.choice((1, 7)), addressed=rng.random() < 0.5, start=rng.choice(("AA 55", "7E", "AA AA")), check=rng.choice(link.CHECKS),
            order=rng.choice(("Little", "Big")), sequence=rng.random() < 0.5, window=rng.choice((0, 30)), gap=rng.choice((3, 9)),
            period=rng.choice((20, 70)), timeout=rng.choice((10, 25)), retries=rng.randint(0, 2),
        )
        own = []
        if kind.startswith("Modbus"):
            at = 0
            for i in range(rng.randint(1, 7)):
                table = rng.choice(link.TABLES)
                write = table in (link.TABLES[0], link.TABLES[3]) and rng.random() < 0.5
                own.append(dict(name=f"r{i}", table=table, address=at, type=rng.choice(link.TYPES[2:]), swap=rng.random() < 0.5, var=rng.choice(names), write=write))
                at += rng.choice((1, 2, 2, 2)) if link.words({**link.REGISTER, **own[-1]}) == 1 else 2
        else:
            for i in range(rng.randint(1, 5)):
                own.append(dict(name=f"m{i}", code=i + (0xC0 if kind == "SLIP" else 1), send=i % 2 == 1, fields=[
                    field(f"f{n}", rng.choice(link.TYPES), x if rng.random() < 0.8 else "", rng.randint(0, 99)) for n, x in enumerate(rng.sample(names, rng.randint(0, 5)))
                ]))
        k = add(d, kind, own, **settings)
        for x in items(k):
            if len(d["rules"]) < 20 and not x.get("send"):
                rule(d, dict(type="Frame", source=x["id"]), [dict(do="Variable", target=names[0], op="Add", value=1)], fresh("event"))
            if x.get("send") or (x.get("write") and kind == link.KINDS[3]):
                rule(d, dict(type="Timer", ms=rng.randint(15, 60)), [dict(do="Transmit", target=x["id"])], fresh("event"))
    d["rules"] = d["rules"][:32]
    return d


def items(k):
    return k["registers"] or k["messages"]


def traffic(rng, d, k):
    """Bytes that are nearly right for a link."""
    k = link.full(k)
    own = link.items(k)
    if link.modbus(k):
        x = rng.choice(own)
        address = rng.choice((k["address"], k["address"], k["address"], 0, 3))
        if k["kind"] == link.KINDS[2]:
            fc = rng.choice((1, 2, 3, 4, 5, 6, 15, 16, 16, 3, 9))
            n = rng.choice((1, 1, 2, 3, 40, 200))
            q = [address, fc, 0, x["address"] + rng.choice((0, 0, 0, 1)), 0, n]
            if fc == 5:
                q[4:] = rng.choice(([255, 0], [0, 0], [1, 0]))
            if fc == 6:
                q[4:] = [rng.choice((0, 1, 200)), rng.randrange(256)]
            if fc in (15, 16):
                size = (n + 7) // 8 if fc == 15 else n * 2
                q += [size & 255] + [rng.choice((0, 0, 1, 255)) for _ in range(size)]
        else:
            fc = 5 if x["write"] and x["table"] == "Coil" else 6 if x["write"] else (1, 2, 4, 3)[link.TABLES.index(x["table"])]
            size = 1 if x["table"] in link.TABLES[:2] else 2 * link.words(x)
            if x["write"]:
                q = [address, 16 if link.words(x) == 2 and fc == 6 else fc, 0, x["address"], 0, 1]
            else:
                q = [address, fc, size] + [rng.choice((0, 0, 1, 255)) for _ in range(size)]
            if rng.random() < 0.1:
                q[1] |= 128
        data = rtu(*q)
    else:
        choices = [x for x in own if not x["send"]] or own
        x = rng.choice(choices)
        body = bytes([k["address"] if rng.random() < 0.9 else 5] * k["addressed"] + [x["code"]] + [rng.randrange(3)] * k["sequence"])
        for f in x["fields"]:
            body += bytes(rng.choice((0, 0, 1, 0xC0, 0xDB, 255)) for _ in range(link.SIZE[f["type"]]))
        data = frame(k, *body)
    roll = rng.random()
    if roll < 0.15 and data:
        i = rng.randrange(len(data))
        data = data[:i] + bytes([rng.randrange(256)]) + data[i + 1 :]
    elif roll < 0.2:
        data = data[: rng.randrange(len(data) + 1)]
    elif roll < 0.25:
        data = bytes(rng.choice((0xAA, 0x55, 0x7E, 0xC0, 0xDB, 1)) for _ in range(rng.randrange(90)))
    return data


@unittest.skipUnless(shutil.which("gcc") and shutil.which("g++"), "needs a host compiler")
class Firmware(unittest.TestCase):
    def test_matches_the_preview(self):
        total = [0] * 6
        with TemporaryDirectory() as tmp, ThreadPoolExecutor(4) as pool:
            for counts in pool.map(lambda seed: self.compare(seed, Path(tmp) / str(seed)), range(48)):
                total = [a + b for a, b in zip(total, counts)]
        self.assertTrue(all(x > 20 for x in total), total)

    def compare(self, seed, folder):
        rng = random.Random(seed)
        d = random_project(rng, seed)
        self.assertEqual(errors(d), [], seed)
        folder.mkdir()
        (folder / "bench_logic.h").write_text(mcu_logic_c.generate(d))
        plus = seed % 2
        source = folder / ("main.cpp" if plus else "main.c")
        source.write_text(f"#define VARS {len(d['variables'])}\n" + MAIN)
        flags = ["-Wall", "-Wextra", "-Werror", "-Wno-unused-function", "-O1"] + ([] if plus else ["-std=c99"])
        exe = folder / "run.exe"
        built = subprocess.run([shutil.which("g++" if plus else "gcc"), *flags, "-o", str(exe), str(source)], capture_output=True, text=True)
        self.assertEqual(built.returncode, 0, built.stderr[:3000])
        start = rng.choice((0, (1 << 32) - 700))
        engine = mcu_sim.Engine(d, start)
        lines, expected, now, queue = [], [], start, []
        for _ in range(1500):
            now = (now + rng.choice((1, 1, 1, 2, 5))) % (1 << 32)
            if rng.random() < 0.15:
                i = rng.randrange(len(d["links"]))
                data = traffic(rng, d, d["links"][i])
                cut = rng.choice((0, 0, 0, rng.randrange(len(data) + 1)))
                queue += [(i, data[:cut])] * bool(cut) + [(i, data[cut:])]
            if queue:
                i, data = queue.pop(0)
                lines += [f"b {i} {b}" for b in data]
                engine.ports[i].waiting += data
            if rng.random() < 0.03:
                v = rng.choice(d["variables"])
                x = rng.randint(-50, 400)
                lines.append(f"v {int(v['id'][4:12], 16)} {x}")
                engine.clock = engine.clock
                engine.set(v["id"], x)
            before = len(engine.log)
            lines.append(f"p {now} 0")
            engine.poll(now)
            for e in engine.log[before:]:
                if e[1] == "tx":
                    expected.append(f"{e[0]} tx {[k['id'] for k in d['links']].index(e[2])} {e[3].hex()}")
                if e[1] == "overflow":
                    expected.append("overflow")
            expected.append(
                "".join(f" {v.value}/{int(v.known)}" for v in engine.variables.values())
                + "".join(" " + ",".join(str(p.count[c]) for c in link.COUNTERS) for p in engine.ports)
            )
        actual = subprocess.run([str(exe)], input="\n".join(lines), capture_output=True, text=True, check=True).stdout.splitlines()
        for n, (x, y) in enumerate(zip(actual, expected)):
            self.assertEqual(x, y, f"seed {seed} {[k['kind'] for k in d['links']]} line {n}: {actual[max(0, n - 3):n]}")
        self.assertEqual(len(actual), len(expected))
        return [sum(p.count[c] for p in engine.ports) for c in link.COUNTERS]


class Project(unittest.TestCase):
    def test_frameworks(self):
        for board, fw, bus, text in (
            ("uno", "Arduino", "UART", "Serial.read()"), ("esp32dev", "ESP-IDF", "UART2", "uart_read_bytes(UART_NUM_2"),
            ("pico", "Pico SDK", "UART", "uart_getc(uart0)"), ("bluepill_f103c8", "STM32Cube", "UART", "bf_uart_dma"),
        ):
            d = make(board, fw, bus)
            if fw == "STM32Cube":
                d["buses"][bus]["dma"] = True
            add(d, "Start bytes", [dict(name="a", fields=[])])
            self.assertEqual(errors(d), [], board)
            self.assertIn(text, "\n".join(str(x) for x in gen.files(d).values()), board)

    def test_direction_pin(self):
        d, k = framed()
        d["rules"] = []
        k["direction"] = d["pins"]["IO18"]["id"]
        self.assertEqual(errors(d), [])
        text = gen.files(d)["src/main.cpp"]
        self.assertRegex(text, r"digitalWrite\(\w+, 1 \? HIGH : LOW\); Serial2.write\(data, n\); Serial2.flush\(\); digitalWrite\(\w+, 0 \? HIGH : LOW\); break;")

    def test_identity_history_and_copies(self):
        d, k = framed()
        plain = project.token(d)
        d["links"][0]["gap"] = 60
        self.assertNotEqual(project.token(d), plain)
        old = m.decode(m.encode(d)) if hasattr(m, "encode") else d
        copy = project.duplicate(d, "copy")
        self.assertEqual(errors(copy), [])
        self.assertNotEqual(copy["links"][0]["messages"][0]["id"], k["messages"][0]["id"])
        copy = project.duplicate(d, "x")
        import copy as c

        new = c.deepcopy(d)
        new["links"][0]["messages"][0]["code"] = 9
        self.assertEqual([r[:3] for r in mcu_history.differences(d, new)], [("Protocols", "drive", "code")])
        self.assertEqual(list(project.unknown(d)), [])
        t = mcu_templates.create(d, "link", chosen=[d["rules"][0]["id"]])
        self.assertEqual(len(mcu_templates.check(t)["data"]["links"]), 1)


class Editors(test_mcu_logic.Editors):
    """The window. The base class only provides the open configurator."""

    def test_window(self):
        ui = self.ui
        d = make(IO18=m.pin_config("Output"))
        speed = variable(d, "speed")
        self.load(d)
        view = ui.protocols()
        view.edit()
        self.assertIn("Add a protocol first", self.errors.pop())
        dialog = LinkDialog(view, None)
        dialog.extra.vars["sequence"].set(True)
        dialog.accept()
        self.assertEqual(ui.data["links"][0]["bus"], "UART2")
        self.assertIn("needs 1 to 32", view.links.set("0", "state"))
        dialog = MessageDialog(view, 0, None)
        dialog.vars["name"].set("speed")
        dialog.vars["type"].set("i16")
        dialog.vars["var"].set("speed")
        dialog.add()
        dialog.accept()
        self.assertEqual(ui.data["links"][0]["messages"][0]["fields"], [field("speed", "i16", speed)])
        view.items.selection_set("0")
        view.example()
        view.example()
        view.parse()
        self.assertIn("1 accepted, 1 repeated", view.summary.cget("text"))
        dialog = MessageDialog(view, 0, None)
        dialog.form.vars["code"].set("1")
        dialog.accept()
        self.assertIn("same code", self.errors.pop())
        dialog.win.destroy()
        view.bytes.insert("end", "zz")
        view.parse()
        self.assertIn("Line 3", self.errors.pop())
        dialog = LinkDialog(view, 0)
        self.assertNotIn("Modbus server", dialog.form.maps["kind"])
        dialog.win.destroy()
        view.delete()
        self.assertNotIn("links", ui.data)
        dialog = LinkDialog(view, None)
        dialog.form.vars["kind"].set("Modbus server")
        self.assertEqual(dialog.extra.vars["gap"].get(), "4")
        dialog.accept()
        dialog = RegisterDialog(view, 0, None)
        dialog.accept()
        view.bytes.delete("1.0", "end")
        view.example()
        view.parse()
        self.assertIn("sends 01 03 02 00 00", view.result.get("1.0", "end"))
        self.assertEqual(self.errors, [])
        view.win.destroy()


for name in dir(Editors):  # Only the setup of the base class is wanted, not its tests again.
    if name.startswith("test_") and name not in vars(Editors):
        setattr(Editors, name, None)


if __name__ == "__main__":
    unittest.main()
