# Provisional Pro and Base storage contracts

Physical [Pro F012 report #232](https://github.com/carmanspb/k2-unlocked/issues/232)
records the DV4032 61,071,360-sector eMMC, diagnostic 2.0.1, UDISK passed and
inactive slot restored. Physical [Base K2 F021 report #309](https://github.com/carmanspb/k2-unlocked/issues/309)
records DG4008 15,273,600 sectors, trial 2.0.0, UDISK passed and inactive
slot restored. These observations establish capacity and a functioning
storage path; neither trial report publishes the complete live partition map. The official matching
Pro 1.1.8.3 and Base 1.1.8.9 OTA archives are CPIO packages containing
sw-description, uboot, kernel, rootfs and checksum, not a raw factory disk.
Their sw-description references A/B named boot and root partitions, and
the stock fstab references UDISK, without partition offsets or lengths.

The exact [Pro trial source 312c6d6](https://github.com/carmanspb/k2-unlocked-platform/blob/312c6d6/compatibility-check/runtime/shared_workflow.py)
and [Base public trial release v2.0.6](https://github.com/carmanspb/k2-unlocked-platform/blob/v2.0.6/compatibility-check/runtime/shared_workflow.py)
require `check_stock_storage()` before staging and again before writes:
`bootA=94208`, `bootB=126976`, `rootfsA=159744`, `rootfsB=774144` starts
(all sectors). Their `shared/pair_storage.py:validate_partition_map()`
requires corresponding p4/p5/p6/p7 labels and sizes 32768/32768/614400/614400
512-byte sectors. A successful physical trial therefore establishes those
four qualified slot starts/sizes/minors; UDISK must exist and be the
filesystem holding the trial installation. It does not establish other
labels or UDISK offset/size/minor. The full private `shared-stock.json`
contains geometry but the public report ZIP deliberately omits it.

The Pro fixture is unchanged: four qualified slots and capacity, with
synthetic p1–p3 reserved ranges and p8 ext4 UDISK occupying the remaining
disk. No full Pro partition map is established.

For Base, the stock-only public [report #204, comment 8126452655](https://github.com/carmanspb/k2-unlocked/issues/204#issuecomment-8126452655)
contains `hardware.json` in the attached
[stock info ZIP](https://github.com/user-attachments/files/36897535/k2-stock-info.zip).
The report was collected on stock 1.1.6.3 (separate from the stock 1.1.8.9
rootfs used as the guest input); the source archive SHA-256 is
`13b741fd4cdef36cdfc548c557f4e5d3af46d8746760eed55e0655d502c7e3a1`.
Its `storage.devices` lists `mmcblk0` (15,273,600 512-byte logical
sectors) and all 14 numbered partitions with their labels, start, size,
device major/minor and detected filesystem type. The same owner's [#282](https://github.com/carmanspb/k2-unlocked/issues/282)
corroborates the F021, C10, structure-0, DG4008 identity. The distinct #309
trial establishes the four slot checks and a read-only UDISK result on
its own printer; do not merge these observations into an install qualification.

The Base fixture now uses the observed partition map, including p14 UDISK
start 2,209,792 and length 13,063,775 sectors. Boot p4/p5 each have 32,768
sectors; rootfs p6/p7 each have 614,400. It retains the stock filesystem
recognition and device numbers as observations, not emulated block contents.
The actual guest reports its own logical block size and device numbers
separately; their numbering need not match the stock kernel. GPT type IDs,
UUIDs, attributes, raw sectors, physical flash internals and the synthetic
partition contents are not owner evidence. No raw report, owner data, serial,
CID or other printer metadata is stored here.

Reuses the Plus storage contract's sparse GPT builder, synthetic sentinel,
real guest sysfs reader, original unmodified diagnostic, nonce/CRC record
validation, and allocated-extent/byte preservation checks. Real kernel
geometry must match the intentionally constructed fixture; for Base the
clean case must also match the complete observed map. An independent slot
contract checks the four qualified starts/sizes. For Pro wrong-slot shifts
bootA by -2048 sectors as before. For Base the contiguous layout requires
shortening bootA by 2048 sectors and advancing its start by 2048 to keep a
valid non-overlapping GPT. The real kernel must enumerate the changed
partition and the qualified slot check must reject it without mounting the
diagnostic. Duplicate UDISK label leaves the slot contract
valid: the original diagnostic must refuse the ambiguous mount. Clean
cases must show `udisk=mounted-read-only`; protected ranges, GPT and
synthetic UDISK data/extents must remain unchanged. The reference guest
uses a storage-only configuration, omits the unrelated touchscreen and
Wi-Fi fixture, and makes no optical or wireless claims.

Neither case emulates installing or restoring stock firmware; physical
owner reports separately confirm restore. The Base map remains a
stock-observed sysfs partition map rather than a byte-for-byte factory GPT
or confirmation of physical installation/upgrade. The Pro remainder remains
unqualified until a comparable owner sysfs report is available.

Run both storage capability profiles through the normal provisional audit:

```sh
python3 tools/k2-kernel/provisional.py "$qemu" "$shared_image" "$logs" \
  --fixture f012-dv4032-provisional-storage \
  --fixture f021-dg4008-provisional-storage \
  --storage-inputs "$inputs" --fetch-storage-inputs
```

Omit the fetch flag when reusing the pinned stock and historical diagnostic
inputs. Separate per-profile receipts record actual kernel and diagnostic
rootfs hashes and all three scoped cases. The shared image is not used for
storage unless an explicit candidate diagnostic rootfs and version are
selected. No physical qualification is implied.
