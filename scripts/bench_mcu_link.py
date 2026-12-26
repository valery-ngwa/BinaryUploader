"""Protocol designer: links, their messages or registers, and an offline test with recorded bytes."""

import re
import tkinter as tk
from copy import deepcopy
from pathlib import Path
from tkinter import filedialog, ttk

import mcu_link as link
import mcu_logic as logic
import mcu_net
import mcu_model as model
import mcu_project
import mcu_sim
from bench_mcu_dialogs import fill, show_text, text_box, tree, window
from bench_mcu_logic import Form, buttons_row, footer, names, new_errors

LIMIT = 200000


def recorded(text):
    """(ms, bytes) of each line. A line is "120 AA 55 01" with a colon after the time, or only bytes."""
    out, now = [], 0
    for n, line in enumerate(text.splitlines(), 1):
        line = line.split("#")[0].strip()
        if not line:
            continue
        time, mark, rest = line.partition(":")
        try:
            if mark:
                now = int(time)
            data = bytes.fromhex((rest if mark else line).replace("0x", " ").replace(",", " "))
        except ValueError:
            raise ValueError(f"Line {n}: use a time, a colon and bytes, such as 120: AA 55 01.") from None
        if not 0 <= now <= 600000 or (out and now < out[-1][0]):
            raise ValueError(f"Line {n}: use rising times up to 600000 ms.")
        out.append((now, data))
        now += 100
    if sum(len(b) for _, b in out) > LIMIT:
        raise ValueError(f"Use at most {LIMIT} bytes.")
    return out


def recorded_packets(k, text):
    """(ms, packet) of each line. A line is "120: speed 12 00", with the name of a message and its content."""
    out, now = [], 0
    for n, line in enumerate(text.splitlines(), 1):
        line = line.split("#")[0].strip()
        if not line:
            continue
        time, mark, rest = line.partition(":")
        if mark:
            try:
                now = int(time)
            except ValueError:
                raise ValueError(f"Line {n}: use a time, a colon and a message.") from None
        value = mcu_sim.packet(k, rest if mark else line, f"Line {n}")
        if not 0 <= now <= 600000 or (out and now < out[-1][0]):
            raise ValueError(f"Line {n}: use rising times up to 600000 ms.")
        out.append((now, value))
        now += 100
    if len(out) > LIMIT // 8:
        raise ValueError(f"Use at most {LIMIT // 8} messages.")
    return out


def parsed(d, k, chunks):
    """Lines of the preview for bytes that one link receives. Rules and timers run too."""
    script = [(at, k["id"], data) for at, data in chunks]
    engine = mcu_sim.run(d, script, (chunks[-1][0] if chunks else 0) + 2 * k["gap"] + 50)
    port = engine.ports[[x["id"] for x in d["links"]].index(k["id"])]
    # The simulator records nothing for skipped bytes, so the counters are part of the result.
    return engine.trace, dict(port.count)


HINTS = {
    "CAN": "Set the bus speed on the Buses page. Each message has an identifier and at most 8 bytes.",
    "MQTT": "The board joins your Wi-Fi network and the broker. Both are named only in bench_secrets.h, never in the project.",
    "HTTP server": "The board answers in your Wi-Fi network. Reading needs a token when you set one in bench_secrets.h, changing always does. The connection is not encrypted.",
    "ESP-NOW": "Boards talk directly without a network. The other board needs the same messages and channel.",
    "BLE": "A phone or computer finds the board by its name. Each message is one characteristic.",
    "TCP": "One partner at a time. The Wi-Fi network is named only in bench_secrets.h, never in the project.",
    "USB": "Uses the USB serial port of the board. Live diagnostics and text messages of rules need the same port, so they have to be off.",
}


