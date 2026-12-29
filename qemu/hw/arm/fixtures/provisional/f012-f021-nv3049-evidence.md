# Provisional NV3049 DSI initialization: shared F012/F021 C10 board

No physical NV3049 optical result is confirmed for these profiles. The stock
firmware's appended kernel DT defaults to **TJC**, but the independent
U-Boot DT includes an explicit individual NV3049 configuration. The shared C10
board assumption is separate from the NV3049 panel-specific command contract. F021
structure 0/1 share the Base kernel DT in this simulation; neither physical
structure detection nor the bed switch is exercised.

Independent source: [Creality 1.1.8.9 official OTA](https://file2-cdn.creality.com/file/663530e6957fb76bea859eb92cf051d6/CR0CN200400C10_R_202611231210_ota_img_V1.1.8.91.img),
archive SHA-256 `cf01578c1909029721fa0ce2b7e2ca0e06b9f9f749e9aa820745643b2cf6a0da`.
Extracted stock kernel-entry SHA-256
`4acc9798d5adecd396d70a1179afcb93af2f40f23f0bfa97dec1f17aab1b4346`;
appended DTB SHA-256
`0288c3b8d3d89ef0f079efcf8f03e61208804cb441cc80a270f7a33038352f00`.
The decompressed kernel's `nv3049_mipi_tjc39_480_800` descriptor at raw
`0xc16588` points to ARM callbacks `0xc03f6500` (power/reset), `0xc03f65b0`
(open flow), `0xc03f6624` (commands). The command table is 165 28-byte
records at raw `0xc1537c`, including four delays and the terminal FC; its
SHA-256 is `66a15e31b1369b94f6b04ad2483e089ddff9a1e252f88dd59ebcefc971faa89b`.
The 160 executed two-byte DCS writes have SHA-256
`56d6db1d2f55b4df65a9ac9520fe5c1a416e28514fe2d99812a58378e993239b`
and FNV-1a32 `4c9147e2`. No stock binary or table bytes are distributed.

The same OTA's `uboot` package SHA-256 is
`7c1cec624861d655b96aa28ff70880a2d54966d11a20a738322c406019ebc0e6`.
An 18,949-byte U-Boot DTB at package offset `0xd91b0` (SHA-256
`e21507c0579dde4640bcce6d1ce45bc9aedc8f4c8a83439646e5aa0199e3315b`)
contains independent `lcd0_1@5464000` for `nv3049_mipi_tjc39_480_800`,
`lcd_ic=nv3049_mipi_tjc_3.97`, IDs 54/0A/02. Its values are 480x800,
25 MHz, H total 510, V total 844, HBP 20/HSPW 10, VBP 24/VSPW 4
(back porch fields include sync width), `lcd_dsi_if=0` non-burst,
`lcd_dsi_lane=2`, `lcd_dsi_format=0` RGB888, `lcd_frm=1` dither.
The kernel-handoff LCD update routine in U-Boot at `0x43002c60` changes
`lcd_driver_name` only; other display properties match the default kernel DT.
Thus the NV video-mode expectation comes from the independent stock NV node,
not assumed solely from the TJC panel. The panel's own DCS format remains
`3A 77`; the separate stock TCON dither setting is evidence, not a modeled
physical color-accuracy check.

**Platform (shared hypothesis):** PE13 primary reset release (initial low is a hypothesis); PD19 secondary
reset high 10 ms, low 10 ms, high 70 ms before commands (20 ms internal reset,
40 ms open-flow wait, 10 ms after DSI enable); PD0–5 DSI function 4 from the
shared C10 DT; common DSI packet validation, scanout and backlight, 480x800
RGB888 transport. Goodix GT911 address, reset/IRQ and input checks remain
independent from panel readiness. The independent NV node establishes non-burst and the precise mode. In the
mainline sun6i host this translates to loop N1=49, data-lane mask 3 and DPHY
count encoding 1, packed RGB888 WC=1440, V active/total 800/844, VSA/VBP 4/20,
HSA/HBP/HFP/HBLK packet WC=20/24/16/1490. These modeled register assertions
do not verify analog clock frequency, voltage, duty-cycle, physical image or
color accuracy.

**Panel (NV3049 protocol only):** DCS software reset writes followed by 10 and
120 ms, vendor bank/programming sequence (verified by independent stock-table
fingerprint), final pixel format 3A 77, sleep-out 11 followed by 220 ms,
display-on 29 followed by 100 ms plus the stock open-flow 50 ms before video.
These waits reproduce the observed stock procedure, not independently measured
silicon minima. A failed strict stock-equivalence expectation calls for
investigation; it does not prove that the real panel is black or defective.

The runner executes actual ARM kernel payloads and observes five QMP target
pixels plus five independent Linux input events. The stock replay additionally
checks omissions, shortened waits, wrong format and corrupted vendor writes
against the same modeled contract. It is not a replacement for physical
qualification. Keep TJC's frozen confirmed model unchanged.

## Observed current, historical and timing-only results

The original public 2.0.3 image
`ff9975aba884c98a0853bb14db162ff33a5c3065826dc5c84272982c11b8c940`
and the current CI image
`0899dfbd6eb11d51724ed67d7795f412f068e26da7f6f064acffb5e599765316`
both enable the NV3049 driver and produce five independent Goodix input events,
but the strict model yields zero visible targets: the current Pro and Base
start video 109 ms after display-on rather than the stock 150 ms; original
public Pro starts after 110 ms and original Base rejects the same wait.
The host's burst flag is set and loop N1 is 4068, independently contrary to
the stock NV node's non-burst mode; the early scanout wait is the first
rejection. The incorrect TJC driver negative gives
`nv3049-command-packet-length` with independent Goodix events preserved.

The private scratch candidate with only the extra stock 50 ms wait (image
SHA-256 `e4b8e1c3d6b3007467895f31407e49b1a8a912514b0dd14ebc20c46639a41504`)
satisfies the video wait on both real ARM model selections, but still yields
zero visible targets and five Goodix events with
`dsi-video-burst-or-loop-timing`. Its actual burst=1, N1=4068, HSA/HBP/HFP WC=0,
HBLK WC=1440 show the distinct transport discrepancy. Lane mask 3, enabled
DPHY two-lane encoding and vertical geometry already match.

Hosted historical checks assert the exact known rejection, not a positive
hardware compatibility result. A new candidate must be run using the runner's
default `visible` expectation. Do not classify an expected rejection as successful
panel bring-up. Do not distribute the private scratch images as released firmware.

The private scratch candidate with both the additional 50 ms wait and non-burst
mode (image SHA-256 `d283d89b05d9c30130ab3384d8535d3cb262765c0e65abe9c78a240c3c91c5cc`)
passes all five modeled visible targets and five independent input events on
actual F012 and F021 kernel identities; both record NV3049 driver enabled and
no kernel errors. The observed video start is 169–170 ms after display-on,
burst=0, N1=49, HSD mask=3, DPHY GCTL=0x11, SIZE0=0x140004,
SIZE1=0x34c0320 and HSA/HBP/HFP/HBLK WC=20/24/16/1490. The unchanged frozen
F012 TJC control on the exact same candidate remains 5/5 visible and 5/5 input.
This staged A/B/C result is modeled stock-equivalence evidence only, not
physical validation of any NV3049-equipped printer.
