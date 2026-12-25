"""Calculations for variables. Whole numbers only, with the same result on every board and on the PC.

A calculation is stored as a tree, so it follows an item through a rename:
    5                      a number
    ["ref", ID]            a variable or an ADC input
    [operator, a, b, ..]   see SIZES

Every result has to fit in 32 bits. A larger result, a division by zero or a missing operand is unknown.
"""

import re

BIG = 2147483647
LEVELS = (("or",), ("and",), ("==", "!=", "<", "<=", ">", ">="), ("+", "-"), ("*", "/", "%"))
FUNCTIONS = {"min": 2, "max": 2, "abs": 1, "not": 1, "if": 3, "known": 1, "fallback": 2, "map": 5}
SIZES = {**{op: 2 for level in LEVELS for op in level}, **FUNCTIONS}
HELP = (
    "Whole numbers with + - * / %, comparisons, and, or, not. Functions: min(a, b), max(a, b), abs(a), "
    "if(condition, a, b), known(a), fallback(a, b), map(x, from1, from2, to1, to2). A division drops the remainder."
)
WORDS = re.compile(r"\s*(?:(\d+)|([A-Za-z_]\w*)|(==|!=|<=|>=|[-+*/%()<>,]))")


def check(node, depth=0):
    """Structure check. Raises ValueError."""
    if type(node) is int and abs(node) <= BIG:
        return 1
    if depth > 16 or not isinstance(node, list) or not node or not isinstance(node[0], str):
        raise ValueError("Invalid calculation.")
    if node[0] == "ref":
        if len(node) != 2 or not isinstance(node[1], str):
            raise ValueError("Invalid calculation.")
        return 1
    if SIZES.get(node[0]) != len(node) - 1:
        raise ValueError("Invalid calculation.")
    size = 1 + sum(check(x, depth + 1) for x in node[1:])
    if size > 120:
        raise ValueError("The calculation is too long.")
    return size


def parse(text, names):
    """names maps lower-case names to IDs."""
    words, at = [], 0
    text = text.rstrip()
    while at < len(text):
        found = WORDS.match(text, at)
        if not found:
            raise ValueError(f"The calculation has an unexpected {text[at:].strip()[:1]}.")
        words.append(found[0].strip())
        at = found.end()
    words.append("")

    def take(*wanted):
        if words[0].lower() in wanted:
            return words.pop(0).lower()

    def level(n):
        if n == len(LEVELS):
            return unary()
        left = level(n + 1)
        while op := take(*LEVELS[n]):
            left = [op, left, level(n + 1)]
        return left

    def unary():
        if take("-"):
            value = unary()
            return -value if type(value) is int else ["-", 0, value]
        if words[0].lower() == "not" and words[1] != "(":
            words.pop(0)
            return ["not", unary()]
        word = words.pop(0)
        if word == "(":
            value = level(0)
            if not take(")"):
                raise ValueError("The calculation misses a closing bracket.")
            return value
        if word.isdigit():
            if int(word) > BIG:
                raise ValueError(f"{word} is too large.")
            return int(word)
        if word.lower() in FUNCTIONS and take("("):
            items = [level(0)]
            while take(","):
                items.append(level(0))
            if not take(")") or len(items) != FUNCTIONS[word.lower()]:
                raise ValueError(f"{word} needs {FUNCTIONS[word.lower()]} values in brackets.")
            return [word.lower(), *items]
        if word.lower() in names:
            return ["ref", names[word.lower()]]
        raise ValueError(f"Nothing that can be calculated with is called {word}." if word and word[0].isalpha() else "The calculation is not complete.")

    tree = level(0)
    if words != [""]:
        raise ValueError(f"The calculation has an unexpected {words[0]}.")
    check(tree)
    return tree


def text(node, label, outer=-1):
    if type(node) is int:
        return str(node)
    op = node[0]
    if op == "ref":
        return label(node[1])
    if op in FUNCTIONS:
        return f"{op}(" + ", ".join(text(x, label) for x in node[1:]) + ")"
    n = next(i for i, level in enumerate(LEVELS) if op in level)
    # The right side is one level tighter, so a - (b - c) keeps its brackets.
    out = f"{text(node[1], label, n)} {op} {text(node[2], label, n + 0.5)}"
    return f"({out})" if n < outer else out


def refs(node):
    if isinstance(node, list):
        if node[0] == "ref":
            yield node[1]
        else:
            for x in node[1:]:
                yield from refs(x)


def spread(node):
    """map written with the basic operators."""
    x, a, b, c, d = node[1:]
    return ["+", c, ["/", ["*", ["-", x, a], ["-", d, c]], ["-", b, a]]]


