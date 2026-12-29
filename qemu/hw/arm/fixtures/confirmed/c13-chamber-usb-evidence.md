# F008 C13 chamber bulk USB and interrupt policy

This capability fixture protects the owner reference K2 Plus. The
[reference hardware inventory](https://github.com/carmanspb/k2-unlocked/blob/main/site/content/compatibility/K2-Plus-hardware.md)
identifies CR0CN240319C13, structure 0 and a GC9503CV UE display. The board
identity comes from that documented inventory, not a field in the matched A/B
capture receipt. An independent [C13 report](https://github.com/carmanspb/k2-unlocked/issues/281)
identifies the same board/selector and shows chamber camera 1d6c:0103 rev0200
at 4101000.usb/1, H.264 1080p15, with 30 captured frames and one error.
That report is not the owner's matched IRQ experiment and does not establish
clean camera capture or Cartographer support.

The owner's matched physical experiment used the public 2.0.0 kernel and
the exact 2.0.6 RAM-test candidate incorporating
[the dedicated-controller change](https://github.com/carmanspb/k2-unlocked-platform/pull/212).
The frozen artifact identities are in `c13-chamber-usb.json`. The positive
artifact is private and is not redistributed. It was not permanently installed
for this diagnostic.

| Physical observation | Prior 2.0.0 | RAM candidate 2.0.6 |
| --- | ---: | ---: |
| Chamber EHCI interrupts/s | 7999.3 | 125.0 |
| Regular EHCI interrupts/s | 42.3 | 42.1 |
| Camera buffers, flags, gaps | 180, 0, 0 | 180, 0, 0 |
| Valid Cartographer identify replies | 120 | 120 |
| Cartographer parser discards | 0 | 20 |

The physical serial result does not establish a clean comparative firmware or
probe-scan qualification. The required policy is camera-only ITC64 (8 ms),
regular ITC1 (125 microseconds), with dedicated chamber device-tree marker.
The stock panel and physical camera model are not changed by this fixture.

The independent ARM guest reads the kernel's live device-tree properties,
qualifies the real Linux V4L2 and CDC-ACM drivers by controller address and
port, and obtains 180 clean H.264 buffers while sending 120 framed synthetic
CDC requests. The same stream remains open after any nonempty flagged
sequence-zero startup buffer. QMP reads virtual EHCI CAPLENGTH and USBCMD
while those workloads overlap. The historical kernel must reject the policy
despite successful transport (ITC1/1); the qualified candidate must succeed
(ITC64/1). This tests actual programmed virtual hardware rather than a log
message alone.

The synthetic camera VID/PID is 1d6b:0102. Synthetic CDC 1a86:55d3 is a
provisional transport responder, not physical Cartographer firmware. See
`../provisional/c13-usb-cdc.json`. No camera packet pacing or IRQ rate is
fabricated; virtual interrupt counters are recorded for observation only.
The existing emulated stream produces around one chamber interrupt per
frame on both old and new kernels, unlike the physical camera. This cannot
predict 8 kHz-to-125 Hz physical improvement, USB recovery, isochronous
replacement cameras, or Cartographer mesh performance. Keep those results
separate from this contract.