class LinkWindow:
    def __init__(self, ui):
        self.ui = ui
        self.win = window(ui, "Protocols", (1080, 700))
        tabs = self.tabs = ttk.Notebook(self.win)
        tabs.pack(fill="both", expand=True, padx=12, pady=12)
        page = ttk.Frame(tabs, padding=10)
        tabs.add(page, text="Protocols")
        columns = {"name": ("Protocol", 160), "kind": ("Kind", 130), "bus": ("Bus", 90), "check": ("Check", 90), "state": ("State", 480)}
        self.links = tree(page, columns, 4)
        self.links.panel.pack(fill="x")
        buttons_row(
            page, ("Add...", lambda: LinkDialog(self, None)), ("Edit...", self.edit), ("Delete", self.delete), ("Supported combinations", self.matrix), ("Networks and passwords", self.private)
        ).pack(anchor="w", pady=(8, 12))
        self.title = ttk.Label(page)
        self.title.pack(anchor="w", pady=(0, 4))
        lower = buttons_row(page, ("Add...", lambda: self.item(True)), ("Edit...", lambda: self.item(False)), ("Remove", self.remove_item))
        lower.pack(side="bottom", anchor="w", pady=(8, 0))
        self.layout = ttk.Label(page, wraplength=1000, justify="left")
        self.layout.pack(side="bottom", anchor="w", pady=(8, 0))
        self.items = tree(page, {"name": ("Name", 160), "way": ("Direction", 130), "code": ("Code or address", 190), "content": ("Content", 480)}, 8)
        self.items.panel.pack(fill="both", expand=True)
        self.links.bind("<<TreeviewSelect>>", lambda e: self.show_items())
        self.links.bind("<Double-1>", lambda e: self.edit())
        self.items.bind("<<TreeviewSelect>>", lambda e: self.show_layout())
        self.items.bind("<Double-1>", lambda e: self.item(False))
        self.make_test()
        self.refresh()

    def make_test(self):
        page = ttk.Frame(self.tabs, padding=10)
        self.tabs.add(page, text="Offline test")
        ttk.Label(
            page, wraplength=1000,
            text="What the selected protocol receives, one line for each moment: time in ms, a colon and the bytes. CAN and network protocols use the name of the message before its bytes or numbers. Nothing is sent to a board.",
        ).pack(anchor="w")
        self.bytes = text_box(self.ui, page, height=9)
        self.bytes.configure(state="normal")
        self.bytes.pack(fill="x", pady=8)
        buttons_row(
            page, ("Parse", self.parse), ("Example frame", self.example), ("Open...", self.open), ("Save...", self.save)
        ).pack(anchor="w")
        self.summary = ttk.Label(page, wraplength=1000)
        self.summary.pack(anchor="w", pady=8)
        self.result = text_box(self.ui, page)
        self.result.pack(fill="both", expand=True)

    # ---- lists

    def refresh(self, choose=None):
        d = self.ui.data
        choose = choose or self.links.selection()
        self.links.delete(*self.links.get_children())
        found = [(level, text) for level, _, text in model.validate(d)]
        for i, k in enumerate(link.links(d)):
            mine = [t.partition(f"Protocol {k['name']}")[2].lstrip(":, ") for _, t in sorted(found, key=lambda x: x[0] != "Error") if t.startswith(f"Protocol {k['name']}")]
            check = "CRC16" if link.modbus(k) else "from the driver" if link.packets(k) else k["check"]
            self.links.insert("", "end", iid=str(i), values=(k["name"], k["kind"], k["bus"], check, mine[0] if mine else "OK"))
        rows = self.links.get_children()
        if rows:
            self.links.selection_set(choose[0] if choose and choose[0] in rows else rows[0])
        self.show_items()

    def index(self):
        chosen = self.links.selection()
        return int(chosen[0]) if chosen else None

    def current(self):
        i = self.index()
        if i is None:
            self.ui.error("Add a protocol first.")
            return None
        return link.links(self.ui.data)[i]

    def show_items(self):
        d, i = self.ui.data, self.index()
        self.items.delete(*self.items.get_children())
        if i is None:
            self.title.configure(text="Add a protocol for a UART, CAN, USB or network connection.")
            return self.show_layout()
        k = link.links(d)[i]
        self.title.configure(text=("Registers of " if link.modbus(k) else "Messages of ") + k["name"])
        for n, x in enumerate(link.items(k)):
            if link.modbus(k):
                server = k["kind"] == link.KINDS[2]
                way = ("master may write" if x["write"] else "read-only") if server else "written by a rule" if x["write"] else "polled"
                kind = "bit" if x["table"] in link.TABLES[:2] else x["type"] + (", low word first" if x["swap"] and link.words(x) == 2 else "")
                row = (x["name"], way, f"{x['table']} {x['address']}", f"{logic.label(d, x['var'])} ({kind})")
            else:
                text = ", ".join(f"{f['name']} {f['type']} = " + (logic.label(d, f["var"]) if f["var"] else str(f["value"]) if x["send"] else "ignored") for f in x["fields"])
                way = "read by others" if x["send"] and k["kind"] == "HTTP server" else "sent by a rule" if x["send"] else "received"
                code = mcu_net.path(x) if k["kind"] == "HTTP server" else link.topic(x) if k["kind"] == "MQTT" else f"{x['code']} (0x{x['code']:02X})"
                row = (x["name"], way, code, text or "no fields")
            self.items.insert("", "end", iid=str(n), values=row)
        self.show_layout()

    def show_layout(self):
        i, chosen = self.index(), self.items.selection()
        text = ""
        if i is not None and chosen:
            k = link.links(self.ui.data)[i]
            if link.modbus(k):
                text = "Addresses count from 0 here. A device manual that writes 40001 means holding register 0."
            elif k["kind"] in link.TEXT:
                x = link.items(k)[int(chosen[0])]
                text = "Text such as " + (", ".join(str(n + 1) for n in range(len(x["fields"]))) or "nothing") + ", one whole number for each field. The number type is not used."
                if k["kind"] == "HTTP server":
                    text += f" {'Read' if x['send'] else 'Change'} it with {'GET' if x['send'] else 'POST'} http://<address of the board>:{k['port']}{mcu_net.path(x)}. Changes need the token from bench_secrets.h."
            else:
                x = link.items(k)[int(chosen[0])]
                text = f"{link.length(k, x)} bytes: " + " | ".join(f"{name} {size}" for name, size in link.layout(k, x))
                text += ". SLIP adds a mark before and after, and one byte for each C0 or DB inside." if k["kind"] == link.KINDS[1] else ""
                if k["kind"] == "BLE":
                    text += f"\nService {mcu_net.uuid_text(k)}, characteristic {mcu_net.uuid_text(k, x['code'])}. " + ("The phone turns on notifications." if x["send"] else "The phone writes it.")
        self.layout.configure(text=text)

    # ---- changes

    def commit(self, d, choose=None):
        """True when the change adds no error. The project changes only then."""
        if not d["links"]:
            del d["links"]
        issues = new_errors(self.ui.data, d)
        if issues:
            self.ui.error("\n".join(issues))
            return False
        self.ui.commit(d)
        self.refresh(choose)
        return True

    def edit(self):
        if self.current():
            LinkDialog(self, self.index())

    def delete(self):
        if self.current():
            d = deepcopy(self.ui.data)
            del d["links"][self.index()]
            self.commit(d)

    def item(self, new):
        k = self.current()
        if not k:
            return
        chosen = self.items.selection()
        if not new and not chosen:
            return
        (RegisterDialog if link.modbus(k) else MessageDialog)(self, self.index(), None if new else int(chosen[0]))

    def remove_item(self):
        chosen = self.items.selection()
        if chosen:
            d = deepcopy(self.ui.data)
            k = d["links"][self.index()]
            own = k["registers" if link.modbus(k) else "messages"]
            del own[int(chosen[0])]
            self.commit(d)

    def put(self, index, key, at, value):
        d = deepcopy(self.ui.data)
        own = d["links"][index].setdefault(key, [])
        if at is None:
            own.append(value)
        else:
            own[at] = value
        return self.commit(d)

    def private(self):
        text = mcu_net.example(self.ui.data)
        intro = (
            "The names of networks, passwords and broker addresses are never stored in a project. An export contains the file "
            "src/bench_secrets.example.h. Copy it to src/bench_secrets.h and enter your values there. Bench Flasher does not read that file. "
            "Keep it out of version control. Without it the project builds, but the board stays offline.\n\n"
        )
        show_text(self.ui, "Networks and passwords", intro + (text or "This project needs no private values."))

    def matrix(self):
        rows = [f"{what}\n    {where}\n    {note}" for what, where, note in link.MATRIX]
        show_text(self.ui, "Supported combinations", "\n\n".join(rows))

    # ---- offline test

    def parse(self):
        k = self.current()
        if not k:
            return
        try:
            text = self.bytes.get("1.0", "end")
            chunks = recorded_packets(k, text) if link.packets(k) else recorded(text)
            trace, count = parsed(self.ui.data, k, chunks)
        except ValueError as exc:
            return self.ui.error(exc)
        words = dict(good="accepted", bad="damaged or unknown", repeated="repeated", rejected="rejected", unsent="not sent", silent="without answer")
        self.summary.configure(text=f"{k['name']}: " + ", ".join(f"{n} {words[c]}" for c, n in count.items() if n or c == "good") + ".")
        fill(self.result, "\n".join(f"{at:>7} ms  {text}" for at, text in trace) or "Nothing happened.")

    def example(self):
        """A valid frame for the selected message or register, with small values."""
        k = self.current()
        own = link.items(k) if k else []
        chosen = self.items.selection()
        x = own[int(chosen[0])] if chosen else next((x for x in own if not x.get("send")), None)
        if x is None:
            return self.ui.error("Add a message or register first.") if k else None
        address = bytes([k["address"]])
        if link.modbus(k):
            at, bit = x["address"].to_bytes(2, "big"), x["table"] in link.TABLES[:2]
            read = (1, 2, 4, 3)[link.TABLES.index(x["table"])]
            if k["kind"] == link.KINDS[2]:
                data = address + bytes([read]) + at + bytes([0, link.words(x)])
            elif x["write"]:
                return self.ui.error("Choose a polled register. Its example is the answer of the other device.")
            else:
                data = address + bytes([read]) + (b"\x01\x01" if bit else bytes([2 * link.words(x)]) + bytes(2 * link.words(x)))
            data += link.checksum("CRC16", data)
        elif x["send"]:
            return self.ui.error("Choose a received message.")
        elif link.packets(k):
            zeros = b"\1" * k["sequence"] + bytes(link.length(k, x) - k["sequence"])
            data = f"{x['name']} " + (", ".join("0" for _ in x["fields"]) if k["kind"] in link.TEXT else zeros.hex(" ").upper())
        else:
            data = address * k["addressed"] + bytes([x["code"]]) + b"\1" * k["sequence"] + bytes(sum(link.SIZE[f["type"]] for f in x["fields"]))
            data += link.checksum(k["check"], data)
            data = link.slip(data) if k["kind"] == link.KINDS[1] else link.starts(k) + data
        text = self.bytes.get("1.0", "end").strip()
        try:
            at = (recorded_packets(k, text) if link.packets(k) else recorded(text))[-1][0] + 100 if text else 100
        except (ValueError, IndexError):
            at = 100
        content = data if isinstance(data, str) else data.hex(" ").upper()
        self.bytes.insert("end", f"{at}: {content}\n")

    def open(self):
        path = filedialog.askopenfilename(parent=self.win, filetypes=[("Recorded bytes", "*.txt"), ("All files", "*.*")])
        if path:
            try:
                if Path(path).stat().st_size > 5 * LIMIT:
                    raise ValueError("The file is too large.")
                text = Path(path).read_text(encoding="utf8")
                k = self.current()
                if k and not link.packets(k):
                    recorded(text)
            except (OSError, ValueError) as exc:
                return self.ui.error(exc)
            self.bytes.delete("1.0", "end")
            self.bytes.insert("1.0", text)

    def save(self):
        path = filedialog.asksaveasfilename(parent=self.win, defaultextension=".txt", filetypes=[("Recorded bytes", "*.txt")])
        if path:
            try:
                Path(path).write_text(self.bytes.get("1.0", "end"), encoding="utf8")
            except OSError as exc:
                self.ui.error(exc)


