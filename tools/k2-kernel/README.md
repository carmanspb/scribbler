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
enumerate. Plus cases leave the radio absent until a matching model exists.
The camera endpoints are enumerated without starting a video stream. This
does not measure frame delivery or interrupts, identify the SDIO chip from
Linux, load external Wi-Fi modules, or communicate with MCUs.
