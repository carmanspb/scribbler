# K2 kernel and device-tree probe

Run on Linux with Scribbler's qemu-system-arm, Python 3, device-tree-compiler and binutils-arm-linux-gnueabihf.
Use a trusted K2 Unlocked shared Android boot image. The output directory must be new.

```sh
python3 tools/k2-kernel/check.py /path/to/qemu-system-arm shared.img logs
python3 tools/k2-kernel/check.py /path/to/qemu-system-arm shared.img pro-logs \
  --panel st7701_9bit_mipi_tjc_480_800 --seconds 20
```

Each case loads the unchanged ARM zImage payload with its appended trees. A small
ARM entry shim supplies a synthetic bootloader command line through a minimal flattened device tree, hands
the GIC to Linux and answers PSCI version queries for a single CPU. Five RGB
handoffs exercise K2 Plus. Two DSI handoffs exercise K2 Pro. Use `--include-base`
to exercise both F021 DSI selector handoffs with the existing permissive model;
this does not establish Base K2 optical or installation qualification.

The emulator runs without a root disk or network. The kernel should wait for
the absent root device after probing hardware. On timeout the checker reads the
serial log for the selected machine, exact panel enable message, framebuffer,
Goodix input registration and both EHCI hosts. A timeout alone cannot pass.
A premature exit, kernel panic or missing marker fails the run. Inspect the
per-case logs together with the image SHA-256. Increase the timeout on slow hosts.

These cases inject panel names and exercise the kernel's selector and driver
paths. They do not identify panels over a real bus or validate the pixels, touch
events, bootloader, power sequencing, second CPU, Wi-Fi, storage or userspace.
The absence of storage and the Goodix configuration file can produce expected
warnings. Use stock boot and physical tests separately.

## Optional device enumeration

Add `--devices bulk` or `--devices iso` to each run, with a fresh log directory.
These cases require ttyS2, ttyS3 and ttyS5 at their expected MMIO addresses.
They attach two synthetic UVC devices with the same USB identity. The chamber
device advertises H.264 on the direct port of 4101000.usb. The other device is
on port 1.2 through a high-speed hub on 4200000.usb. The probe matches UVC
binding messages to the bus numbers Linux assigned to those controllers.

Pro cases also attach Scribbler's AIC8800DC and require an SDIO card to
enumerate. Plus camera cases leave the radio absent.
The camera endpoints are enumerated without starting a video stream. This
does not measure frame delivery or interrupts, identify the SDIO chip from
Linux, load external Wi-Fi modules, or communicate with MCUs.

## ARM hardware matrix

Use a fresh SCRIBBLER_WORK directory. The headless build needs the normal
QEMU build dependencies, Git and Ninja. The guest also needs cpio,
gcc-arm-linux-gnueabihf and libc6-dev-armhf-cross on the build host.

```sh
export SCRIBBLER_WORK="$PWD/../k2-arm-work"
bash build.sh k2-arm
python3 -m unittest discover -s tools/k2-kernel
python3 tools/k2-kernel/hardware.py "$SCRIBBLER_WORK/build-arm/qemu-system-arm" shared.img results
```

Read hardware.md, hardware.json and the serial log for each case. Each run
uses a temporary disk, synthetic boards and an isolated initramfs. Do not
run devices.c on a printer. It assigns temporary RS-485 addresses in the VM.

The matrix crosses each profile with its candidate panel names and SDIO
IDs. It rotates simulated version replies independently. These combinations
exercise Linux interfaces and do not identify production configurations.
The three Plus boards share a device tree. F021 uses the K2 machine options
and the actual Base device tree, which shares the Pro DSI wiring. Every case
requires the expected exact machine model and compatible. Both F021 machine descriptions are exported
for inspection. The structure 1 description omits the Z limit input based
on the 1.1.8.9 stock configuration. Neither the physical switch nor heater
behavior is tested by the ARM kernel boot.

The guest verifies SDIO function 1, UART2 and UART3 transmission, RS-485
discovery and version queries, Ethernet registration, a read from eMMC and
a generic CDC ACM adapter on the secondary hub. The empty control has no
radio or RS-485 boards. The extra -cis radios only expose SDIO identities.
The simulated firmware strings do not exercise vendor MCU code, RFID tag
reads, filament feeding, drying, motor movement or calibration. Network
association, real Ethernet links and physical printer operation require
separate tests.

## Frozen F012 TJC panel behavioral gate

This opt-in profile (`panel-contract=f012-c10-tjc-goodix-stock1183`) models
stock-derived reset, DSI packet transport, panel wake and settling, pixel
format, video mode, and Goodix address selection and interrupt delivery.
The default RGB and DSI options remain permissive; this is not an optical
qualification for other models or panels. The contract is cold-boot only.

Run with a real ARM emulator and a shared Android image:

```sh
python3 tools/k2-kernel/panel-contract.py /path/to/qemu-system-arm shared.img panel-logs
```

The guest writes five targets to `/dev/fb0`. The host checks actual pixels
through QMP, sends input events, and the real Linux Goodix driver reports all
five matching coordinates through evdev. A panel that cannot initialize is
black, independently of the driver's framebuffer or input registration.
The gate fails when targets are not visible or touches cannot be received.

