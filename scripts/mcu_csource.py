"""Read-only reader for C and C++ project sources: preprocessing, constants, calls and struct fields.

Nothing is compiled or executed. The text of a file is data. What cannot be decided from the text is
reported as unresolved instead of being guessed.
"""

import posixpath
import re
from dataclasses import dataclass, field

TOKEN = re.compile(
    r'"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\'|\d[\w.\']*|[A-Za-z_]\w*|<<=|>>=|->|::|<<|>>|<=|>=|==|!=|&&|\|\||[-+*/%&|^]=|\+\+|--|\S'
)
NAME = re.compile(r"[A-Za-z_]\w*")
NUMBER = re.compile(r"(0[xX][0-9a-fA-F']+|0[bB][01']+|\d[\d']*)([uUlL]*)$")
KEYWORDS = set("return else if while for switch case do sizeof new delete throw goto typedef using".split())
QUALIFIERS = {"static", "const", "constexpr", "volatile", "inline", "extern", "register"}
# Names that a compiler, core or SDK may define. Their state is not known without running a build.
OUTSIDE = re.compile(r"_|ARDUINO|CONFIG_|ESP_|ESP32|ESP8266|STM32|PICO_|AVR|BOARD_|USE_|HAL_")
# Headers that come with a framework. They are not part of the project, so they are not reported missing.
SDK = re.compile(
    r"(esp_|freertos|driver/|nvs|soc/|hal/|rom/|sdkconfig|lwip|mbedtls|pico/|hardware/|tusb|bsp/|stm32|core_cm|cmsis|avr/|util/|Arduino|Wire|SPI|SD\.h|EEPROM|WiFi|unity)"
)
DEPTH = 24


class Unresolved(ValueError):
    """The value is only known at run time, or its definition was not found."""


@dataclass(frozen=True)
class Token:
    text: str
    path: str
    line: int
    when: tuple = ()  # Conditions that could not be decided.


@dataclass
class Event:
    """A call, an object declaration or a struct field that was set, in source order."""

    kind: str  # call, object, struct, field
    name: str
    args: list = field(default_factory=list)
    owner: str = ""  # Object of a method call, type of a declaration, or struct variable.
    function: str = ""
    at: Token = None


def strip(text):
    """Blank out comments. Line numbers and strings stay as they are."""

    def blank(match):
        s = match.group()
        return s if s[0] in "\"'" else re.sub(r"[^\n]", " ", s)

    return re.sub(r'"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\'|//[^\n]*|/\*.*?(?:\*/|\Z)', blank, text, flags=re.S)


def tokens(text, path="", line=0, when=()):
    return [Token(m.group(), path, line, when) for m in TOKEN.finditer(text)]


def split(items, mark=","):
    """Split tokens at a mark outside brackets."""
    out, depth = [[]], 0
    for t in items:
        if t.text in "([{":
            depth += 1
        elif t.text in ")]}":
            depth -= 1
        if t.text == mark and not depth:
            out.append([])
        else:
            out[-1].append(t)
    return out if out != [[]] else []


