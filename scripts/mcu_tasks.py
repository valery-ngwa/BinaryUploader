"""Periodic and one-time tasks with your own code in user.h.

ESP32 boards run them as FreeRTOS tasks. Every other board calls them one after another from the main loop.
"""

from mcu_devices import BOARDS

TASK = dict(name="task", ms=1000, once=False, stack=4096, priority=1, core=-1, watchdog=False, budget=0)
MOST = 16


def full(t):
    return {**TASK, **t}


def tasks(d):
    return [full(t) for t in d.get("tasks", [])]


def rtos(d):
    return BOARDS[d["board"]].family == "ESP"


def cores(d):
    """ESP32 and ESP32-S3 have two cores. The other supported ESP32 chips have one."""
    return 1 if BOARDS[d["board"]].chip in ("esp32c3", "esp32c6", "esp32s2") else 2


def check(d):
    items = d.get("tasks", [])
    if not isinstance(items, list) or not all(
        isinstance(t, dict) and all(type(t.get(k, v)) is type(v) for k, v in TASK.items()) for t in items
    ):
        raise ValueError("Invalid task settings.")


def validate(d, error, warn):
    from mcu_model import valid_label

    items, names = tasks(d), set()
    if len(items) > MOST:
        error("", f"Use at most {MOST} tasks.")
    for t in items:
        text = f"Task {t['name']}"
        if not valid_label(t["name"]) or t["name"].upper() in names:
            error("", text + " needs a unique name with only letters, digits and underscores.")
        names.add(t["name"].upper())
        if not 1 <= t["ms"] <= 86400000:
            error("", text + " needs a period or delay from 1 ms to one day.")
        if not 0 <= t["budget"] <= 60000000:
            error("", text + " has an invalid expected duration.")
        elif not t["once"] and t["budget"] > t["ms"] * 1000:
            error("", text + " takes longer than its period.")
        if not rtos(d):
            if t["core"] != -1 or t["watchdog"]:
                error("", text + ": core and watchdog settings need an ESP32 board.")
            continue
        if not 2048 <= t["stack"] <= 65536:
            error("", text + " needs a stack of 2048 to 65536 bytes.")
        if not 0 <= t["priority"] <= 10:
            error("", text + " needs a priority from 0 to 10. Higher ones would disturb the system tasks.")
        if not -1 <= t["core"] < cores(d):
            error("", text + f" uses core {t['core']}, which this chip does not have.")
        if d["framework"] == "ESP-IDF" and t["ms"] % 10:
            error("", text + " needs a multiple of 10 ms, because this framework counts in steps of 10 ms.")
        if t["watchdog"] and (t["once"] or t["ms"] > 2500):
            error("", text + ": the watchdog needs a repeated task with a period of at most 2500 ms.")
    if not items:
        return
    total = load(d)
    if total > 100 * (cores(d) if rtos(d) else 1):
        error("", f"The tasks need {total:.0f} % of the processor by their expected durations.")
    elif total > 70:
        warn("", f"The tasks need {total:.0f} % of the processor by their expected durations.")
    if rtos(d):
        warn("", "Tasks run beside the main loop. Do not call bench_set or bench_get in them, and protect data that both use.")
        if any(t["priority"] > 1 and not t["once"] and t["budget"] > 100000 for t in items):
            warn("", "A long task with a priority above 1 stops the main loop on its core while it runs.")
    else:
        longest = max(t["budget"] for t in items)
        late = [t["name"] for t in items if not t["once"] and longest > t["ms"] * 1000]
        if late:
            warn("", f"One task takes longer than the period of {', '.join(late)}, so runs will be missed.")


def load(d):
    """Percent of one core, from the expected durations. An estimate, not a measurement."""
    return sum(t["budget"] / t["ms"] / 10 for t in tasks(d) if not t["once"])


def planned(d, span):
    """(task index, start ms, end ms) of the planned runs. Without RTOS they wait for each other."""
    runs = []
    for i, t in enumerate(tasks(d)):
        times = [t["ms"]] if t["once"] else range(t["ms"], int(span) + 1, t["ms"])
        for at in list(times)[:400]:
            runs.append((at, i, t["budget"] / 1000))
    out, free = [], 0
    for at, i, took in sorted(runs):
        start = at if rtos(d) else max(at, free)
        free = start + took
        if start <= span:
            out.append((i, start, free))
    return out


