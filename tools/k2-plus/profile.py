#!/usr/bin/env python3
"""Write the K2 Plus printer-boards description, including the toolhead bus."""

import json
from pathlib import Path

HERE = Path(__file__).resolve().parent


def printer_profile():
    profile = json.loads((HERE / "printer.json").read_text(encoding="utf-8"))
    nozzle = next(chip for chip in profile["mcus"] if chip["name"] == "nozzle")
    extruder = HERE.parents[1] / "host/core/src/rs485-k2-extruder.txt"
    nozzle["behind"] = extruder.read_text(encoding="utf-8")
    return profile


if __name__ == "__main__":
    print(json.dumps(printer_profile(), indent=2))