The two original public developer images can be fetched using
`fetch-panel-artifacts.py`; their hashes and physical report links are frozen
in `qemu/hw/arm/fixtures/confirmed/`. Run the positive and negative litmus with
`--known visible` and `--known black --expect black`, respectively. The latter
requires a genuine boot, black output for the expected modeled panel reason,
and independently received Goodix events. Those coordinate injections are
not claimed as visible-target taps on the black screen. This is emulation,
not a replacement for physical qualification. SDIO enumeration is distinct
from Wi-Fi driver registration, association and RF behavior.

## Explicit provisional fixtures

Run the separate evidence-scoped cases with a real ARM shared image:

```sh
python3 tools/k2-kernel/provisional.py /path/to/qemu-system-arm shared.img provisional-logs \
  --storage-inputs storage-inputs --fetch-storage-inputs
```

Use `--fixture <fixture-id>` (repeatable) for a focused subset and
`--base-shared-optical` to exercise the existing F012 TJC stateful panel
model with the actual Base K2 kernel device tree. The result report pins
the image and emulator SHA-256, distinguishes `PASS (emulated)`, `FAIL`
and `NOT TESTED`, and includes serial logs and Base structure descriptions.
The two storage profiles run the clean, wrong-slot and duplicate-label cases
with pinned historical images (Pro 2.0.1, Base 2.0.0) and exact stock roots;
reports carry their own image/rootfs/evidence digests, not the shared image's
SHA. Reuse already verified inputs by omitting `--fetch-storage-inputs`.
For exact candidate storage testing, pass the candidate image in place of
`shared.img`, plus `--storage-candidate-rootfs` and
`--storage-candidate-version`. The storage profiles require the inputs option;
non-storage selected fixtures do not. The synthetic UDISK and remaining GPT
geometry do not establish physical storage or installation compatibility.

The Base cases explicitly supply `k2_compat_model=k2` and require the exact
`Creality K2` machine identity, unlike the earlier shared-Pro-path hardware
matrix. Both structures use the same Linux device tree; the exported machine
descriptions distinguish the stock PA15 Z-limit configuration only. No bed
switch, heater, or motor behavior is tested. Shared TJC optical results
refer to the F012-derived state machine and actual Linux driver/evdev
interaction, not proven F021 wiring or real panel output.

Plus SPI and NV3049 cases exercise kernel panel selection and framebuffer
registration with the permissive emulator. Radio CIS/function-1 enumeration
does not mean driver binding or network association. Optional generic UVC
devices check port/driver enumeration only, not exact camera identities or
capture rates. Retain TLSC6x as untested until evidence establishes a fitted
controller and matching supported model/driver. Never promote results
automatically to confirmed fixtures.

### Provisional Base AIC8800DC registration

For F021 structure 0 (owner [#309](https://github.com/carmanspb/k2-unlocked/issues/309)),
run the original diagnostic pair against the original Base 1.1.8.9 stock
firmware, with the F021 device-tree selector rather than the F012 selector:

```sh
python3 tools/k2-kernel/base-aic-registration-contract.py \
  "$SCRIBBLER_WORK/build-arm/qemu-system-arm" inputs results --fetch
```

The public 2.0.0 trial must identify both SDIO functions but leave them
unbound; 2.0.3 must register the interface without associating. Removing the
firmware entirely must yield `firmware-unavailable`, not a false pass. The
runner verifies fresh persisted evidence and both unchanged filesystem
payloads. Supply `--candidate-image`, `--candidate-rootfs` and
`--candidate-version` together to exercise a matched new diagnostic build.
The Base stock OTA and released trial archive hashes are pinned. No firmware
bytes are stored in the repository. This is a provisional model of the shared
SDIO transport; a real Base owner has not yet confirmed candidate registration.

### Provisional NV3049 DSI stock-equivalence contract

The individual NV3049 panel model uses the shared C10 routing hypothesis and
its own independently extracted [stock protocol evidence](../../qemu/hw/arm/fixtures/provisional/f012-f021-nv3049-evidence.md).
Run the real kernel with the expected Base or Pro model:

```sh
python3 tools/k2-kernel/nv3049-contract.py \
  "$SCRIBBLER_WORK/build-arm/qemu-system-arm" candidate.img nv3049-results --model k2
```

This defaults to requiring five modeled visible targets and five independent
Goodix events. The original diagnostic kernel is already known to reject the
strict stock wait; the hosted historical job asserts that rejection explicitly.
It does **not** imply physical optical qualification or successful NV3049
initialization. The F012 TJC fixture remains separate. Reproduce the host
replay by supplying the verified original official OTA (or `--fetch`) to
`tools/k2-kernel/test-nv3049-stock.py`.

### Panel-contract snapshots

Opt-in hardware panels preserve protocol, reset, scanout and Goodix state in a
versioned migration subsection. The same exact profile must be selected when
restoring. Snapshots made before this subsection existed cannot restore an
opt-in contract and require a cold boot; ordinary permissive snapshots retain
their existing format. The real guest migration regression saves a visible (or
known modeled black) target, restores in a different QEMU process and observes
all five pixels and independent Goodix events without rebooting Linux.
