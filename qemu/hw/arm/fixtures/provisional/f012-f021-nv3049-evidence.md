# Provisional NV3049 DSI initialization: shared F012/F021 C10 board

No physical NV3049 optical result is confirmed for these profiles. The stock
firmware's appended DT defaults to **TJC**, although the NV3049 panel descriptor
and its independent sequence are present. The shared C10 board assumption is
therefore separate from the NV3049 panel-specific command contract. F021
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

**Platform (shared hypothesis):** PE13 primary reset release (initial low is a hypothesis); PD19 secondary
reset high 10 ms, low 10 ms, high 70 ms before commands (20 ms internal reset,
40 ms open-flow wait, 10 ms after DSI enable); PD0–5 DSI function 4 from the
shared C10 DT; common DSI packet validation, scanout and backlight, 480x800
RGB888 transport. Goodix GT911 address, reset/IRQ and input checks remain
independent from panel readiness. The TJC-specific burst/loop and exact vertical
timing constraints are not assumed for NV3049; the stock effective NV3049
bootloader configuration has not been obtained. No analog voltage, duty-cycle,
signal integrity, or true optical behavior is modeled.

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

## Observed current and historical results

The original public 2.0.3 image
`ff9975aba884c98a0853bb14db162ff33a5c3065826dc5c84272982c11b8c940`
and the current CI image
`0899dfbd6eb11d51724ed67d7795f412f068e26da7f6f064acffb5e599765316`
both initialize NV3049, bind Goodix and produce five independent input events,
but the strict model yields zero visible targets: the current Pro and Base
start video 109 ms after display-on rather than the stock 150 ms; original
public Pro starts after 110 ms; original Base also rejects the same stock wait. The host's burst flag is set and loop N1 is
4068; its NV-specific validity is unresolved, not used as the rejection
criterion. The incorrect TJC driver negative gives
`nv3049-command-packet-length` with independent Goodix events preserved.
The hosted historical checks assert the exact known rejection, not a positive
hardware compatibility result. A new candidate should be run using the
runner's default `visible` expectation. Do not classify an expected rejection
in this provisional suite as evidence of successful panel bring-up.
