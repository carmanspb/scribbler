# F008 C13 / GC9503 parallel RGB / Goodix

This independently scoped fixture protects the physically working K2 Plus
GC9503 display and Goodix touch path on CR0CN240319C13 structure-0. The owner
uses this model; [issue #281](https://github.com/carmanspb/k2-unlocked/issues/281)
also reports visible output and 5/5 targets with stock 1.1.8.0 and compatibility kernel 2.0.0.
This fixture does not establish Wi-Fi, camera, storage or printing behavior.
Neither an unknown F008 board nor a ST7701 SPI variant is qualified by it.

The frozen positive is the original public Platform v2.0.6 kernel-test archive,
kernel 6.18.66-k2unlocked-2.0.0. The exact hashes and source commit are in
`f008-c13-gc9503-artifact.json`. The supported production behavior is visible in
[the released panel driver](https://github.com/carmanspb/k2-unlocked-platform/blob/f68f2978f52208beaa29e881f7b7f50b17e1e9b4/kernel/drivers/k2-panel.c),
[its command table](https://github.com/carmanspb/k2-unlocked-platform/blob/f68f2978f52208beaa29e881f7b7f50b17e1e9b4/kernel/drivers/panel-data.h)
and [the board device tree](https://github.com/carmanspb/k2-unlocked-platform/blob/f68f2978f52208beaa29e881f7b7f50b17e1e9b4/kernel/dts/k2-plus.dts).
The separate stock audit of 1.1.8.0 executed the compiled panel callback in
[bounded ARM emulation](https://github.com/carmanspb/k2-unlocked-platform/blob/f68f2978f52208beaa29e881f7b7f50b17e1e9b4/compatibility-check/developer/audit-stock-panel.py),
with mode-independent vendor command framing and sleep-out programming. The
released working production path uses per-word CS, PB9 reserved, and a distinct
27 MHz RGB mode; the stock diagnostic variant's PB9 and held-CS behavior are
not prerequisites for this physically confirmed production contract.

The peripheral samples nine actual GPIO SPI bits, rejects incomplete framing,
tracks reset, format, vendor unlock/power/gamma programming and sleep-out delay,
and only exposes RGB pixels after display-on and real TCON/PIO setup. These are
conservative behavioral bounds from the released driver and stock commands,
not independent analog silicon minimum timings or a complete command emulator.
The shared Goodix address/reset/INT contract remains independent.

Both original released 2.0.0 and the development #212 real ARM image rendered
five green targets with black adjacent pixels and delivered five corresponding
Goodix events. Two **synthetic negative controls** alter one actual GPIO cell in
each Plus embedded DT copy, not kernel code, image hashes used as behavior, or
fixture rules: PB11 clock→PB8 and PE13 reset→PE12. Both still boot and bind the
driver, but each remains black at all five targets, independently receiving
all five synthetic Goodix events. No historical physically failed GC9503
image is claimed. The current F012 TJC contract also retains its exact frozen
known-good and known-black behavior.
