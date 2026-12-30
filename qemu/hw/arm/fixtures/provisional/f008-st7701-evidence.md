# F008 ST7701 SPI/RGB initialization (provisional)

These are source-derived reference contracts, not evidence of physical
optical operation. Keep the DC contract provisional: reports include
successful visible targets (issue [#231](https://github.com/carmanspb/k2-unlocked/issues/231))
and garbled/red-bar or blank output ([#289](https://github.com/carmanspb/k2-unlocked/issues/289), [#313](https://github.com/carmanspb/k2-unlocked/issues/313)).
The later stock-matched startup fix has not independently been physically
qualified across these four panel variants.

## Reference extraction

The independent reference is the official [Creality Plus 1.1.8.0 OTA](https://file2-cdn.creality.com/file/f6cd77396fd708ed5f68bac33567fa35/CR0CN240110C10_R_202611020923_ota_img_V1.1.8.01.img).
Its Android kernel boot image SHA256 is
`bc62814ddf59512bcf6494c02c9c20b686231fe82b7afaf4c621dd1927332ca9`
and decompressed ARM payload SHA256
`94b58226665d98a61070f3fe14855b91e52b8b7a92becff743423cf28ac49ecd`.
The Allwinner U-Boot package SHA256 is
`65cf545d410d68d3af9990e7d61015801602cd97ede89c82a5e6fc589d964f47`.

The expected bytes and delays in `f008-st7701-stock.h` were independently
extracted from immediate arguments to the stock GPIO nine-bit word sender
and delay callbacks, not generated from a current K2 Unlocked candidate.
All four streams match the current driver's tables. Addresses below are
the ARM linked addresses from the stock kernel (base 0xc0008000) or
Thumb bootloader (base 0x43000000, U-Boot package entry offset 0x800).

| Selector suffix | Stock initialization range | Nine-bit word / ms delay calls | Records / words |
| --- | --- | --- | --- |
| TJC | 0xc03f707c–0xc03f7824 | 0xc03f6f50 / 0xc03f6ed4 | 45 / 242 |
| LC6 | 0xc03f7be8–0xc03f82e0 | 0xc03f7ab4 / 0xc03f7b44 | 42 / 219 |
| DC | 0xc03f8680–0xc03f8f0c | 0xc03f85e8 / 0xc03f8670 | 49 / 250 |
| LC | 0x43026c36–0x4302730c | 0x43029c72 / 0x43026354 | 43 / 227 |

The three stock kernel reset callbacks at 0xc03f6ee4,
0xc03f82f4 and 0xc03f8f20 drive reset high 50 ms, low 50 ms, high
180 ms. TJC adds 5 ms bus setup and 50 ms additional settle. LC6 and
DC have 5 ms setup. The LC bootloader's GPIO callback merely drives
reset high, sets the lines and waits 5 ms (0x430293c0–0x43029428);
it does not establish a 50/50/180 ms cold reset. Its modeled cold
reset timing is therefore a **provisional assumption** from the shared
cold-start driver, not a measured LC requirement.

Each stock open-flow callback associates initialization with the 200 ms
post-init delay, TCON enable with 150 ms before backlight. This is
independent of individual command-specific settling. LC's bootloader
flow at 0x43029f0c uses the same 200/150 ms delays.

## Separate contracts and limitations

The shared F008 board transport consumes real CS/SCL/SDA GPIO edges,
modeled reset, RGB666 pinmux, TCON and clock-gate/reset register state,
and PF0/PWM5 backlight. Confirmed GC9503 reuses the same nine-bit
transport without changing its separate readiness rules. The ST7701
board lifecycle tracks actual scanout/backlight edges and the stock
200/150 ms delays. Its four independent panel profiles check
command/data tags, vendor pages, byte values, wake state, pixel format
and post-command settling. The model requires the full stock sequence;
it does not assert the physical panel would reject every other legal
sequence.

The 3.3 V rail is fixed in the board description: analog power quality,
clock jitter, SPI edge timing and optical signals on actual hardware
are not modeled. GPIO/RGB controller state and virtual elapsed time do
not establish electrical tolerances. All profiles remain provisional.
Goodix input is an independent synthetic test, not proof of a fitted
panel's physical input. No Wi-Fi, USB, nozzle camera, printer operation
or installation claim follows.

## Reproduce

To check the independently extracted tables against the exact local stock
artifacts (no firmware execution or download):

```sh
python3 tools/k2-kernel/audit-st7701-stock.py <android-kernel-entry> <uboot-package>
```

The actual guest runner reuses the existing framebuffer/Goodix harness
and QMP pixels. It selects aligned instruction-counted virtual time
(`shift=1,align=on,sleep=on`) so host scheduling is not the source of
sub-millisecond register timing differences; the source-derived delays
are unchanged. The candidate is always the exact image being audited:

```sh
for variant in tjc lc lc6 dc; do
  python3 tools/k2-kernel/st7701-rgb-contract.py "$qemu" "$image" \
    "$logs/st7701-$variant" --variant "$variant"
done
```

The released historical 2.0.0 kernel is a stock-lifecycle negative for DC,
not a physically failing model designation: the guest boots, binds the
chosen panel and produces five Goodix events, but all five targets must
stay black with `rgb-scanout-before-init-settle`. This detects an actual
software ordering violation; it does not reproduce a physical red
stripe or establish the cause of either individual field report.

The exact public later 2.0.3 kernel artifact already pinned in
`../confirmed/f012-tjc-artifacts.json` (SHA256
`ff9975aba884c98a0853bb14db162ff33a5c3065826dc5c84272982c11b8c940`)
passes all four provisional F008 rows. Its original physical evidence
is Pro, not evidence of physical F008 optical operation. Hosted tests
run this reference and the original released 2.0.0 negative, while the
Platform aggregate must run each row against its actual candidate image.
Each runner receipt records the image, profile and actual serial SHA256.
The four executable `f008-st7701-spi-*-profile.json` profiles are also
registered with the general provisional runner and its required hosted
workflow. Run all four on a candidate using its existing command:

```sh
python3 tools/k2-kernel/provisional.py "$qemu" "$image" "$logs" \
  --fixture f008-st7701-spi-dc --fixture f008-st7701-spi-tjc \
  --fixture f008-st7701-spi-lc --fixture f008-st7701-spi-lc6
```

The runner dispatches the strict optical contract rather than the permissive
board registration probe. An actual GPIO DCS software reset (command 0x01)
after programmed readiness invalidates protocol state and is rejected until
hardware reset and complete stock initialization. A disposable ARM guest
negative transmits the nine-bit command using PB12/PB11/PB10 MMIO after a
visible target; the expected result is five black frames and five independent
Goodix events with `st7701-software-reset-after-init`. Stock's initial software
reset records are still accepted as part of their exact variant sequences.

An early ordinary wall-clock concurrent emulator run exhibited one LC
settle failure; another ordinary concurrent run passed. Aligned
instruction-counted virtual time was then used for all final runs. All
four passed with the original delays. No claim about physical timing
or the cause of the initial emulator timing difference is made.

### Effective scanout timing negative control

The TCON enable bits alone do not start the 150 ms video-to-backlight
settling interval. The actual LCD module clock, bus gate and reset release
(CCU 0xb60 and 0xb7c) must all be active; changes to either register resample
the provisional lifecycle. The confirmed GC9503 and DSI TJC contracts are
unchanged.

The real ARM negative control starts from a visible DC target, extinguishes
the backlight, gates each CCU signal separately (without changing the TCON
enables), waits, relights while scanout is still gated, and restores the
register. QTest touches only the disposable emulator MMIO. The old model
incorrectly accepts the ordering; the corrected provisional gate requires
`rgb-backlight-before-scanout-settle` with black targets and independently
working Goodix input. This is a register-level model, not a measurement of
a physical clock or panel.
