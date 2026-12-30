# Chamber camera capture: Plus, Pro and Base

This matrix is the capture-format and camera-route scope, independent of
display initialization, optical confirmation, physical interrupt rates,
and the secondary/nozzle camera.

- **Plus C13 F008:** the existing confirmed
  [C13 chamber USB contract](c13-chamber-usb.json) independently preserves
  the owner 180-frame 1080p15 bulk capture and IRQ policy. An additional
  [C13 stock 1.1.6.1 SPI DC report](https://github.com/carmanspb/k2-unlocked/issues/231#issuecomment-8132220042)
  records STD-9613V2 chamber 1d6c:0103 rev0200 at 4101000.usb/1, 1080p15,
  30 frames with no errors. Its camera result does not qualify SPI panel
  timing generally. The matrix checker does not replace the separate
  180-frame CDC/IRQ contract.
- **Pro F012 C10, structure 0, stock 1.1.8.3:** the
  [2.0.1 physical report](https://github.com/carmanspb/k2-unlocked/issues/232#issuecomment-8137134598)
  and [2.0.3 repeat](https://github.com/carmanspb/k2-unlocked/issues/232#issuecomment-8161824801)
  confirm 30 frames without errors at H.264 1280x720 15 fps. The original
  report's device-tree checkpoint records the physical STD-8126V1
  1d6c:0103 rev0200 directly at 4101000.usb/1, streaming interface 1.1
  endpoint 83 bulk. The report also lists the separate nozzle camera
  32e6:9221 bound only; its capture was not tested.
- **Base F021 C10, structure 0, stock 1.1.8.9:** the
  [physical inventory](https://github.com/carmanspb/k2-unlocked/issues/309)
  records STD-8126V1 with the same physical chamber identity, high-speed
  direct chamber route. The [2.0.0 physical follow-up](https://github.com/carmanspb/k2-unlocked/issues/309#issuecomment-8167141103)
  reports 30 H.264 720p15 frames without errors, while the overall check
  remained inconclusive because optical output and touch were unverified.
  The actual selected endpoint transfer is not public here. The synthetic
  guest bulk row does not independently confirm physical Base bulk.

The existing Platform real ARM camera matrix performs model-specific V4L2
format negotiation, reads the controller route, and captures 60 clean
consecutive synthetic H.264 frames on the same uninterrupted stream. It
accepts one nonempty flagged sequence-zero startup buffer only when the
next 60 frames are clean without gaps. This evidence validator invokes the
same checked-out matrix's row parser and checks the exact expected physical-
evidence-scoped model/selector rows, candidate image hash, and raw capture
logs. Each newly generated Platform case must include its exact
`image_sha256` and `serial_sha256` at capture completion; the verifier
rejects missing or mismatched bindings even when the summary says PASS.
The aggregate runs the real matrix on a fresh exact audited image and
uses these receipts, not archived-log replay. No additional guest
capture runner or retry is introduced.

The camera model's synthetic VID/PID is 1d6b:0102, not the physical
1d6c:0103. The generated YUYV input and encoded frames are synthetic. No
camera replacement model, physical descriptor timing, physical IRQ rate,
ISO hardware compatibility, or nozzle capture is proved by this contract.
