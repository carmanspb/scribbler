# K2 G21 side-reader standalone proof

This experimental path runs the original RFID controller **application**, not a protocol responder.
The authorized local F008 and F012 firmware files named
`rfd0_010_G21-rfd0_000_010.bin` are byte-identical; their SHA-256 is
`23eeaa282f70afebfe1a1f88d990276e324fad0c4fdc29fe082c6a6809dd43ca`.
The 21,040-byte application is linked at 0x08003000 (initial SP 0x20000990,
reset vector 0x080030e1). The modeled Creality loader enters this unmodified
application on a GD32E230; the stock loader is not part of the proof.

## Run

Use the locally built ARM Scribbler QEMU and your own authorized local image.
The script checks the image hash and starts one isolated virtual controller,
using a private new world and Unix UART socket. It does not contact or flash a
printer.

```sh
python3 tools/k2-rfid/probe_rfid.py \
  --qemu /path/to/qemu-system-arm \
  --image /path/to/rfd0_010_G21-rfd0_000_010.bin \
  --output ./g21-proof

python3 tools/k2-rfid/probe_rfid.py \
  --qemu /path/to/qemu-system-arm \
  --image /path/to/rfd0_010_G21-rfd0_000_010.bin \
  --output ./g21-negative --negative
```

The positive test opts in to the experimental TIMER5 model with
`SCRIBBLER_RFID_G21=1`; the negative test explicitly disables it. This flag
must only be used with the isolated G21 machine, not existing E230 fixtures.
The app uses TIMER5 (IRQ17) to service the parser and USART0 (IRQ27) to receive
and send guest bytes, nominally at 230400 baud. Unsupported peripheral pages
and TIMER5 functionality fail closed in the experimental path; other E230
behavior is unchanged.

Two consecutive read-only version queries (`f71103ff1406`) must each produce
the exact correlated 33-byte response (CRC-8 polynomial 0x07 over the length,
status, opcode, and payload). The version payload is ASCII `010` followed by
24 zero bytes. Any unsolicited, duplicate, incomplete or incorrect data fails
the probe. The negative control requires silence. Raw replies, stderr, QEMU
trace, and image/QEMU hashes are recorded in the output directory.

This verifies standalone firmware execution and version exchange only. NFC
tag detection, reading, writing, real RFID peripheral mechanics, electrical
RS-485 behavior, full printer topology, and physical qualification are not
demonstrated. No proprietary image is distributed here.

## Reader plant and timing

The G21 GPIO model connects PA0 (SCL) and PA1 (SDA) to the existing
MFRC522/FM175xx-style register-level I2C device at seven-bit address 0x28,
with **no card in its field**. The stock application sends wire addresses
0x50/0x51, writes soft reset to register 0x01 and reads 0x20 back. The
experimental opt-in `SCRIBBLER_RFID_I2C_TRACE=1` records at most 64
transaction transitions per reset, rather than every GPIO edge.

An independent G21 emulator has its own virtual clock. Incoming socket
bytes are queued against that clock rather than the unrelated host virtual
clock while retaining the existing serial transfer delay. This avoids
holding valid requests indefinitely when the standalone CPU runs behind
host time; it does not qualify electrical/shared-world bus timing.

The focused GPIO test verifies addressing, reset, and empty-field REQA
timeout without loading stock firmware:

```sh
python3 tools/k2-rfid/test_reader.py \
  --qemu /path/to/qemu-system-arm --output ./g21-reader-test
python3 tools/k2-rfid/test_timer5.py \
  --qemu /path/to/qemu-system-arm --output ./g21-timer-test
```

Use `--startup-seconds 90 --window-seconds 3` on the firmware probe to
reproduce the delayed identity request used by the integration helper.
