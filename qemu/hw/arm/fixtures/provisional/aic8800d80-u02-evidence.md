# F012 / F021 AIC8800D80 U02 (provisional)

The D80 and DC share SDIO1 but have different chip bootstrap transports.
This is a registration contract for the plain modeled U02 revision, not
physical confirmation of a fitted D80 radio or a model of the radio's
firmware execution, RF, Bluetooth or data plane. H and other revisions
remain outside this fixture even when stock images include their files.

## Independent stock and driver evidence

The pinned [official Pro 1.1.8.3 OTA](https://file2-cdn.creality.com/file/40221eb2684f795cac326080ea3c0135/CR0CN200400C10_R_202610280949_ota_img_V1.1.8.3.img)
and [official Base 1.1.8.9 OTA](https://file2-cdn.creality.com/file/663530e6957fb76bea859eb92cf051d6/CR0CN200400C10_R_202611231210_ota_img_V1.1.8.91.img)
contain the same D80 U02 firmware files. Their full rootfs digests are
distinct and pinned separately in `aic8800d80-u02-artifacts.json` and the
existing F012 DC artifact manifest. The actual stock radio file digests
are checked before guest execution. No firmware file is redistributed.

The Platform driver is pinned to [radxa-pkg/aic8800 d0b8883](https://github.com/radxa-pkg/aic8800/tree/d0b8883ce132d1d80b81ba1677a62ddf1f1d2cd9/src/SDIO/driver_fw/driver/aic8800).
Its `aic8800_bsp/aicsdio.c` identifies C8A1:0082 function 1 and
C8A1:0182 function 2. The BSP binds function 2 but selects function 1 for
actual V3 transport; unlike DC it has no function-2 boot FIFO.
`aicsdio.h` describes V3 IRQ enable 0x00, pending 0x01, wake 0x02,
flow 0x03, RX status 0x04, byte-mode enable 0x07, FIFO read 0x0f and
write 0x10. Header CRC8 uses polynomial 0x107 over the first three
bytes (`aic_bsp_driver.c:rwnx_set_cmd_tx`, `aicsdio.c:crc8_ponl_107`,
`aic8800_fdrv/rwnx_cmds.c:rwnx_set_cmd_tx`). The V3 model verifies
header CRC, exact message lengths and the observed registration command
set; unknown commands are not silently acknowledged.

The stock board description is SDIO1 at 0x04021000 using PG0–PG5 and
PG16 supply, PG15 active-low reset, PG10 host wake. The actual guest
runs the Platform DT and MMC/SDIO initialization. The emulator does not
measure the physical 3.3 V rail, wake-line electrical behavior or
clock/reset settling; it is not a physical SDIO timing qualification.

The driver reads chip revision from 0x40500000; modeled
0x00030000 specifies ordinary U02 (not H). It uploads actual firmware
to 0x00120000. The separate patch flow in `aic8800d80_compat.c`
reads version at +0x1c, config pointer at +0x198, patch structure at
+0x1a0, buffer at +0x1a4. From the actual pinned U02 payload:
0x06090101, 0x170080, 0x174000, 0x17b57c respectively. The model
returns the bytes actually written into its RAM, not invented DC table
pointers. Start requires the matching full 328720-byte U02 firmware SHA,
patch magic, exact pair count of three, and all six little-endian words
at the separate buffer. The table is `patch_tbl_8800d80` in
`aic8800d80_compat.c` plus the firmware config pointer. The pinned 2.0.3
actual BSP module (SHA256 `7563f4893662ee394c3ec42a82b07be026c425417dcb7f285d3560844757d24b`)
contains exactly three offset/value pairs: `(0xb4, 0xf3010000)`,
`(0x170, 0x0100000a)`, `(0x188, 0x00000001)`. Their absolute addresses
are `0x170134`, `0x1701f0`, `0x170208`. This reflects the pinned driver
build and default adaptivity setting, not every possible D80 config.
Omitting any word or changing its address/value, or changing the count,
rejects start before any registration reply. This is an exact frozen
stock reference; it does not claim all valid physical D80 firmware images
have that hash.

## Actual guest controls

Reuse the existing disposable GPT, exact kernel and matching
diagnostic rootfs, original diagnostic firmware importer, fresh
nonce/CRC evidence, and unchanged stock/trial payload checks. Both
F012 and F021 positively exercise actual driver binding and
registration-down. The trace independently verifies the actual V3
start, register-memory exchange and observed registration messages.

Positive source-derived registration has no physical status. The
guest vendor driver logs additional `Interrupt but no data` entries
during BSP exchanges under this emulator (508 in each positive run),
while all firmware requests and registration complete. A separate
register trace of the real Pro guest showed one reply queued, CMD52
function 1 register 0x04 returning R5 0x1001, CMD53 FIFO 0x0f draining
the reply, then an already latched SDIO interrupt (0x10000) being
reported when the guest re-enabled the host IRQ mask. The second
CMD52 returned R5 0x1000 and the BSP logged the warning. The shared
Allwinner SD host latches a high SDIO input on IRQ updates; draining
the queue deasserts the modeled card input but does not clear an
already latched host interrupt. D80 BSP's single-function handler
reads and warns on empty status; the DC handler has a different
pending/status loop. There is no V3-only early-deassert or pulse
workaround in this model. Actual electrical interrupt behavior remains
unqualified. The receipt counts these messages; no interrupt fidelity,
throughput or rate claim follows. The fixture does not model D80
scan/association or packet transfer.

The missing firmware negative tests the original firmware preparer.
The wrong-revision negative leaves all required filenames present but
substitutes the actual stock H image under the ordinary U02 filename.
The real driver loads this payload, then the model rejects the U02
start (H config pointer 0x170140 rather than 0x170080); actual diagnostic
returns module-load-failed without a registered wlan0. The patch negatives
keep the exact kernel and stock radio images,
but change one uniquely identified table word in the checksum-verified
BSP module in a disposable copy of the diagnostic rootfs: a zero value
(the same RAM result as an omitted value) or a changed offset. The
original driver still writes its valid header and count, so the actual
guest must fail at modeled start instead of registering. A host test also
checks every individually omitted/corrupted address/value and invalid
counts. No fake success based on a CIS identity or a copied DC transport.

Run the existing reference with:

```sh
python3 tools/k2-kernel/d80-registration-contract.py "$qemu" "$inputs" "$logs" --fetch
```

Use `--fetch-base` to reuse the already fetched exact Pro/DC diagnostic
inputs, or supply both verified stock rootfs files and the pinned
diagnostic pair directly. Future candidate integration accepts
`--candidate-image`, `--candidate-rootfs`, `--candidate-version` and
`--candidate-only`; the same two real model rows run against the exact
candidate, with image/diagnostic/stock/profile/raw log hashes and
actual protocol counters in their receipt.
