# K2 Plus F008 / AP6256 BCM4345 revision 9

The maintainer's physical 1.1.8.0-stock-based developer trial confirmed
`brcmfmac43456-sdio` for BCM4345 revision 9, firmware 7.45.96.192,
authenticated Wi-Fi association, and bidirectional application data. The
private trial records the exact package SHA and the firmware binary SHA
in this fixture's manifest. The public official Plus stock 1.1.8.0 image
contains the exact same firmware bytes. The boot board selector is not
proof of a particular fitted PCB revision. The separate K2 Plus reference
inventory documents a C13 board; the radio receipt does not independently
identify that fitted revision. No network details or original
private trial are redistributed.

[Sunplus's AP6256 module bring-up documentation](https://sunplus.atlassian.net/wiki/spaces/doc/pages/547848193)
independently records chip signature 0x15294345, revision 9, 819200 bytes
RAM at 0x198000. The mainline brcmfmac chip/SDIO code identifies this as
Cortex-R4 TCM with the 43456 firmware selection. The Platform Plus device
tree specifies PG16 supply, PG15 active-low reset, and PG10 host-wake.
The model reuses the existing stateful Broadcom SDPCM/BCDC transport,
models CR4/TCM and firmware activation, and separates the AP6256 identity
from BCM43430 and enumeration-only alternatives. Its TCM bank partition
and firmware responses are modeled, not measured physical layouts or
execution of the downloaded radio firmware.

The fixed original public 2.0.3 kernel and matching diagnostic rootfs
provide the real registration guest. It imports the matching stock
firmware through the original diagnostic and verifies both function
driver symlinks and the registered-down interface. Removing stock radio
firmware is a negative control. An additional disposable guest uses the
same kernel and modules, public stock iw, and a restricted synthetic open
AP with one local TCP echo endpoint. It exercises real kernel association
and bidirectional data, not RF or WPA2. The association root is a derived
test fixture, never the frozen original diagnostic filesystem.

The synthetic interface advertises only the currently modeled 2.4 GHz
channel set; the real AP6256 module supports dual-band. The association
guest logged unsupported ARP-offload-table queries, while real interface
association and the TCP echo both succeeded. Offload parity is outside this
contract.
