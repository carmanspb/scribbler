# K2 Plus virtual print

Run a cold K2 Unlocked Klipper process on Linux against two Scribbler MCU
simulators and a virtual RS-485 bus. Use only the supplied test job in the
emulator. It heats the nozzle and bed, moves the axes and changes filament.
Do not send it to a printer.

## Local inputs

- Build Scribbler's qemu-system-arm with single-drive address discovery.
  Include the K2 Plus profile generator in tools/k2-plus.
- Use a clean, trusted checkout of carmanspb/k2-unlocked-klipper and its Python
  environment. The test starts that checkout's klippy.py. A C compiler is
  required for the RS-485 helper and Klipper's host extensions.
- Supply a clean carmanspb/k2-unlocked-config checkout without user overrides.
  The runner copies its K2 Plus configuration and rewrites the three serial
  ports and data directory in a temporary directory.
- Point --firmware at a local directory containing
  mcu0_140_G32-mcu0_022_000.bin and noz0_130_G30-noz0_021_000.bin.
  The simulator reads the command dictionaries. It does not execute the
  Creality binaries. Keep these files outside the repository.

From the Scribbler root, with Klipper's virtual environment active, run

```sh
python tools/k2-klipper/run.py \
    --qemu /path/to/qemu-system-arm \
    --firmware /path/to/fw/F008 \
    --klipper ../k2-unlocked-klipper \
    --config ../k2-unlocked-config
```

The runner prints a private temporary directory. Keep the logs for local
diagnosis and remove the directory after inspection. The host runs in real
time, so the two simulated MCUs use a slowdown factor of one. Allow time for
the 90-second bed soak, full 11 × 11 mesh and filament handling.

## What a pass means

The printer starts unhomed. The virtual SD job invokes the production
START_PRINT macro, uses two CFS slots and pauses. The runner checks the
temperatures, homed axes, mesh, loaded slots and filament switch sequence.
It resumes the job, checks the requested position and waits for queued moves
before cancelling. It then checks that the job stopped and both heater targets
are zero. Run `python tools/k2-klipper/test_run.py` for offline verdict tests.

The mesh check verifies shape and finite values only. Inspect the reported
range and paused.json before using the measurements for any analysis.
Local runs showed isolated readings over 1 mm on a nominally flat bed.

The Z drives reuse synthetic responses from a Y drive. The CFS is a protocol
model with a simulated version string. This does not qualify a motor revision,
physical filament transport, cutter calibration, bed skew, real sensor accuracy,
mechanical clearance or thermal safety. The test covers one reference Plus
configuration, without a Linux guest, Moonraker or a touchscreen.