class Unit:
    """One translation unit. read(path) returns text or None. Paths are relative with forward slashes."""

    def __init__(self, read, defines=(), folders=(), absent=()):
        self.read = read
        self.folders = list(folders)
        self.absent = set(absent)  # Names known to be undefined for the selected target.
        self.macros = {name: tokens(text, path, line) for name, text, path, line in defines}
        self.functions = set()  # Function-like macros. They are not expanded.
        self.constants = {}
        self.changed = set()
        self.once = set()
        self.params = {}  # Parameter names of each function that has a body.
        self.files = []
        self.missing = {}
        self.limits = []
        self.out = []
        self.events = []

    # Preprocessing

    def add(self, path, depth=0):
        if path in self.once:
            return
        if depth > DEPTH:
            self.limits.append(f"{path}: includes are nested too deeply")
            return
        text = self.read(path)
        if text is None:
            self.missing[path] = 0
            return
        self.files.append(path)
        stack = []  # [state of this branch, was any earlier branch taken, condition text]
        lines = strip(text).split("\n")
        i = 0
        while i < len(lines):
            number, line = i + 1, lines[i]
            while line.rstrip().endswith("\\") and i + 1 < len(lines):
                i += 1
                line = line.rstrip()[:-1] + " " + lines[i]
            i += 1
            active = all(s[0] is not False for s in stack)
            when = tuple(s[2] for s in stack if s[0] is None)
            match = re.match(r"\s*#\s*(\w+)\s*(.*)", line)
            if not match:
                if active:
                    self.out.extend(tokens(line, path, number, when))
                continue
            word, rest = match.group(1), match.group(2).strip()
            if word in ("if", "ifdef", "ifndef"):
                if not active:
                    stack.append([False, True, ""])
                    continue
                if word != "if":
                    rest = ("!" if word == "ifndef" else "") + f"defined({rest.split()[0] if rest else ''})"
                state = self.condition(rest)
                stack.append([state, state is True, rest])
            elif word in ("elif", "else") and stack:
                top = stack[-1]
                outer = all(s[0] is not False for s in stack[:-1])
                if not outer or top[1] is True:
                    top[0] = False
                    continue
                state = True if word == "else" else self.condition(rest)
                text = f"not ({top[2]})" if word == "else" else rest
                if state is True and top[1] is None or (state is True and top[0] is None):
                    state = None  # Depends on an earlier branch that could not be decided.
                top[1] = True if state is True else None if None in (state, top[0], top[1]) else False
                top[0], top[2] = state, text
            elif word == "endif" and stack:
                stack.pop()
            elif not active:
                continue
            elif word == "define":
                found = re.match(r"(\w+)(\()?(.*)", rest)
                if not found:
                    continue
                if found.group(2):
                    self.functions.add(found.group(1))
                else:
                    self.macros[found.group(1)] = tokens(found.group(3), path, number, when)
            elif word == "undef":
                self.macros.pop(rest, None)
                self.absent.add(rest)
            elif word == "pragma" and rest.startswith("once"):
                self.once.add(path)
            elif word == "include":
                self.include(rest, path, number, depth)

    def include(self, rest, path, line, depth):
        match = re.match(r'(["<])([^">]+)[">]', rest)
        if not match:
            self.limits.append(f"{path}:{line}: computed include")
            return
        name = match.group(2).replace("\\", "/")
        self.out.append(Token("#include", path, line, (name,)))
        folders = [posixpath.dirname(path)] if match.group(1) == '"' else []
        for folder in folders + self.folders:
            target = posixpath.normpath(posixpath.join(folder, name))
            if not target.startswith("..") and self.read(target) is not None:
                self.add(target, depth + 1)
                return
        if match.group(1) == '"' and not SDK.match(name):
            self.missing.setdefault(name, line)

    def condition(self, text):
        """True, False, or None when it depends on something outside the project."""

        def known(name):
            if name in self.macros or name in self.functions:
                return True
            if name in self.absent:
                return False
            return None if OUTSIDE.match(name) or self.missing else False

        unknown = []

        def defined(match):
            state = known(match.group(1) or match.group(2))
            if state is None:
                unknown.append(match.group())
            return "1" if state else "0"

        # Evaluate twice when something is unknown: a result that does not depend on it is still certain.
        source = re.sub(r"\bdefined\s*(?:\(\s*(\w+)\s*\)|(\w+))", defined, text)
        for name in NAME.findall(source):
            if name not in ("true", "false") and known(name) is None:
                unknown.append(name)
        if unknown:
            return None
        try:
            return bool(self.value(tokens(source), missing=0)[0])
        except Unresolved:
            return None

    # Constants and events

    def scan(self):
        self._constants()
        self._events()
        return self.events

    def _constants(self):
        items = self.out
        for i, t in enumerate(items):
            if t.text == "enum":
                j = next((k for k in range(i, min(i + 6, len(items))) if items[k].text == "{"), None)
                end = self._close(j) if j else None
                if end:
                    last, n = None, 0
                    for part in split(items[j + 1 : end]):
                        if not part or not NAME.fullmatch(part[0].text):
                            continue
                        if len(part) > 2 and part[1].text == "=":
                            last, n = part[2:], 0
                        plus = tokens(f"+{n}", part[0].path, part[0].line)
                        first = tokens(str(n), part[0].path, part[0].line)
                        self.constants[part[0].text] = ([*last, *plus] if last else first, part[0], True)
                        n += 1
            if t.text not in ("=", "++", "--", "+=", "-=", "|=", "&=") or not i:
                continue
            name = items[i - 1]
            if not NAME.fullmatch(name.text) or (i > 1 and items[i - 2].text in (".", "->")):
                continue
            before = items[i - 2] if i > 1 else None
            typed = before and NAME.fullmatch(before.text) and before.text not in KEYWORDS
            if t.text != "=" or not typed:
                self.changed.add(name.text)
                continue
            end = i + 1
            while end < len(items) and items[end].text not in (";", ",", "{"):
                end += 1
            start = i - 2
            while start and (NAME.fullmatch(items[start - 1].text) or items[start - 1].text in ("::", "<", ">")):
                start -= 1
            fixed = any(x.text in ("const", "constexpr") for x in items[start:i])
            if end < len(items) and items[end].text != "{" and end > i + 1:
                if name.text in self.constants and self.constants[name.text][1] != name:
                    if [x.text for x in self.constants[name.text][0]] != [x.text for x in items[i + 1 : end]]:
                        self.changed.add(name.text)  # Two variables share the name.
                self.constants[name.text] = (items[i + 1 : end], name, fixed)

    def _close(self, i):
        pairs = {"(": ")", "{": "}", "[": "]"}
        mark, other, depth = self.out[i].text, pairs[self.out[i].text], 0
        for j in range(i, len(self.out)):
            text = self.out[j].text
            depth += (text == mark) - (text == other)
            if not depth:
                return j
        return None

    def _fields(self, var, items, prefix, function):
        for part in split(items):
            if len(part) < 3 or part[0].text != ".":
                continue
            j = 1
            path = part[1].text
            while j + 2 < len(part) and part[j + 1].text == ".":
                path += "." + part[j + 2].text
                j += 2
            if j + 1 >= len(part):
                continue
            rest = part[j + 2 :] if part[j + 1].text == "=" else part[j + 1 :]
            if rest and rest[0].text == "{":
                self._fields(var, rest[1:-1], prefix + path + ".", function)
            elif rest:
                self.events.append(Event("field", prefix + path, [rest], var, function, part[0]))

    def _events(self):
        items = self.out
        stack = []
        pending = ""
        for i, t in enumerate(items):
            function = next((s for s in reversed(stack) if s), "")
            following = items[i + 1].text if i + 1 < len(items) else ""
            if t.text == "{":
                stack.append(pending)
                pending = ""
            elif t.text == "}":
                if stack:
                    stack.pop()
            elif t.text == ";":
                pending = ""
            elif t.text == "#include":
                self.events.append(Event("include", t.when[0], at=Token("", t.path, t.line)))
            if not NAME.fullmatch(t.text) or t.text in KEYWORDS:
                continue
            before = items[i - 1].text if i else ""
            typed = NAME.fullmatch(before) and before not in KEYWORDS or before in (">",) and following == "("
            if following == "(":
                end = self._close(i + 1)
                if end is None:
                    continue
                args = split(items[i + 2 : end])
                after = items[end + 1].text if end + 1 < len(items) else ""
                if before in (".", "->") and i > 1:
                    self.events.append(Event("call", t.text, args, items[i - 2].text, function, t))
                elif typed and after in ("{", "const", "noexcept", "override"):
                    pending = t.text
                    names = [[x.text for x in split(a, "=")[0] if NAME.fullmatch(x.text)] for a in args if a]
                    self.params[t.text] = [n[-1] if len(n) > 1 else "" for n in names]
                elif typed and before not in QUALIFIERS:
                    self.events.append(Event("object", t.text, args, before, function, t))
                elif before == "::" and after in ("{", "const", ":"):
                    pending = t.text
                elif not typed:
                    self.events.append(Event("call", t.text, args, "", function, t))
            elif typed and before not in QUALIFIERS:
                if following in (";", ",") or following == "{" and stack == []:
                    args = []
                    if following == "{":
                        end = self._close(i + 1)
                        args = split(items[i + 2 : end]) if end else []
                    self.events.append(Event("object", t.text, args, before, function, t))
                elif following == "=" and i + 2 < len(items) and items[i + 2].text == "{":
                    self.events.append(Event("struct", t.text, [], before, function, t))
                    end = self._close(i + 2)
                    if end:
                        self._fields(t.text, items[i + 3 : end], "", function)
            elif following == "." and before not in (".", "->", "&", "(", ","):
                j, path = i, ""
                while j + 2 < len(items) and items[j + 1].text == "." and NAME.fullmatch(items[j + 2].text):
                    path += "." * bool(path) + items[j + 2].text
                    j += 2
                if j + 1 < len(items) and items[j + 1].text == "=":
                    end = j + 2
                    while end < len(items) and items[end].text != ";":
                        end += 1
                    self.events.append(Event("field", path, [items[j + 2 : end]], t.text, function, t))

    def arrange(self):
        """Events in the order of start-up: globals, the entry function, other set-up functions, the rest.

        A call inside a helper such as `void led(int pin)` is repeated for each place that calls it.
        """
        calls = {}
        for e in self.events:
            if e.kind == "call" and not e.owner and e.name in self.params:
                calls.setdefault(e.name, []).append(e)
        out = []
        for e in self.events:
            names = self.params.get(e.function, [])
            used = {t.text for a in e.args for t in a} & set(names) - {""}
            if e.kind != "call" or not used or not 0 < len(calls.get(e.function, [])) <= 32:
                out.append(e)
                continue
            for c in calls[e.function]:
                swap = dict(zip(names, c.args))
                args = [[x for t in a for x in swap.get(t.text, [t])] for a in e.args]
                at = Token(e.at.text, e.at.path, e.at.line, tuple(dict.fromkeys(e.at.when + c.at.when)))
                # What a helper does counts as start-up when it is called from there.
                out.append(Event(e.kind, e.name, args, e.owner, c.function, at))
        entry = ("setup", "main", "app_main")
        begin = re.compile(r"(?i)init|setup|begin|config|start")
        rank = lambda e: 0 if not e.function else 1 if e.function in entry else 2 if begin.search(e.function) else 3
        return sorted(out, key=rank)

    # Expressions

    def value(self, items, missing=None, seen=()):
        """Return (value, chain). A value is an int, a string literal, or the name of an API constant.

        chain lists the definitions that were followed, as (name, token).
        """
        parser = _Expression(self, list(items), missing, seen)
        result = parser.parse(0)
        if parser.i != len(parser.items):
            raise Unresolved("Not a simple expression")
        return result, parser.chain

    def text(self, items):
        return " ".join(t.text for t in items)

    def expand(self, items, seen=()):
        """Replace object-like macros by their definition. Used for bit masks."""
        out = []
        for t in items:
            if t.text in self.macros and t.text not in seen and len(seen) < DEPTH:
                out += [Token("(", t.path, t.line), *self.expand(self.macros[t.text], (*seen, t.text))]
                out.append(Token(")", t.path, t.line))
            else:
                out.append(t)
        return out


