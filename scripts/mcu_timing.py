"""Timing, rounding and event order rules shared by generated firmware and offline checks.

Generated code must give the same results as these functions. SCENARIOS holds the reference cases.
test_mcu_project.py compiles a generated handler and compares it with debounced_edges.
"""

WRAP = 1 << 32  # Generated code counts milliseconds in uint32_t.


def elapsed(now, then):
    """Milliseconds between two counter readings, correct across one wrap of the counter."""
    return (now - then) % WRAP


def reached(now, start, duration):
    """A duration has passed when exactly that many ticks have elapsed, not one tick later."""
    return elapsed(now, start) >= duration


def scale(value, full, steps):
    """Convert value out of full into counts out of steps. Halves round up."""
    if not 0 <= value <= full:
        raise ValueError(f"Value must be 0-{full}.")
    return (2 * value * steps + full) // (2 * full)


def in_order(events):
    """Sort (time, priority, sequence, ...) tuples.

    Earlier time first, then the lower priority number, then the order of arrival. Two events at the same
    time therefore always run in the same order.
    """
    return sorted(events, key=lambda e: e[:3])


def debounced_edges(times, debounce):
    """Count accepted edges. An edge restarts the window only when it is accepted.

    The window starts at counter value 0, so an edge sooner than the debounce time after reset is dropped.
    """
    last = count = 0
    for t in times:
        if debounce:
            if not reached(t % WRAP, last, debounce):
                continue
            last = t % WRAP
        count += 1
    return count


# (name, edge times in ms, debounce in ms, accepted edges)
SCENARIOS = (
    ("single press", (100,), 20, 1),
    ("bounce inside the window", (100, 105, 119), 20, 1),
    ("edge exactly at the limit", (100, 120), 20, 2),
    ("edge one tick early", (100, 119, 139), 20, 2),
    ("edge soon after reset", (5, 30), 20, 1),
    ("counter wrap", (WRAP - 10, WRAP + 5, WRAP + 10), 20, 2),
    ("no debounce", (1, 1, 2), 0, 3),
)
