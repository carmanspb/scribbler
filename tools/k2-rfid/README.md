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
