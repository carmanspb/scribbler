# Provisional profiles

These source-derived fixtures are separate from confirmed hardware. A passing
synthetic kernel case does not establish physical display output, a radio link,
camera capture, board revision detection, or a working printer installation.
Keep unsupported peripherals explicitly untested; never substitute another
peripheral and call it a pass.

Use the individual version-1 capability profiles and the actual guest runner
in `tools/k2-kernel/provisional.py`. Each profile records its evidence,
physical limitations, and executable scope. Stock description and shared
routing are hypotheses, not measured board behavior. Freeze and promote an
individual capability only after the exact physical combination is confirmed
and the owner approves it.

The optional shared TJC optical run uses the F012 stock-derived state machine
with the actual F021 device tree. It is a modeled hypothesis for shared wiring,
not a promotion of either Base structure. Do not modify the frozen F012 model
to make provisional cases pass.

The F021 structure-0 TJC/AIC DC profile also has a separate registration
contract (`tools/k2-kernel/base-aic-registration-contract.py`), using original
Base stock 1.1.8.9 firmware and unchanged public diagnostic artifacts. This
supplements CIS enumeration; it does not establish association, RF operation,
physical Base registration, or installation support. A new exact candidate
kernel and matching diagnostic rootfs may be supplied together to this runner.
