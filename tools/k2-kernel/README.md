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
handoffs exercise K2 Plus. Two DSI handoffs exercise K2 Pro. The base K2 needs
a separate kernel target before it can be qualified here.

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
and the kernel's Pro DSI path. Both F021 machine descriptions are exported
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