LEVELS = [("||",), ("&&",), ("|",), ("^",), ("&",), ("==", "!="), ("<", ">", "<=", ">="), ("<<", ">>"), ("+", "-"), ("*", "/", "%")]
CASTS = {"static_cast", "reinterpret_cast"}


class _Expression:
    def __init__(self, unit, items, missing, seen):
        self.unit, self.items, self.missing, self.seen = unit, items, missing, seen
        self.i = 0
        self.chain = []

    def peek(self):
        return self.items[self.i].text if self.i < len(self.items) else ""

    def take(self, text=None):
        if self.i >= len(self.items) or (text and self.peek() != text):
            raise Unresolved("Not a simple expression")
        self.i += 1
        return self.items[self.i - 1]

    def parse(self, level):
        if level == 0:
            test = self.binary(0)
            if self.peek() != "?":
                return test
            self.take()
            yes = self.parse(0)
            self.take(":")
            no = self.parse(0)
            return yes if self.number(test) else no
        return self.binary(level)

    @staticmethod
    def number(value):
        if type(value) is not int:
            raise Unresolved(f"{value} has no number in this project")
        return value

    def binary(self, level):
        if level == len(LEVELS):
            return self.unary()
        left = self.binary(level + 1)
        while self.peek() in LEVELS[level]:
            op = self.take().text
            right = self.binary(level + 1)
            if op in ("==", "!=") and (type(left) is not int or type(right) is not int):
                raise Unresolved("Compares names")
            left = self.apply(op, self.number(left), self.number(right))
        return left

    @staticmethod
    def apply(op, a, b):
        if op in ("/", "%"):
            if not b:
                raise Unresolved("Division by zero")
            q = abs(a) // abs(b) * (1 if (a < 0) == (b < 0) else -1)
            return q if op == "/" else a - q * b
        if op in ("<<", ">>"):
            if not 0 <= b < 64:
                raise Unresolved("Shift out of range")
            return a << b if op == "<<" else a >> b
        return int(
            {
                "||": lambda: bool(a or b),
                "&&": lambda: bool(a and b),
                "|": lambda: a | b,
                "^": lambda: a ^ b,
                "&": lambda: a & b,
                "==": lambda: a == b,
                "!=": lambda: a != b,
                "<": lambda: a < b,
                ">": lambda: a > b,
                "<=": lambda: a <= b,
                ">=": lambda: a >= b,
                "+": lambda: a + b,
                "-": lambda: a - b,
                "*": lambda: a * b,
            }[op]()
        )

    def unary(self):
        text = self.peek()
        if text in ("-", "+", "!", "~"):
            self.take()
            v = self.number(self.unary())
            return {"-": -v, "+": v, "!": int(not v), "~": ~v}[text]
        if text == "(":
            self.take()
            start = self.i
            # A cast is one or more names in brackets followed by an operand.
            j = self.i
            while j < len(self.items) and (NAME.fullmatch(self.items[j].text) or self.items[j].text in ("*", "::")):
                j += 1
            nexts = self.items[j + 1].text if j + 1 < len(self.items) else ""
            if j > start and j < len(self.items) and self.items[j].text == ")":
                if nexts == "(" or re.match(r"[\w\"~]", nexts):
                    self.i = j + 1
                    return self.unary()
            v = self.parse(0)
            self.take(")")
            return v
        return self.atom()

    def atom(self):
        t = self.take()
        found = NUMBER.match(t.text)
        if found:
            s = found.group(1).replace("'", "")
            octal = len(s) > 1 and s[0] == "0" and s.isdecimal()
            try:
                return int(s, 8 if octal else 0) if octal or not s.isdecimal() else int(s)
            except ValueError:
                raise Unresolved("Not a whole number") from None
        if t.text[0] == '"':
            return t.text
        if not NAME.fullmatch(t.text):
            raise Unresolved("Not a simple expression")
        name = t.text
        if name in ("true", "false"):
            return int(name == "true")
        if name in CASTS and self.peek() == "<":
            while self.take().text != ">":
                pass
            self.take("(")
            v = self.parse(0)
            self.take(")")
            return v
        if self.peek() == "(":
            if name in ("digitalPinToInterrupt", "gpio_num_t", "uint8_t", "int"):
                self.take()
                v = self.parse(0)
                self.take(")")
                return v
            raise Unresolved(f"{name}() is only known at run time")
        while self.peek() == "::":  # The last part names the constant.
            self.take()
            name = self.take().text
        if self.peek() in (".", "->", "["):
            raise Unresolved(f"{name} is only known at run time")
        return self.lookup(name)

    def lookup(self, name):
        unit = self.unit
        if name in self.seen or len(self.seen) > DEPTH:
            raise Unresolved(f"{name} refers to itself")
        if name in unit.macros:
            items = unit.macros[name]
            if not items:
                raise Unresolved(f"{name} has no value")
            at = items[0]
        elif name in unit.constants and name not in unit.changed:
            items, at, _ = unit.constants[name]
        elif name in unit.constants or name in unit.changed:
            raise Unresolved(f"{name} changes while the program runs")
        elif self.missing is not None:
            return self.missing
        else:
            return name
        self.chain.append((name, at))
        value, chain = unit.value(items, self.missing, (*self.seen, name))
        self.chain += chain
        return value
