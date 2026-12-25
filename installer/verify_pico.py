"""Compile both profiles against the staged Windows kit without host developer tools."""

import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import mcu_codegen
import mcu_model
import mcu_pico


def example(board):
    config = mcu_model.assign(mcu_model.new(board), ["SPI", "I2C", "UART"])
    config["pins"] = {
        "GP6": mcu_model.pin_config("Input", irq="CHANGE", debounce=20, pull="Up"),
        "GP7": mcu_model.pin_config("PWM"),
        "GP8": mcu_model.pin_config("Output"),
        "GP28": mcu_model.pin_config("ADC", samples=4),
    }
    config["buses"]["SPI"]["width"] = 16
    config["buses"]["UART"].update(format="7E2", RTS="GP3", CTS="GP2")
    config["buses"]["I2C"]["pullups"] = True
    config["system"].update(pwm_hz=1000, pwm_bits=12, watchdog=2000 if board == "pico" else 0,
                            sleep=int(board == "pico2"))
    return config


def verify():
    if not mcu_pico.bundled():
        raise SystemExit("Stage the Pico kit before checking it.")
    windows = Path(os.environ["SystemRoot"])
    os.environ["PATH"] = os.pathsep.join(map(str, (windows / "System32", windows)))
    sdk, tool = mcu_pico.locations()
    env = mcu_pico.environment(sdk)
    env["CMAKE_FIND_USE_PACKAGE_REGISTRY"] = "OFF"
    with tempfile.TemporaryDirectory(dir=ROOT / "build", prefix="Offline Pico ") as tmp:
        for board in ("pico", "pico2"):
            folder = mcu_codegen.export(example(board), Path(tmp) / board)
            commands, image = mcu_pico.commands(folder, board, sdk, tool)
            for command in commands:
                subprocess.run(command, env=env, check=True)
            mcu_pico.verify(image.read_bytes(), board)
            print(f"{board} verified, {image.stat().st_size} UF2 bytes")


if __name__ == "__main__":
    verify()