def value(node, read):
    """Result or None when unknown. read(ID) returns a number or None."""
    if type(node) is int:
        return node
    op = node[0]
    if op == "ref":
        return read(node[1])
    if op == "map":
        return value(spread(node), read)
    v = [value(x, read) for x in node[1:]]
    a, b = v[0], v[-1]
    if op == "known":
        return int(a is not None)
    if op == "fallback":
        return b if a is None else a
    if op == "if":
        return None if a is None else v[1] if a else v[2]
    if op == "and" and 0 in v:
        return 0
    if op == "or" and any(v):
        return 1
    if None in v:
        return None
    if op in ("/", "%"):
        if not b:
            return None
        q = abs(a) // abs(b) * (1 if (a < 0) == (b < 0) else -1)
        return q if op == "/" else a - q * b
    result = {
        "+": lambda: a + b, "-": lambda: a - b, "*": lambda: a * b, "min": lambda: min(a, b), "max": lambda: max(a, b),
        "abs": lambda: abs(a), "not": lambda: int(not a), "and": lambda: int(bool(a and b)), "or": lambda: int(bool(a or b)),
        "==": lambda: int(a == b), "!=": lambda: int(a != b), "<": lambda: int(a < b), "<=": lambda: int(a <= b),
        ">": lambda: int(a > b), ">=": lambda: int(a >= b),
    }[op]()
    return result if abs(result) <= BIG else None


C = r"""
typedef struct { int32_t v; uint8_t k; } bf_num;
static inline bf_num bf_val(uint8_t known, int32_t value) { bf_num x; x.v = value; x.k = known; return x; }
static inline bf_num bf_fit(int64_t value) {
  return bf_val(value >= -2147483647LL && value <= 2147483647LL, (int32_t)value);
}
/* Codes: 0 or, 1 and, 2 ==, 3 !=, 4 <, 5 <=, 6 >, 7 >=, 8 +, 9 -, 10 *, 11 /, 12 %, 13 min, 14 max, 15 fallback */
static bf_num bf_op(uint8_t op, bf_num a, bf_num b) {
  if (op == 15) return a.k ? a : b;
  if (op == 1 && ((a.k && !a.v) || (b.k && !b.v))) return bf_val(1, 0);
  if (op == 0 && ((a.k && a.v) || (b.k && b.v))) return bf_val(1, 1);
  if (!a.k || !b.k) return bf_val(0, 0);
  switch (op) {
    case 0: return bf_val(1, a.v || b.v);
    case 1: return bf_val(1, a.v && b.v);
    case 2: return bf_val(1, a.v == b.v);
    case 3: return bf_val(1, a.v != b.v);
    case 4: return bf_val(1, a.v < b.v);
    case 5: return bf_val(1, a.v <= b.v);
    case 6: return bf_val(1, a.v > b.v);
    case 7: return bf_val(1, a.v >= b.v);
    case 8: return bf_fit((int64_t)a.v + b.v);
    case 9: return bf_fit((int64_t)a.v - b.v);
    case 10: return bf_fit((int64_t)a.v * b.v);
    case 11: return b.v ? bf_val(1, a.v / b.v) : bf_val(0, 0);
    case 12: return b.v ? bf_val(1, a.v % b.v) : bf_val(0, 0);
    case 13: return a.v < b.v ? a : b;
    default: return a.v > b.v ? a : b;
  }
}
static inline bf_num bf_if(bf_num c, bf_num a, bf_num b) { return !c.k ? c : c.v ? a : b; }
"""
CODES = {op: i for i, op in enumerate([op for level in LEVELS for op in level] + ["min", "max", "fallback"])}


def code(node, source):
    """C expression of type bf_num. source(ID) returns the C texts (known, value)."""
    if type(node) is int:
        return f"bf_val(1, {node}L)"
    op = node[0]
    if op == "ref":
        return "bf_val({}, {})".format(*source(node[1]))
    if op == "map":
        return code(spread(node), source)
    v = [code(x, source) for x in node[1:]]
    zero = "bf_val(1, 0L)"
    if op == "known":
        return f"bf_val(1, {v[0]}.k)"
    if op == "not":
        return f"bf_op({CODES['==']}, {v[0]}, {zero})"
    if op == "abs":
        return f"bf_op({CODES['max']}, {v[0]}, bf_op({CODES['-']}, {zero}, {v[0]}))"
    if op == "if":
        return f"bf_if({', '.join(v)})"
    return f"bf_op({CODES[op]}, {v[0]}, {v[1]})"
