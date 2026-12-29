# Provisional Pro and Base storage contracts

Physical [Pro F012 report #232](https://github.com/carmanspb/k2-unlocked/issues/232)
records the DV4032 61,071,360-sector eMMC, diagnostic 2.0.1, UDISK passed and
inactive slot restored. Physical [Base K2 F021 report #309](https://github.com/carmanspb/k2-unlocked/issues/309)
records DG4008 15,273,600 sectors, trial 2.0.0, UDISK passed and inactive
slot restored. These observations establish capacity and a functioning
storage path; neither publishes the full live GPT. The official matching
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

This provisional fixture preserves those four qualified slots and actual
capacity. **Every remaining partition and UDISK size/offset is synthetic.**
For the test disk only, p1–p3 are synthetic reserved ranges and p8 is an
ext4 UDISK occupying the remainder after rootfsB. This is deliberately
not a copy of the separately confirmed Plus 14-partition factory map.
No actual owner data, serial, CID or physical flash internals are modeled.

Reuses the Plus storage contract's sparse GPT builder, synthetic sentinel,
real guest sysfs reader, original unmodified diagnostic, nonce/CRC record
validation, and allocated-extent/byte preservation checks. Real kernel
geometry must match the deliberately constructed synthetic fixture, then
an independent slot contract checks only the four qualified starts/sizes.
Wrong-slot shifts bootA by -2048 sectors: the real kernel must enumerate
the changed partition and the qualified slot check must reject it without
mounting the diagnostic. Duplicate UDISK label leaves the slot contract
valid: the original diagnostic must refuse the ambiguous mount. Clean
cases must show `udisk=mounted-read-only`; protected ranges, GPT and
synthetic UDISK data/extents must remain unchanged. The reference guest
uses a storage-only configuration, omits the unrelated touchscreen and
Wi-Fi fixture, and makes no optical or wireless claims.

Neither case emulates installing or restoring stock firmware; physical
owner reports separately confirm restore. Full factory partition map
qualification requires actual read-only owner sysfs `partition`, `start`,
`size`, `dev`, and `PARTNAME` for each `/sys/class/block/mmcblk0p*` plus
whole-disk size and logical block size. No raw blocks, identifiers,
credentials, or personal disk contents required.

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