class LinkDialog:
    def __init__(self, owner, index):
        self.owner, self.ui, self.index = owner, owner.ui, index
        d = self.ui.data
        kinds = [x for x in link.KINDS if link.carriers(d, x)]
        if not kinds:
            return self.ui.error("Configure a UART on the Buses page first.")
        self.k = k = link.links(d)[index] if index is not None else dict(link.fresh(d), kind=kinds[0])
        if index is not None:  # The kind can change only while the messages keep their meaning.
            group = lambda x: "Modbus" if x.startswith("Modbus") else x if x in link.PACKETS else ""
            kinds = [x for x in link.KINDS if group(x) == group(k["kind"])]
        self.win = win = window(self.ui, "Protocol")
        body = ttk.Frame(win, padding=16)
        body.pack(fill="both", expand=True)
        footer(body, win, "Apply", self.accept)
        self.form = f = Form(body)
        f.frame.pack(fill="x")
        f.add("name", "Name", k["name"], note="shown to phones" if k["kind"] == "BLE" else "")
        kind = f.add("kind", "Kind", k["kind"], kinds)
        kind.trace_add("write", lambda *_: self.more())
        self.slot = ttk.Frame(body)
        self.slot.pack(fill="x", pady=(8, 0))
        self.hint = ttk.Label(body, wraplength=520, justify="left")
        self.hint.pack(anchor="w", pady=(10, 0))
        self.more()

    def more(self, bus=None):
        for w in self.slot.winfo_children():
            w.destroy()
        d, k, kind = self.ui.data, self.k, self.form.vars["kind"].get()
        self.extra = f = Form(self.slot)
        f.frame.pack(fill="x")
        buses = link.carriers(d, kind)
        bus = bus or (k["bus"] if k["bus"] in buses else next(iter(buses), ""))
        chosen = f.add("bus", "Connection", bus, buses)
        chosen.trace_add("write", lambda *_: self.more(chosen.get()))
        self.hint.configure(text=HINTS.get(kind, HINTS.get(bus, "")))
        order = lambda: f.add("order", "Byte order of numbers", k["order"], {"Low byte first": "Little", "High byte first": "Big"})
        if kind == "CAN":
            f.add("extended", "Long identifiers", k["extended"], note="29 instead of 11 bits")
            f.add("listen", "Only listen", k["listen"], note="never disturbs the bus, not even with an acknowledge")
            order()
        elif kind == "MQTT":
            f.add("stale", "Accept kept values", k["stale"], note="old values that the broker sends after a new connection")
            f.add("retain", "Broker keeps sent values", k["retain"])
        elif kind == "HTTP server":
            f.add("port", "Port", k["port"] if self.index is not None else 80)
        elif kind == "ESP-NOW":
            f.add("peer", "Hardware address of the other board", k["peer"], note="such as 24:6F:28:01:02:03, empty for all")
            f.add("channel", "Radio channel", k["channel"], note="1-13. A Wi-Fi network decides it otherwise")
            order()
        elif kind == "BLE":
            f.add("secure", "Only paired devices", k["secure"])
            order()
        if kind in ("CAN", "ESP-NOW", "BLE"):
            f.add("sequence", "Messages contain a number", k["sequence"], note="a repeated number is ignored")
            f.add("window", "Ignore a repeat for", k["window"], note="ms, 0 always")
        if kind in link.PACKETS:
            return
        if bus == "TCP":
            f.add("peer", "Connect to", k["peer"], note="address such as 192.168.1.20, empty to wait for a partner")
            f.add("port", "Port", k["port"])
        elif bus != "USB":
            f.add("direction", "RS485 direction pin", k["direction"], {"None": "", **names(d, "output")}, note="active while sending")
        gap = 4 if kind.startswith("Modbus") and self.index is None and k["gap"] == link.LINK["gap"] else k["gap"]
        f.add("gap", "Pause that ends a frame", gap, note="ms, about 4 for Modbus on a wire, more on a network")
        f.add("address", "Address", k["address"], note="1-247 for Modbus")
        if kind.startswith("Modbus"):
            if kind == link.KINDS[3]:
                f.add("period", "Read all registers every", k["period"], note="ms")
                f.add("timeout", "Wait for an answer", k["timeout"], note="ms")
                f.add("retries", "Repeat a request", k["retries"], note="times, then its value becomes unknown")
            return
        f.add("addressed", "Frames contain the address", k["addressed"])
        if kind == link.KINDS[0]:
            f.add("start", "Start bytes", k["start"], note="one or two, such as AA 55")
        f.add("check", "Checksum", k["check"], link.CHECKS)
        order()
        f.add("sequence", "Frames contain a number", k["sequence"], note="a repeated number is ignored")
        f.add("window", "Ignore a repeat for", k["window"], note="ms, 0 always")

    def accept(self):
        try:
            k = {**self.k, **self.form.get(), **self.extra.get()}
        except ValueError as exc:
            return self.ui.error(exc)
        for key in ("direction", "sequence", "peer"):  # A hidden setting must not stay in force.
            if key not in self.extra.vars:
                k[key] = link.LINK[key]
        d = deepcopy(self.ui.data)
        own = d.setdefault("links", [])
        if self.index is None:
            own.append(k)
        else:
            own[self.index] = k
        # A new protocol has no messages yet. That one error is expected and stays visible in the list.
        issues = [x for x in new_errors(self.ui.data, d) if "needs 1 to" not in x]
        if issues:
            return self.ui.error("\n".join(issues))
        self.ui.commit(d)
        self.owner.refresh((str(len(own) - 1 if self.index is None else self.index),))
        self.win.destroy()


