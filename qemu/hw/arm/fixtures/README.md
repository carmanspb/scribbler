# Hardware fixture evidence levels

- `confirmed/`: capability-specific frozen fixtures grounded in concrete,
  physical owner reports, with exact hardware identity and tested artifact
  provenance. The associated regression gate is mandatory. Changes require
  explicit owner approval; a new green emulation run is not new physical
  evidence. A confirmed display/touch fixture does not also confirm Wi-Fi,
  cameras, an entire mainboard or printer installation.
- `provisional/`: separate, evolving fixtures grounded in source, stock
  documentation, characterization, or assumptions but not yet confirmed for
  the capability on actual hardware. Report limitations. Promotion requires
  independent physical owner confirmation of the exact combination, explicit
  review, and recorded evidence. Never regenerate or promote automatically.

Share device-model code where the wiring/protocol is common; keep board,
selector, firmware and capability evidence identities distinct. The F012 TJC and F008 GC9503 display and Goodix capabilities and F012 AIC8800DC SDIO driver registration, along with the independently
confirmed K2 Plus AP6256 radio capabilities and reference eMMC/UDISK
read-only geometry, are in
`confirmed/` as independent fixtures. There is no
claim that all nominally compatible variants will work on physical hardware.

## Capability profile schema (version 1)

Each individual profile records:

- `fixture_id`, `schema`, `status` (`confirmed` or `provisional`), and its
  exact printer model/factory model, board revision, hardware structure and
  stock firmware version. Use `unknown` for facts not present in the evidence;
  do not broaden a profile to every unit sharing a name or board.
- `capabilities`: narrowly named hardware behavior, the peripheral identity
  and route (selector, bus/controller, connector/pin addresses as relevant),
  the required measured result, and the evidence kind. Keep driver enumeration,
  binding, functional operation and performance as separate capabilities.
- `physical_evidence`: original owner-report links, exact tested image or
  archive identities, observed success/failure and limitations. A separate
  frozen artifact manifest pins the bytes used to calibrate a regression gate.
- `contract`: the independent source/stock/specification provenance, the
  executable emulator/guest test, and the required candidate gate. Record
  untested capabilities separately instead of inheriting assumptions.

Examples of independent capability boundaries:

| Peripheral | Distinct evidence to preserve |
| --- | --- |
| Display and touch | Exact panel selector and wiring; visible image versus framebuffer registration; touch coordinates/IRQ versus controller detection |
| SDIO Wi-Fi | Primary and secondary function IDs, firmware provenance, driver registration, association and traffic (separate) |
| USB cameras and interrupts | Controller/physical port topology, VID/PID or model, binding, capture format/frame counts, IRQ policy/rate and independent regular USB behavior |
| Storage | Controller/device identity, capacity and filesystem access; read-only access versus verified write or recovery behavior |
| MCU and peripherals | Exact interface, address, firmware/protocol and verified exchanges; communication versus actual mechanical/thermal operation |
| Other hardware | Exact independently evidenced identity and capability; no inference from a related board or device |

Reusable emulator board and bus implementations are not themselves physical
confirmations. These profiles supply immutable evidence constraints to those
implementations; new board, peripheral and capability profiles remain separate.
