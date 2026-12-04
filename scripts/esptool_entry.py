"""Console esptool bundled next to Bench Flasher. It does not open the GUI.

"esptool.exe --espefuse ..." runs espefuse instead (the app only uses its read-only summary).
"""

import sys


def _exit_code(code):
    if code is None:
        return 0
    if isinstance(code, int):
        return code
    return 1


def run(argv):
    if argv and argv[0] == "--espefuse":
        from espefuse import main as tool_main

        argv = argv[1:]
    else:
        from esptool import main as tool_main
    from esptool.util import FatalError

    try:
        tool_main(argv)
    except FatalError as exc:
        print(exc, file=sys.stderr)
        return 1
    except SystemExit as exc:
        return _exit_code(exc.code)
    return 0


if __name__ == "__main__":
    raise SystemExit(run(sys.argv[1:]))