class MessageDialog:
    def __init__(self, owner, index, at):
        self.owner, self.ui, self.index, self.at = owner, owner.ui, index, at
        k = link.links(self.ui.data)[index]
        own = link.items(k)
        taken = [x["name"] for x in own]
        self.m = m = deepcopy(own[at]) if at is not None else dict(
            link.MESSAGE, id=mcu_project.fresh("message"), name=logic.unused("message", taken), fields=[],
            code=next(n for n in range(1, 257) if n not in [x["code"] for x in own]),
        )
        self.win = win = window(self.ui, "Message", (760, 560))
        body = ttk.Frame(win, padding=16)
        body.pack(fill="both", expand=True)
        footer(body, win, "Apply", self.accept)
        self.form = f = Form(body)
        f.frame.pack(fill="x")
        f.add("name", "Name", m["name"])
        if k["kind"] in link.TEXT:
            what = "Topic" if k["kind"] == "MQTT" else "Path"
            f.add("topic", what, m["topic"], note="such as home/lamp, empty for the name")
        else:
            f.add("code", "Identifier" if k["kind"] == "CAN" else "Code", m["code"], note="also as 0x1A0" if k["kind"] == "CAN" else "0-255, tells messages apart")
            f.numbers.discard("code")
        read = k["kind"] == "HTTP server"
        f.add("send", "Others read it" if read else "Sent by this board", m["send"], note="otherwise they change it" if read else "otherwise it is received")
        box = ttk.LabelFrame(body, text="Fields in their order", padding=8)
        box.pack(fill="both", expand=True, pady=(12, 0))
        line = ttk.Frame(box)
        line.pack(fill="x", pady=(0, 6))
        self.vars = {}
        variables = {"No variable": "", **names(self.ui.data, "number")}
        self.table = variables
        for key, title, choices, width in (("name", "Name", None, 14), ("type", "Type", link.TYPES, 6), ("var", "Variable", list(variables), 18), ("value", "Fixed value", None, 9)):
            ttk.Label(line, text=title).pack(side="left")
            self.vars[key] = var = tk.StringVar(value=dict(type="u16", var="No variable", value="0").get(key, ""))
            w = ttk.Combobox(line, textvariable=var, values=choices, state="readonly", width=width) if choices else ttk.Entry(line, textvariable=var, width=width)
            w.pack(side="left", padx=(4, 10))
        buttons_row(
            box, ("Add", self.add), ("Replace", self.replace), ("Up", lambda: self.shift(-1)), ("Down", lambda: self.shift(1)), ("Remove", self.remove)
        ).pack(anchor="w", pady=(0, 6))
        self.fields = tree(box, {"name": ("Name", 180), "type": ("Type", 80), "var": ("Variable", 200), "value": ("Fixed value", 120)}, 7)
        self.fields.panel.pack(fill="both", expand=True)
        self.fields.bind("<<TreeviewSelect>>", lambda e: self.pick())
        self.show()

    def show(self, choose=None):
        self.fields.delete(*self.fields.get_children())
        for i, f in enumerate(self.m["fields"]):
            name = logic.label(self.ui.data, f["var"]) if f["var"] else "none"
            self.fields.insert("", "end", iid=str(i), values=(f["name"], f["type"], name, "" if f["var"] else f["value"]))
        if choose is not None and self.m["fields"]:
            self.fields.selection_set(str(max(0, min(choose, len(self.m["fields"]) - 1))))

    def selected(self):
        chosen = self.fields.selection()
        return int(chosen[0]) if chosen else None

    def pick(self):
        i = self.selected()
        if i is not None:
            f = self.m["fields"][i]
            shown = next((t for t, v in self.table.items() if v == f["var"]), "No variable")
            for key, value in dict(name=f["name"], type=f["type"], var=shown, value=str(f["value"])).items():
                self.vars[key].set(value)

    def read(self):
        value = self.vars["value"].get().strip()
        if not re.fullmatch(r"-?[0-9]{1,10}", value):
            raise ValueError("Use a whole number as fixed value.")
        return dict(name=self.vars["name"].get().strip(), type=self.vars["type"].get(), var=self.table[self.vars["var"].get()], value=int(value))

    def change(self, fn):
        try:
            f = self.read()
        except ValueError as exc:
            return self.ui.error(exc)
        if not model.valid_label(f["name"]):
            return self.ui.error("Give the field a name with only letters, digits and underscores.")
        fn(f)

    def add(self):
        def run(f):
            i = self.selected()
            i = len(self.m["fields"]) if i is None else i + 1
            self.m["fields"].insert(i, f)
            self.show(i)

        self.change(run)

    def replace(self):
        i = self.selected()
        if i is not None:
            self.change(lambda f: (self.m["fields"].__setitem__(i, f), self.show(i)))

    def remove(self):
        i = self.selected()
        if i is not None:
            del self.m["fields"][i]
            self.show(i)

    def shift(self, by):
        i, own = self.selected(), self.m["fields"]
        if i is not None and 0 <= i + by < len(own):
            own[i], own[i + by] = own[i + by], own[i]
            self.show(i + by)

    def accept(self):
        try:
            m = {**self.m, **self.form.get()}
            m["code"] = int(str(m["code"]).strip(), 0)
        except ValueError:
            return self.ui.error("Use a whole number as code, such as 12 or 0x0C.")
        if self.owner.put(self.index, "messages", self.at, m):
            self.win.destroy()


