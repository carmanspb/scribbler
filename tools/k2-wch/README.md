# K2 stock motor and belt controller firmware research

This is an isolated, experimental investigation. It does not change any
existing Scribbler printer fixture or replace its synthetic RS-485 actors.
The current tool verifies application identity and linked layout only. No
stock application has yet executed in this experiment.

## Identify the local applications

Use an authorized local Creality firmware extraction. Keep the original
binaries outside the source tree. These specific applications were found in
the 1.1.8.9 package's F008 (Plus) and F012 (Pro) firmware directories.

```sh
python3 tools/k2-wch/inspect_app.py \
    /path/to/F008/motor/mot0_023_C30-mot2_002_081.bin \
    /path/to/F008/belt/bet0_023_C03-bet0_000_001.bin
```

The output reports the digest, linked flash alias and startup stack pointer,
along with `application_only: true` and `executed: false`. An unknown image,
unexpected size, inconsistent reset vector, or invalid startup stack fails
the check. This is not an MCU identification probe or an emulator.

| Sample | Size | Linked app alias | Reset jump target | Initial stack |
| --- | ---: | ---: | ---: | ---: |
| C30 motor 081 | 116,396 | 0x3000 | 0x373c | 0x20005000 |
| C03 belt 001 | 6,560 | 0x2000 | 0x301a | 0x20000800 |

All four motor filename variants in each sampled F008 and F012 motor
directory have the same digest. The sampled F008 and F012 belt files also
match each other. These files do not establish whether a belt is installed
on a particular printer or which motor address the board will select.

The low flash aliases follow from the actual relative reset jump, linked
vector pointers, and relocated AUIPC/ADDI startup stack instructions.
The images do not contain the preceding vendor bootloader. A future
application-entry test can map the image at its linked alias and start PC
at the application entry. It must not describe that as testing the stock
power-on bootloader or updating firmware.

Run the tool's synthetic negative controls independently:

```sh
python3 tools/k2-wch/test_inspect_app.py
```

## Evidence and unresolved identity

The motor application contains RV32 compressed instructions and code enabling
the floating-point state in machine status. It writes the WCH-associated
CSRs 0xbc0 and 0x804 and requests machine trap-vector mode 3.
The belt application also uses compressed RV32 instructions, CSR 0x804
and machine trap-vector mode 3. Its initial 2 KiB SRAM stack matches the
CH32V003 family. Both use early RCC register accesses at 0x40021000.
The belt additionally accesses GPIO/AFIO and flash-controller registers
at addresses consistent with the family manuals.

The motor image size and WCH vendor startup pattern support a V30x-class
hypothesis; they do not distinguish the exact package, chip revision or
flash/SRAM partition. In particular, 20 KiB used by the motor linker stack
does not establish how much physical SRAM is fitted. The belt evidence
supports a V003-class hypothesis but not an exact chip/package.

Refer to the manufacturer for the [CH32V003 family](https://www.wch-ic.com/products/CH32V003.html),
[CH32V303 family](https://www.wch-ic.com/products/CH32V303.html),
[CH32V307 family](https://www.wch-ic.com/products/CH32V307.html),
[QingKe V4 processor manual](https://www.wch-ic.com/downloads/QingKeV4_Processor_Manual_PDF.html),
and [V2/V3 peripheral reference](https://www.wch-ic.com/downloads/CH32FV2x_V3xRM_PDF.html).
The manufacturer SDK startup references are
[CH32V00x](https://github.com/openwch/ch32v003/blob/main/EVT/EXAM/SRC/Startup/startup_ch32v00x.S)
and [CH32V30x](https://github.com/openwch/ch32v307/blob/main/EVT/EXAM/SRC/Startup/startup_ch32v30x_D8C.S).

Before declaring a board model, obtain a chip marking, board schematic,
or authorized chip-ID evidence for each relevant revision. Read the
app's actual system-clock, UART, interrupt and GPIO use. Distinguish
observed device state from assumed reset defaults.

## Implementation stages

1. Add a separate experimental MCU machine. Do not modify the established
   T113 or GD32 peripheral fixtures. Begin with the belt, because the
   smaller application and evidence-supported SRAM make it an efficient
   first architecture test. Use a dedicated, isolated QEMU build.
2. Add scoped QingKe architectural support. Standard QEMU RISC-V supports
   RV32 and compressed instructions, but its stock CSR implementation
   rejects trap-vector mode 3 and its machine trap dispatch uses standard
   RISC-V direct/vectored modes, not WCH PFIC pointer vectors. Implement
   only for the WCH-specific CPU model: vendor CSRs, mode 3, interrupt
   entry/return and PFIC semantics from the selected family manual.
   Do not globally change the behavior of standard RISC-V CPUs.
3. Model the actual memory layout and initial application handoff, then
   add RCC, SysTick, GPIO/AFIO, flash controller and USART as required by
   the observed startup. Initially report all unimplemented register
   accesses and interrupts. Add the sensor/plant only after the trace
   identifies which samples, pins or peripherals are needed. Do not
   fake application status bytes or substitute synthetic protocol replies.
4. Use a standalone UART character backend to prove a valid reply emitted
   by executing the original app instructions. Capture the actual wire
   frame and CRC, device/address, function, status and version where the
   app supplies it. A missing interrupt or unsupported register is a
   blocker, not an excuse to generate a fake reply. Compare against the
   existing host protocol read and known stock trace.
5. Repeat with the motor application and the appropriate V30x-class core,
   including floating-point and timer/DMA behavior where the trace
   requires it. Motor dynamics, encoder inputs, load and belt force
   remain simulated plant behavior even when the controller code is
   genuine. Validate the plant separately from protocol execution.
6. Only after standalone proofs, propose new opt-in fixtures that connect
   the actual firmware-backed UARTs to the existing RS-485 line. Keep
   the stock CFS firmware and all verified hardware fixtures unchanged.
   Compare firmware-backed and synthetic runs, including contention,
   malformed traffic, late replies, the historical belt storm and
   startup errors. Seek owner agreement before replacing any existing
   qualification fixture.

The first acceptance gate is successful app execution through its
initialization and a CRC-verified UART reply from that execution,
not complete physical firmware qualification. No private stock binary
or captured private data belongs in the repository or in hosted CI.
