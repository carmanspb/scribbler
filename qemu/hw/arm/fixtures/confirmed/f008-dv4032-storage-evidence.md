# K2 Plus F008 DV4032 / UDISK

The physical [K2 Plus C13 structure-0 report](https://github.com/carmanspb/k2-unlocked/issues/281)
confirms stock 1.1.8.0, compatibility kernel 2.0.0, DV4032 eMMC manufacturer
0x45, 61,071,360 sectors, and the UDISK compatibility check passed. The
maintainer's independently archived stock sysfs partition readback on the
reference Plus supplies exact 14 labels, starts, and sector counts in
`f008-dv4032-storage-geometry.json`. The original factory boot selector
reported C10; the separate fitted reference inventory is C13. The fixture
does not contain real disk contents, personal IDs, CID serial, or network
details.

The physical [K2 Pro report](https://github.com/carmanspb/k2-unlocked/issues/232#issuecomment-8137134598)
also confirms DV4032 at 61,071,360 sectors and passed UDISK; the physical
[Base K2 report](https://github.com/carmanspb/k2-unlocked/issues/309#issuecomment-8167141103)
confirms DG4008 at 15,273,600 sectors and passed UDISK. Their full partition
maps are not established here. Do not infer them from the Plus layout.

The storage fixture boots the exact released 2.0.0 kernel and diagnostic
rootfs; the stock rootfs is extracted from the exact official Plus 1.1.8.0
OTA. It creates a disposable sparse 29.1 GiB eMMC backing image, exact GPT
partition geometry, synthetic protected partition sentinels, and a freshly
formatted ext4 UDISK carrying a benign synthetic file. The emulator uses its
generic SD/eMMC CID, not a claim to emulate DV4032 flash internals.

A first real ARM boot reads exact Linux sysfs capacity, all partition
starts, sizes and labels, without opening any disk node. The second uses
the original unmodified compatibility diagnostic and reads its actual
nonce- and CRC-validated record. A missing touch chip in this storage-only
fixture deliberately prevents latency from an unrelated human tap prompt;
this does not qualify or fail the display/touch capability.

Positive: `udisk=mounted-read-only`; the real ext4 mount is read-only
without journal replay, and unmount completes. Negative: one duplicate
UDISK label or an invalid ext4 superblock; the same real diagnostic refuses
both. Independently reread the synthetic sentinel on valid filesystems.
All protected ranges (including both boot/rootfs slots and the GPT), and
UDISK allocated extents plus their byte contents, must match exactly before
and after each boot. All corresponding sparse holes remain holes; no
need to hash tens of gigabytes of zeros. Only the explicit 512 KiB
diagnostic evidence reservation in the inactive test root is excluded.
This tests readonly mounting and preservation, not storage throughput,
wear, physical boot partition accesses, signed flashing, or stock slot
restore. Physical reports confirm restoration independently.
