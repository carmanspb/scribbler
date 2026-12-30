# Provisional AP6212A transport

The K2 Plus 1.1.8.0 OTA includes `fw_bcm43438a1.bin` and
`nvram_ap6212a.txt` as well as the distinct AP6256 pair. See the pinned
[stock and diagnostic artifacts](f008-ap6212a-artifacts.json). This supports
a BCM43430A1 transport candidate, not a fitted hardware confirmation.

The [Platform board description](https://github.com/carmanspb/k2-unlocked-platform/blob/bf4372d3d1c960754d60840dfdc471115ff03877/kernel/dts/k2-plus.dts)
uses MMC1 with PG16 power, PG15 reset, PG11 external clock and PG10 host wake.
The existing BCM43430 model already implements the driver-facing protocol.
Select it on the T113 with `wifi=ap6212a`; preserve the separate confirmed
AP6256 model and the enumeration-only `ap6212a-cis` option.

The existing registration harness boots the original ARM diagnostic kernel
and rootfs from disposable GPT eMMC and imports only the exact files from
the original stock rootfs. It verifies nonce/CRC evidence and unchanged
root filesystem payloads. A second guest run uses a derived read-only
association test rootfs with the stock `iw` utility and a local echo client,
without importing stock credentials or accessing the external network.

Guest results (not hardware validation):

| Case | Diagnostic 2.0.3 | Local candidate 2.0.6 |
| --- | --- | --- |
| Matched AP6212A files, actual brcmfmac and wlan0 registered down | Pass | Pass |
| Missing radio firmware | Rejected | Rejected |
| AP6256-only files with their original names | Rejected | Rejected |
| Synthetic open association and restricted bidirectional TCP payload | Pass | Pass |

Candidate image SHA-256
`93869020c4ca220b5fe959e7a7e292545640bc2f59c927ec65c3ce5cad35bf86`;
candidate diagnostic rootfs SHA-256
`a6f389807eafc72268714ad5fdec663742fddd03f0d844a9228d4f2811aa055e`.

The model answers the driver's protocol; it does not execute downloaded
radio machine code. The wrong-family negative checks the expected stock
file names, not mislabelled firmware contents. The actual stock secondary
SDIO class, WPA2, radio performance, physical power timing and regulatory
behavior remain unqualified. A physical report is needed before promoting
the fixture to confirmed.
