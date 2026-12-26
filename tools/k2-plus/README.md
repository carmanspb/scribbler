# K2 Plus MCU profile

Generate a `printer-boards` description from the repository root.

```sh
python3 tools/k2-plus/profile.py > /tmp/k2-plus.printer.json
```

Use the generated file as `desc=` for both chips, with the same `world=`
file. Chip 0 is the main MCU and chip 1 is the nozzle MCU. The generator
adds the extruder drive on the nozzle's second serial bus from
[`rs485-k2-extruder.txt`](../../host/core/src/rs485-k2-extruder.txt).
The JSON input alone lacks that drive. The firmware files named in the
description must be supplied separately.

The profile models the structure-0 F008 C13 configuration with main MCU
`140_G32` firmware `022` and nozzle MCU `130_G30` firmware `021`. It uses
the stock board pin assignments and the K2 Unlocked fan wiring. The
CS1237 load cell connects to PB13/PB14 on the nozzle MCU. Its trigger
travels from PA15 on the nozzle MCU to PC7 on the main MCU.

Both bottom switches follow one simulated Z position at 350 mm. This
can exercise homing and probe communication but cannot verify bed skew,
mechanical travel, contact force or actual calibration. The main RS-485
bus and CFS are separate from this chip description.