def user_code(d):
    lines = ["", "#define BENCH_TASKS 1", "/* Runs for each task of the Tasks page. */", "static void user_task(uint8_t id) {", "  switch (id) {"]
    lines += [f"    case BENCH_TASK_{t['name'].upper()}: break;" for t in tasks(d)]
    return "\n".join(lines + ["    default: break;", "  }", "}"])


FALLBACK = """#ifndef BENCH_TASKS
#pragma message("src/user.h has no user_task function. Copy it from src/events_example.h.")
static void user_task(uint8_t id) { (void)id; }
#endif"""


def generate(d):
    """Declarations for user.h and the functions that follow it."""
    items = tasks(d)
    n = len(items)
    head = [f"#define BENCH_TASK_{t['name'].upper()} {i}" for i, t in enumerate(items)]
    head += [
        "/* runs and missed count since the start, longest is in microseconds. */",
        "typedef struct { uint32_t runs, missed, longest; } bench_task_state;",
        f"static volatile bench_task_state bench_task_states[{n}];",
        "static void user_task(uint8_t id);",
    ]
    row = lambda key: ", ".join(str(int(t[key])) + ("UL" if key == "ms" else "") for t in items)
    body = [
        f"static const uint32_t bf_task_ms[{n}] = {{{row('ms')}}};",
        f"static const uint8_t bf_task_once[{n}] = {{{row('once')}}};",
    ]
    micros = {"Arduino": "micros()", "ESP-IDF": "(uint32_t)esp_timer_get_time()", "Pico SDK": "time_us_32()"}.get(d["framework"], "bf_now() * 1000UL")
    body.append(
        "static void bf_task_run(uint8_t i) {\n  volatile bench_task_state *s = &bench_task_states[i];\n"
        f"  uint32_t took = {micros};\n  user_task(i);\n  took = {micros} - took;\n"
        "  s->runs = s->runs + 1;\n  if (took > s->longest) s->longest = took;\n}"
    )
    if rtos(d):
        fail = "bench_tasks_failed"
        head.append(f"static volatile uint8_t {fail}; /* Tasks that could not start because memory was short. */")
        body += [
            f"static const uint8_t bf_task_watch[{n}] = {{{row('watchdog')}}};",
            "static void bf_task(void *arg) {\n  uint8_t i = (uint8_t)(uintptr_t)arg;\n  TickType_t at = xTaskGetTickCount();\n"
            "  if (bf_task_watch[i]) esp_task_wdt_add(NULL);\n  for (;;) {\n    uint32_t late;\n"
            "    vTaskDelayUntil(&at, pdMS_TO_TICKS(bf_task_ms[i]));\n    if (bf_task_watch[i]) esp_task_wdt_reset();\n    bf_task_run(i);\n"
            "    if (bf_task_once[i]) vTaskDelete(NULL);\n"
            "    late = (uint32_t)(xTaskGetTickCount() - at) / pdMS_TO_TICKS(bf_task_ms[i]);\n"
            "    if (late) { /* Skip the runs that are already over. */\n"
            "      bench_task_states[i].missed = bench_task_states[i].missed + late;\n"
            "      at += late * pdMS_TO_TICKS(bf_task_ms[i]);\n    }\n  }\n}",
        ]
        lines = ["static void bench_tasks(void) {", "  static uint8_t started;", "  if (started) return;", "  started = 1;"]
        for i, t in enumerate(items):
            core = "tskNO_AFFINITY" if t["core"] < 0 else t["core"]
            lines.append(
                f'  if (xTaskCreatePinnedToCore(bf_task, "{t["name"][:15]}", {t["stack"]}, (void *)(uintptr_t){i}, {t["priority"]}, NULL, {core}) != pdPASS) '
                f"{fail} = {fail} + 1;"
            )
        body.append("\n".join(lines + ["}"]))
    else:
        body.append(
            f"static void bench_tasks(void) {{\n  static uint32_t due[{n}];\n  static uint8_t started, over[{n}];\n  uint8_t i;\n"
            f"  if (!started) {{ started = 1; for (i = 0; i < {n}; ++i) due[i] = bf_now(); }}\n  for (i = 0; i < {n}; ++i) {{\n"
            "    uint32_t late = (bf_now() - due[i]) / bf_task_ms[i];\n    if (!late || over[i]) continue;\n"
            "    due[i] += late * bf_task_ms[i];\n    over[i] = bf_task_once[i];\n"
            "    if (!over[i]) bench_task_states[i].missed = bench_task_states[i].missed + late - 1;\n    bf_task_run(i);\n  }\n}"
        )
    return "\n".join(head), "\n".join(body)
