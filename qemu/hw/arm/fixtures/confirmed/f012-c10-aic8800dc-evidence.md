# F012 C10 / AIC8800DC SDIO

This fixture is independent of the F012 optical/touch fixture. The physical
[2.0.0 report](https://github.com/carmanspb/k2-unlocked/issues/232#issuecomment-8124844941)
found both AIC SDIO functions unbound. The physical
[2.0.1 report](https://github.com/carmanspb/k2-unlocked/issues/232#issuecomment-8137134598)
records F012 CR0CN200400C10 structure 0, stock 1.1.8.3, function1 C8A1:C08D
and function2 C8A1:C18D on 4021000.mmc, with aicwf_sdio and aicbsp_sdio
bound and wlan0 registered-down. [2.0.3](https://github.com/carmanspb/k2-unlocked/issues/232#issuecomment-8161824801)
also reports registration. No association or RF behavior was measured.

The input manifest freezes all three original kernel/diagnostic squashfs pairs
and the exact official stock OTA and stock rootfs that supply the firmware
through the diagnostic's real read-only stock mount and RAM-copy path. In the
emulator, the existing stateful AIC8800DC model gains an independently selected
second-function identity, without replacing its vendor protocol or the
default legacy model.

Boot the exact original kernel and matching diagnostic in disposable GPT eMMC
images. Read the diagnostic's real evidence record only after its fresh nonce
and payload CRC validate. The diagnostic checks both driver symlinks, the
wlan0 device identity and administrative down state. The actual original
2.0.0 pair exposes both unbound SDIO identities; exact 2.0.1 and 2.0.3 each
report `wifi-check=registered-down`. An independent negative control uses the
same 2.0.1 trial with an empty stock firmware tree and reports
`wifi-check=firmware-unavailable`. Preserve both stock and diagnostic squashfs
payloads byte-for-byte. This verifies real guest driver registration against
the stateful model, not physical RF, association, traffic or throughput.