class RegisterDialog:
    def __init__(self, owner, index, at):
        self.owner, self.ui, self.index, self.at = owner, owner.ui, index, at
        d = self.ui.data
        k = link.links(d)[index]
        own = link.items(k)
        table = names(d, "number")
        if not table:
            self.ui.error("Add a variable first. A register always belongs to one.")
            return
        self.x = x = own[at] if at is not None else dict(
            link.REGISTER, id=mcu_project.fresh("message"), name=logic.unused("register", [x["name"] for x in own]),
            address=max((x["address"] + link.words(x) for x in own), default=0), var=next(iter(table.values())),
        )
        self.win = win = window(self.ui, "Register")
        body = ttk.Frame(win, padding=16)
        body.pack(fill="both", expand=True)
        footer(body, win, "Apply", self.accept)
        self.form = f = Form(body)
        f.frame.pack(fill="x")
        f.add("name", "Name", x["name"])
        f.add("table", "Table", x["table"], link.TABLES)
        f.add("address", "Address", x["address"], note="counts from 0")
        f.add("type", "Number type", x["type"], link.TYPES[2:], note="not used for bits")
        f.add("swap", "Low word first", x["swap"], note="only for 32 bit numbers")
        f.add("var", "Variable", x["var"], table)
        server = k["kind"] == link.KINDS[2]
        f.add("write", "The master may write it" if server else "A rule writes it", x["write"], note="" if server else "otherwise it is polled")

    def accept(self):
        try:
            x = {**self.x, **self.form.get()}
        except ValueError as exc:
            return self.ui.error(exc)
        if self.owner.put(self.index, "registers", self.at, x):
            self.win.destroy()
