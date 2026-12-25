"""Launch the bench flasher."""

import runpy
import sys
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent / "scripts"))
    runpy.run_path(
        str(Path(__file__).resolve().parent / "scripts" / "bench_flasher.py"),
        run_name="__main__",
    )
