/*
 * Experimental CH32-family application entry harness. This is not a
 * board identification or vendor bootloader model.
 * SPDX-License-Identifier: GPL-2.0-or-later
 */
#include "qemu/osdep.h"
#include "qemu/units.h"
#include "qemu/error-report.h"
#include "qemu/log.h"
#include "qemu/timer.h"
#include "qemu/host-utils.h"
#include "qapi/error.h"
#include "hw/core/boards.h"
#include "hw/core/loader.h"
#include "hw/core/sysbus.h"
#include "hw/riscv/riscv_hart.h"
#include "hw/riscv/machines-qom.h"
#include "system/system.h"
#include "system/reset.h"
#include "chardev/char-fe.h"
#include "system/runstate.h"
#include "target/riscv/cpu.h"

#define TYPE_WCH_V003_APP MACHINE_TYPE_NAME("wch-v003-app")
#define TYPE_WCH_V30X_APP MACHINE_TYPE_NAME("wch-v30x-app")
#define TYPE_WCH_APP MACHINE_TYPE_NAME("wch-app")
OBJECT_DECLARE_SIMPLE_TYPE(WCHAppState, WCH_APP)

struct WCHAppState {
    MachineState parent_obj;
    RISCVHartArrayState cpus;
    MemoryRegion flash, flash_alias, ram, missing_mmio;
    MemoryRegion rcc_mmio, gpio_mmio[3], afio_mmio, flash_ctl_mmio;
    MemoryRegion usart_mmio, pfic_mmio, missing_core_mmio, tim2_mmio;
    MemoryRegion systick_mmio;
    QEMUTimer *systick_timer;
    uint32_t stk_ctl, stk_sr, stk_cnt, stk_cmp;
    int64_t stk_anchor;
    QEMUTimer *tim2_timer;
    uint16_t tim2[0x4c / 4 + 1], tim2_psc;
    int64_t tim2_anchor;
    uint64_t tim2_paused_ns;
    CharFrontend uart_chr;
    uint16_t usart[7], uart_rx;
    int strap_level;
    uint32_t rcc[10], afio[2], flash_actlr;
    struct WCHGPIO {
        uint32_t config;
        uint8_t output;
        int strap_level;
    } gpio[3];
};

static uint64_t missing_read(void *opaque, hwaddr offset, unsigned size)
{
    error_report("wch-app: unimplemented peripheral read offset 0x%" HWADDR_PRIx
                 " size %u", offset, size);
    exit(EXIT_FAILURE);
}

static void missing_write(void *opaque, hwaddr offset, uint64_t value,
                          unsigned size)
{
    error_report("wch-app: unimplemented peripheral write offset 0x%" HWADDR_PRIx
                 " size %u", offset, size);
    exit(EXIT_FAILURE);
}

static uint64_t missing_core_read(void *opaque, hwaddr offset, unsigned size)
{
    error_report("wch-app: unimplemented core read address 0x%" HWADDR_PRIx
                 " size %u", 0xe000e000 + offset, size);
    exit(EXIT_FAILURE);
}

static void missing_core_write(void *opaque, hwaddr offset, uint64_t value,
                               unsigned size)
{
    error_report("wch-app: unimplemented core write address 0x%" HWADDR_PRIx
                 " size %u", 0xe000e000 + offset, size);
    exit(EXIT_FAILURE);
}

static const MemoryRegionOps missing_core_ops = {
    .read = missing_core_read,
    .write = missing_core_write,
    .endianness = DEVICE_LITTLE_ENDIAN,
    .valid = { .min_access_size = 1, .max_access_size = 4 },
};

static const MemoryRegionOps missing_ops = {
    .read = missing_read,
    .write = missing_write,
    .endianness = DEVICE_LITTLE_ENDIAN,
    .valid = { .min_access_size = 1, .max_access_size = 4 },
};

/*
 * CH32V003 RM v1.7, sections 3.4 and 7.3. Ideal oscillator readiness:
 * if an enabled source exists in this experimental board, it is ready.
 * This is functional initialization, not a clock-accuracy measurement.
 */
static void v003_uart_check_irq(WCHAppState *s);
static void v003_tim2_reset(WCHAppState *s);
static void v003_tim2_clock_gate(WCHAppState *s, uint32_t value);

static uint64_t v003_rcc_read(void *opaque, hwaddr offset, unsigned size)
{
    WCHAppState *s = opaque;

    if (offset == 0x20 || offset >= sizeof(s->rcc)) {
        return missing_read(opaque, 0x21000 + offset, size);
    }
    return s->rcc[offset / 4];
}

static void v003_rcc_write(void *opaque, hwaddr offset, uint64_t value,
                           unsigned size)
{
    WCHAppState *s = opaque;
    uint32_t *rcc = s->rcc;
    uint32_t source;

    switch (offset) {
    case 0:
        /* CTLR flags are read-only. HSI/HSE/PLL lock is idealized only
         * after the respective source is enabled. HSE is present in
         * this declared experimental plant, not verified on a board.
         */
        rcc[0] = (rcc[0] & 0xff00) | (value & 0x010d00f9);
        if (rcc[0] & 1) {
            rcc[0] |= 1 << 1;
        }
        if (rcc[0] & (1 << 16)) {
            rcc[0] |= 1 << 17;
        }
        if ((rcc[0] & (1 << 24)) &&
            (rcc[0] & ((rcc[1] & (1 << 16)) ? (1 << 17) : (1 << 1)))) {
            rcc[0] |= 1 << 25;
        }
        break;
    case 4:
        /* SW request is writable; SWS reports the ready active source. */
        rcc[1] = (rcc[1] & 0xc) | (value & 0x0701fff3);
        source = rcc[1] & 3;
        if (source < 3 &&
            (rcc[0] & (1u << (source == 0 ? 1 : source == 1 ? 17 : 25)))) {
            rcc[1] = (rcc[1] & ~0xc) | (source << 2);
        }
        break;
    case 8:
        /* Interrupt configuration: never claim to deliver RCC interrupts. */
        if (value & 0x1f00) {
            missing_write(opaque, 0x21000 + offset, value, size);
        }
        rcc[2] &= ~((value >> 16) & 0x1f);
        break;
    case 0xc:
        /* Reset the modeled peripherals selected by APB2PRSTR. */
        if (value & 1) {
            memset(s->afio, 0, sizeof(s->afio));
        }
        for (int i = 0; i < 3; i++) {
            static const unsigned gpio_bits[] = {2, 4, 5};

            if (value & (1u << gpio_bits[i])) {
                s->gpio[i].config = 0x44444444;
                s->gpio[i].output = 0;
            }
        }
        if (value & (1u << 14)) {
            memset(s->usart, 0, sizeof(s->usart));
            s->usart[0] = 0xc0;
            s->uart_rx = 0;
            v003_uart_check_irq(s);
        }
        rcc[3] = value;
        break;
    case 0x10:
        /* The APB1 reset bits hold/reset the corresponding peripheral.
         * TIM2 and other APB1 blocks are still unimplemented; any
         * access to them outside RCC is explicitly rejected.
         */
        if (value & 1) {
            v003_tim2_reset(s);
        }
        rcc[4] = value;
        break;
    case 0x14:
    case 0x18:
        rcc[offset / 4] = value;
        break;
    case 0x1c:
        v003_tim2_clock_gate(s, value);
        break;
    default:
        missing_write(opaque, 0x21000 + offset, value, size);
    }
}

static const MemoryRegionOps v003_rcc_ops = {
    .read = v003_rcc_read,
    .write = v003_rcc_write,
    .endianness = DEVICE_LITTLE_ENDIAN,
    .valid = { .min_access_size = 4, .max_access_size = 4 },
};

static uint64_t v003_gpio_read(void *opaque, hwaddr offset, unsigned size)
{
    struct WCHGPIO *gpio = opaque;

    switch (offset) {
    case 0:
        return gpio->config;
    case 8: {
        uint8_t bits = 0;

        if (gpio->strap_level < 0) {
            error_report("wch-app: GPIO input plant not selected");
            exit(EXIT_FAILURE);
        }
        /* Only port C has an explicit stock-app strap experiment.
         * Model output levels and configured pulls; unused floating
         * pins are low in this declared test plant, not hardware facts.
         */
        for (int i = 0; i < 8; i++) {
            unsigned mode = (gpio->config >> (i * 4)) & 0xf;

            if ((mode & 3) || mode == 8) {
                bits |= gpio->output & (1u << i);
            }
        }
        return (bits & ~8u) | (gpio->strap_level ? 8u : 0u);
    }
    case 0xc:
        return gpio->output;
    default:
        /* No invented level on an input with unknown board wiring. */
        error_report("wch-app: GPIO read offset 0x%" HWADDR_PRIx
                     " requires a pin/lock model", offset);
        exit(EXIT_FAILURE);
    }
}

static void v003_gpio_write(void *opaque, hwaddr offset, uint64_t value,
                            unsigned size)
{
    struct WCHGPIO *gpio = opaque;

    switch (offset) {
    case 0:
        gpio->config = value;
        break;
    case 0xc:
        gpio->output = value;
        break;
    case 0x10:
        gpio->output = (gpio->output & ~(value >> 16)) | value;
        break;
    case 0x14:
        gpio->output &= ~value;
        break;
    default:
        error_report("wch-app: unsupported GPIO write offset 0x%" HWADDR_PRIx,
                     offset);
        exit(EXIT_FAILURE);
    }
}

static const MemoryRegionOps v003_gpio_ops = {
    .read = v003_gpio_read,
    .write = v003_gpio_write,
    .endianness = DEVICE_LITTLE_ENDIAN,
    .valid = { .min_access_size = 4, .max_access_size = 4 },
};

static uint64_t v003_afio_read(void *opaque, hwaddr offset, unsigned size)
{
    WCHAppState *s = opaque;

    if (offset == 4 || offset == 8) {
        return s->afio[offset / 4 - 1];
    }
    return missing_read(opaque, 0x10000 + offset, size);
}

static void v003_afio_write(void *opaque, hwaddr offset, uint64_t value,
                            unsigned size)
{
    WCHAppState *s = opaque;

    if (offset == 4 || offset == 8) {
        s->afio[offset / 4 - 1] = value;
    } else {
        missing_write(opaque, 0x10000 + offset, value, size);
    }
}

static const MemoryRegionOps v003_afio_ops = {
    .read = v003_afio_read,
    .write = v003_afio_write,
    .endianness = DEVICE_LITTLE_ENDIAN,
    .valid = { .min_access_size = 4, .max_access_size = 4 },
};

static uint64_t v003_flash_read(void *opaque, hwaddr offset, unsigned size)
{
    WCHAppState *s = opaque;

    /* RM section 16.3.1: functional wait-state setting, no flash timing. */
    return s->flash_actlr;
}

static void v003_flash_write(void *opaque, hwaddr offset, uint64_t value,
                              unsigned size)
{
    WCHAppState *s = opaque;

    if ((value & 3) > 1) {
        missing_write(opaque, 0x22000 + offset, value, size);
    }
    s->flash_actlr = value & 3;
}

static const MemoryRegionOps v003_flash_ops = {
    .read = v003_flash_read,
    .write = v003_flash_write,
    .endianness = DEVICE_LITTLE_ENDIAN,
    .valid = { .min_access_size = 4, .max_access_size = 4 },
};

/* CH32V003 RM chapter 12. A character backend carries only bytes that
 * the guest writes to DATAR. This functional USART does not model wire
 * baud duration, transceiver enable timing, or analog electrical effects.
 */
#define USART_RXNE (1u << 5)
#define USART_TC (1u << 6)
#define USART_TXE (1u << 7)
#define USART_RE (1u << 2)
#define USART_TE (1u << 3)
#define USART_UE (1u << 13)

static void v003_uart_check_irq(WCHAppState *s)
{
    CPURISCVState *env = &s->cpus.harts[0].env;
    /* CH32V003 SDK: USART1 IRQ number 32. RXNEIE, TCIE and TXEIE
     * occupy the corresponding flag positions in CTLR1.
     */
    if ((s->usart[3] & USART_UE) &&
        (s->usart[0] & s->usart[3] & (USART_RXNE | USART_TC | USART_TXE))) {
        env->wch_pfic_level[1] |= 1;
    } else {
        env->wch_pfic_level[1] &= ~1u;
    }
    wch_v2_pfic_update(env);
}

static int v003_uart_can_rx(void *opaque)
{
    WCHAppState *s = opaque;

    return ((s->usart[3] & (USART_UE | USART_RE)) == (USART_UE | USART_RE)) &&
           !(s->usart[0] & USART_RXNE);
}

static void v003_uart_rx(void *opaque, const uint8_t *buffer, int size)
{
    WCHAppState *s = opaque;

    if (size != 1 || !v003_uart_can_rx(s)) {
        error_report("wch-app: USART1 RX overrun not implemented");
        exit(EXIT_FAILURE);
    }
    s->uart_rx = buffer[0];
    s->usart[0] |= USART_RXNE;
    v003_uart_check_irq(s);
}

static uint64_t v003_uart_read(void *opaque, hwaddr offset, unsigned size)
{
    WCHAppState *s = opaque;
    unsigned index = offset / 4;

    if ((offset & 3) || index >= ARRAY_SIZE(s->usart)) {
        return missing_read(opaque, 0x13800 + offset, size);
    }
    if (index == 1) {
        uint16_t value = s->uart_rx;

        s->usart[0] &= ~USART_RXNE;
        qemu_chr_fe_accept_input(&s->uart_chr);
        v003_uart_check_irq(s);
        return value;
    }
    return s->usart[index];
}

static void v003_uart_write(void *opaque, hwaddr offset, uint64_t value,
                            unsigned size)
{
    WCHAppState *s = opaque;
    unsigned index = offset / 4;

    if ((offset & 3) || index >= ARRAY_SIZE(s->usart)) {
        missing_write(opaque, 0x13800 + offset, value, size);
    }
    switch (index) {
    case 0:
        /* These status flags support software clearing by writing zero. */
        s->usart[0] &= value | ~(USART_RXNE | USART_TC | (3u << 8));
        break;
    case 1:
        if ((s->usart[3] & (USART_UE | USART_TE)) == (USART_UE | USART_TE)) {
            uint8_t byte = value;

            if ((s->usart[3] & (1u << 12)) || !qemu_chr_fe_backend_connected(
                    &s->uart_chr)) {
                error_report("wch-app: 9-bit/unconnected USART1 TX unsupported");
                exit(EXIT_FAILURE);
            }
            if (qemu_chr_fe_write_all(&s->uart_chr, &byte, 1) != 1) {
                error_report("wch-app: USART1 character transport write failed");
                exit(EXIT_FAILURE);
            }
            s->usart[0] |= USART_TC | USART_TXE;
        }
        break;
    case 3:
        s->usart[index] = value & 0x3fff;
        qemu_chr_fe_accept_input(&s->uart_chr);
        break;
    case 4:
    case 5:
        /* No DMA, synchronous clock or hardware flow control modeled. */
        if ((index == 4 && (value & (1u << 11))) ||
            (index == 5 && (value & 0x3c0))) {
            missing_write(opaque, 0x13800 + offset, value, size);
        }
        s->usart[index] = value;
        break;
    default:
        s->usart[index] = value;
        break;
    }
    v003_uart_check_irq(s);
}

static const MemoryRegionOps v003_uart_ops = {
    .read = v003_uart_read,
    .write = v003_uart_write,
    .endianness = DEVICE_LITTLE_ENDIAN,
    .valid = { .min_access_size = 2, .max_access_size = 4 },
};

/* WCH V2 manual section 3.1: interrupt enable/pending are read-only
 * through status banks, and W1S/W1C through independent control banks.
 */
static uint64_t v003_pfic_read(void *opaque, hwaddr offset, unsigned size)
{
    WCHAppState *s = opaque;
    CPURISCVState *env = &s->cpus.harts[0].env;

    if (offset < 0x20 && size == 4 && !(offset & 3)) {
        return env->wch_pfic_enable[offset / 4];
    }
    if (offset >= 0x20 && offset < 0x40 && size == 4 && !(offset & 3)) {
        unsigned bank = (offset - 0x20) / 4;

        return env->wch_pfic_pending[bank] | env->wch_pfic_level[bank];
    }
    if (offset >= 0x300 && offset < 0x320 && size == 4 && !(offset & 3)) {
        unsigned bank = (offset - 0x300) / 4;

        return env->wch_pfic_active &&
               env->wch_pfic_active / 32 == bank ?
               1u << (env->wch_pfic_active % 32) : 0;
    }
    if (offset >= 0x400 && offset + size <= 0x500) {
        uint32_t value = 0;

        for (int i = 0; i < size; i++) {
            value |= (uint32_t)env->wch_pfic_priority[offset - 0x400 + i]
                     << (8 * i);
        }
        return value;
    }
    return missing_core_read(opaque, offset, size);
}

static void v003_pfic_write(void *opaque, hwaddr offset, uint64_t value,
                            unsigned size)
{
    WCHAppState *s = opaque;
    CPURISCVState *env = &s->cpus.harts[0].env;

    if (offset >= 0x100 && offset < 0x120 && size == 4 && !(offset & 3)) {
        env->wch_pfic_enable[(offset - 0x100) / 4] |= value;
    } else if (offset >= 0x180 && offset < 0x1a0 && size == 4 &&
               !(offset & 3)) {
        env->wch_pfic_enable[(offset - 0x180) / 4] &= ~value;
        env->wch_pfic_enable[0] |= 0xc;
    } else if (offset >= 0x200 && offset < 0x220 && size == 4 &&
               !(offset & 3)) {
        env->wch_pfic_pending[(offset - 0x200) / 4] |= value;
    } else if (offset >= 0x280 && offset < 0x2a0 && size == 4 &&
               !(offset & 3)) {
        env->wch_pfic_pending[(offset - 0x280) / 4] &= ~value;
    } else if (offset >= 0x400 && offset + size <= 0x500) {
        for (int i = 0; i < size; i++) {
            env->wch_pfic_priority[offset - 0x400 + i] =
                (value >> (8 * i)) & 0xc0;
        }
    } else {
        missing_core_write(opaque, offset, value, size);
    }
    wch_v2_pfic_update(env);
}

static const MemoryRegionOps v003_pfic_ops = {
    .read = v003_pfic_read,
    .write = v003_pfic_write,
    .endianness = DEVICE_LITTLE_ENDIAN,
    .valid = { .min_access_size = 1, .max_access_size = 4 },
};

/* RM chapter 11: ordinary edge-aligned up-counting TIM2 update timer.
 * Clock condition is the declared ideal 24 MHz HSI/HSE input, doubled
 * if PLL is selected. Capture, PWM, DMA and down-counting are not modeled.
 */
static uint32_t v003_hclk(WCHAppState *s)
{
    static const uint16_t divisor[] = {1, 2, 3, 4, 5, 6, 7, 8,
                                      2, 4, 8, 16, 32, 64, 128, 256};
    uint32_t hz = (s->rcc[1] & 0xc) == 8 ? 48000000 : 24000000;

    return hz / divisor[(s->rcc[1] >> 4) & 15];
}

static void v003_tim2_irq(WCHAppState *s)
{
    CPURISCVState *env = &s->cpus.harts[0].env;
    uint32_t mask = 1u << (38 - 32);

    if (s->tim2[3] & s->tim2[4] & 1) {
        env->wch_pfic_level[1] |= mask;
    } else {
        env->wch_pfic_level[1] &= ~mask;
    }
    wch_v2_pfic_update(env);
}

static uint64_t v003_tim2_elapsed(WCHAppState *s)
{
    uint64_t ns = qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL) - s->tim2_anchor;

    return muldiv64(ns, v003_hclk(s), 1000000000u) / (s->tim2_psc + 1);
}

static bool v003_tim2_running(WCHAppState *s)
{
    return (s->tim2[0] & 1) && (s->rcc[7] & 1) && !(s->rcc[4] & 1);
}

static void v003_tim2_arm(WCHAppState *s)
{
    uint32_t ticks = (uint32_t)s->tim2[11] + 1 - s->tim2[9];
    uint64_t ns;

    timer_del(s->tim2_timer);
    if (!v003_tim2_running(s)) {
        return;
    }
    ns = muldiv64(ticks * (uint64_t)(s->tim2_psc + 1),
                  1000000000u, v003_hclk(s)) + 1;
    timer_mod_ns(s->tim2_timer, s->tim2_anchor + ns);
}

/* CH32V003 RM 3.4.8: TIM2EN gates the module clock, not reset.
 * Preserve the counter and elapsed fractional tick in this functional
 * clock model, and do not emit an update while the gate is closed.
 */
static void v003_tim2_clock_gate(WCHAppState *s, uint32_t value)
{
    bool enabled = s->rcc[7] & 1;
    int64_t now = qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL);

    if (enabled && !(value & 1)) {
        if (v003_tim2_running(s)) {
            uint64_t ticks = muldiv64(now - s->tim2_anchor, v003_hclk(s),
                                      1000000000u) / (s->tim2_psc + 1);
            uint64_t whole_ns = muldiv64(ticks * (s->tim2_psc + 1ULL),
                                         1000000000u, v003_hclk(s));

            s->tim2[9] = (s->tim2[9] + ticks) %
                         ((uint32_t)s->tim2[11] + 1);
            s->tim2_paused_ns = now - s->tim2_anchor - whole_ns;
        }
        timer_del(s->tim2_timer);
    }
    s->rcc[7] = value;
    if (!enabled && (value & 1)) {
        s->tim2_anchor = now - s->tim2_paused_ns;
        s->tim2_paused_ns = 0;
        v003_tim2_arm(s);
    }
}

static void v003_tim2_update(void *opaque)
{
    WCHAppState *s = opaque;

    if (!v003_tim2_running(s)) {
        return;
    }
    s->tim2[9] = 0;
    s->tim2_anchor = qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL);
    s->tim2_psc = s->tim2[10];
    if (!(s->tim2[0] & 2)) {
        s->tim2[4] |= 1; /* UIF */
    }
    if (s->tim2[0] & 8) {
        s->tim2[0] &= ~1;
    }
    v003_tim2_irq(s);
    v003_tim2_arm(s);
}

static void v003_tim2_reset(WCHAppState *s)
{
    memset(s->tim2, 0, sizeof(s->tim2));
    s->tim2[11] = 0xffff;
    s->tim2_psc = 0;
    s->tim2_paused_ns = 0;
    s->tim2_anchor = qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL);
    timer_del(s->tim2_timer);
    v003_tim2_irq(s);
}

static uint64_t v003_tim2_read(void *opaque, hwaddr offset, unsigned size)
{
    WCHAppState *s = opaque;

    if ((offset & 3) || offset >= 0x30) {
        return missing_read(opaque, offset, size);
    }
    if (offset == 0x24 && v003_tim2_running(s)) {
        return (s->tim2[9] + v003_tim2_elapsed(s)) %
               ((uint32_t)s->tim2[11] + 1);
    }
    return s->tim2[offset / 4];
}

static void v003_tim2_write(void *opaque, hwaddr offset, uint64_t value,
                            unsigned size)
{
    WCHAppState *s = opaque;

    switch (offset) {
    case 0:
        if (value & ~0x0f) {
            missing_write(opaque, offset, value, size);
        }
        if (s->tim2[0] & 1) {
            s->tim2[9] = v003_tim2_read(s, 0x24, 2);
        }
        s->tim2[0] = value;
        s->tim2_paused_ns = 0;
        s->tim2_anchor = qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL);
        v003_tim2_arm(s);
        break;
    case 4:
    case 8:
    case 0x18:
    case 0x1c:
    case 0x20:
        if (value) {
            missing_write(opaque, offset, value, size);
        }
        break;
    case 0xc:
        if (value & ~1u) {
            missing_write(opaque, offset, value, size);
        }
        s->tim2[3] = value;
        v003_tim2_irq(s);
        break;
    case 0x10:
        s->tim2[4] &= value;
        v003_tim2_irq(s);
        break;
    case 0x14:
        if (value & ~1u) {
            missing_write(opaque, offset, value, size);
        }
        if (value & 1) {
            s->tim2[9] = 0;
            s->tim2_psc = s->tim2[10];
            s->tim2_paused_ns = 0;
            s->tim2_anchor = qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL);
            if (!(s->tim2[0] & 6)) {
                s->tim2[4] |= 1;
            }
            v003_tim2_irq(s);
            v003_tim2_arm(s);
        }
        break;
    case 0x24:
    case 0x28:
    case 0x2c:
        if (offset == 0x2c && (s->tim2[0] & 1)) {
            missing_write(opaque, offset, value, size);
        }
        s->tim2[offset / 4] = value;
        if (offset == 0x24) {
            s->tim2_paused_ns = 0;
            s->tim2_anchor = qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL);
        }
        v003_tim2_arm(s);
        break;
    default:
        missing_write(opaque, offset, value, size);
    }
}

static const MemoryRegionOps v003_tim2_ops = {
    .read = v003_tim2_read,
    .write = v003_tim2_write,
    .endianness = DEVICE_LITTLE_ENDIAN,
    .valid = { .min_access_size = 2, .max_access_size = 4 },
};

/* QingKe V2 core manual chapter 4, 32-bit upward SysTick comparator. */
static uint32_t v003_stk_hz(WCHAppState *s)
{
    return v003_hclk(s) / ((s->stk_ctl & 4) ? 1 : 8);
}

static uint32_t v003_stk_count(WCHAppState *s)
{
    if (s->stk_ctl & 1) {
        return s->stk_cnt + muldiv64(
            qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL) - s->stk_anchor,
            v003_stk_hz(s), 1000000000u);
    }
    return s->stk_cnt;
}

static void v003_stk_irq(WCHAppState *s)
{
    CPURISCVState *env = &s->cpus.harts[0].env;
    uint32_t flags = ((s->stk_ctl & 2) && s->stk_sr ? 1u << 12 : 0) |
                     ((s->stk_ctl & (1u << 31)) ? 1u << 14 : 0);

    env->wch_pfic_level[0] =
        (env->wch_pfic_level[0] & ~((1u << 12) | (1u << 14))) | flags;
    wch_v2_pfic_update(env);
}

static void v003_stk_arm(WCHAppState *s)
{
    uint64_t ticks = (uint32_t)(s->stk_cmp - s->stk_cnt);

    timer_del(s->systick_timer);
    if (s->stk_ctl & 1) {
        if (!ticks) {
            ticks = s->stk_sr ? 1ULL << 32 : 1;
        }
        timer_mod_ns(s->systick_timer, s->stk_anchor +
                     muldiv64(ticks, 1000000000u, v003_stk_hz(s)) + 1);
    }
}

static void v003_stk_match(void *opaque)
{
    WCHAppState *s = opaque;

    s->stk_cnt = s->stk_ctl & 8 ? 0 : s->stk_cmp;
    s->stk_anchor = qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL);
    s->stk_sr = 1;
    v003_stk_irq(s);
    v003_stk_arm(s);
}

static uint64_t v003_stk_read(void *opaque, hwaddr offset, unsigned size)
{
    WCHAppState *s = opaque;

    switch (offset) {
    case 0: return s->stk_ctl;
    case 4: return s->stk_sr;
    case 8: return v003_stk_count(s);
    case 0x10: return s->stk_cmp;
    default: return missing_core_read(opaque, 0x1000 + offset, size);
    }
}

static void v003_stk_write(void *opaque, hwaddr offset, uint64_t value,
                           unsigned size)
{
    WCHAppState *s = opaque;

    s->stk_cnt = v003_stk_count(s);
    s->stk_anchor = qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL);
    switch (offset) {
    case 0:
        s->stk_ctl = value & 0x8000000f;
        break;
    case 4:
        s->stk_sr &= value;
        break;
    case 8:
        s->stk_cnt = value;
        break;
    case 0x10:
        s->stk_cmp = value;
        break;
    default:
        missing_core_write(opaque, 0x1000 + offset, value, size);
    }
    v003_stk_irq(s);
    v003_stk_arm(s);
}

static const MemoryRegionOps v003_stk_ops = {
    .read = v003_stk_read,
    .write = v003_stk_write,
    .endianness = DEVICE_LITTLE_ENDIAN,
    .valid = { .min_access_size = 4, .max_access_size = 4 },
};

static void wch_v003_reset(void *opaque)
{
    WCHAppState *s = opaque;

    s->flash_actlr = 0;
    s->stk_ctl = s->stk_sr = s->stk_cnt = s->stk_cmp = 0;
    s->stk_anchor = qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL);
    timer_del(s->systick_timer);
    v003_stk_irq(s);
    v003_tim2_reset(s);
    memset(s->usart, 0, sizeof(s->usart));
    s->usart[0] = USART_TC | USART_TXE;
    s->uart_rx = 0;
    memset(s->rcc, 0, sizeof(s->rcc));
    s->rcc[0] = 0x83;  /* trim default; calibration byte unspecified */
    s->rcc[1] = 0x20;
    s->rcc[5] = 4;
    s->rcc[9] = 0x0c000000;
    memset(s->afio, 0, sizeof(s->afio));
    for (int i = 0; i < 3; i++) {
        s->gpio[i].strap_level = i == 1 ? s->strap_level : -1;
        s->gpio[i].config = 0x44444444;
        s->gpio[i].output = 0;
    }
}

static void wch_v003_peripherals(WCHAppState *s, MemoryRegion *sysmem)
{
    static const hwaddr ports[] = {0x40010800, 0x40011000, 0x40011400};

    memory_region_init_io(&s->rcc_mmio, OBJECT(s), &v003_rcc_ops, s,
                          "wch.rcc", sizeof(s->rcc));
    memory_region_add_subregion_overlap(sysmem, 0x40021000, &s->rcc_mmio, 1);
    memory_region_init_io(&s->afio_mmio, OBJECT(s), &v003_afio_ops, s,
                          "wch.afio", 0xc);
    memory_region_add_subregion_overlap(sysmem, 0x40010000, &s->afio_mmio, 1);
    for (int i = 0; i < ARRAY_SIZE(ports); i++) {
        memory_region_init_io(&s->gpio_mmio[i], OBJECT(s), &v003_gpio_ops,
                              &s->gpio[i], "wch.gpio", 0x1c);
        memory_region_add_subregion_overlap(sysmem, ports[i], &s->gpio_mmio[i], 1);
    }
    memory_region_init_io(&s->flash_ctl_mmio, OBJECT(s), &v003_flash_ops, s,
                          "wch.flash-latency", 4);
    memory_region_add_subregion_overlap(sysmem, 0x40022000,
                                        &s->flash_ctl_mmio, 1);
    memory_region_init_io(&s->usart_mmio, OBJECT(s), &v003_uart_ops, s,
                          "wch.usart1", 0x1c);
    memory_region_add_subregion_overlap(sysmem, 0x40013800, &s->usart_mmio, 1);
    memory_region_init_io(&s->pfic_mmio, OBJECT(s), &v003_pfic_ops, s,
                          "wch.pfic", 0x1000);
    memory_region_add_subregion_overlap(sysmem, 0xe000e000, &s->pfic_mmio, 1);
    qemu_chr_fe_init(&s->uart_chr, serial_hd(0), &error_fatal);
    qemu_chr_fe_set_handlers(&s->uart_chr, v003_uart_can_rx, v003_uart_rx,
                             NULL, NULL, s, NULL, true);
    memory_region_init_io(&s->tim2_mmio, OBJECT(s), &v003_tim2_ops, s,
                          "wch.tim2", 0x50);
    memory_region_add_subregion_overlap(sysmem, 0x40000000, &s->tim2_mmio, 1);
    s->tim2_timer = timer_new_ns(QEMU_CLOCK_VIRTUAL, v003_tim2_update, s);
    memory_region_init_io(&s->systick_mmio, OBJECT(s), &v003_stk_ops, s,
                          "wch.systick", 0x14);
    memory_region_add_subregion_overlap(sysmem, 0xe000f000,
                                        &s->systick_mmio, 1);
    s->systick_timer = timer_new_ns(QEMU_CLOCK_VIRTUAL, v003_stk_match, s);
    qemu_register_reset(wch_v003_reset, s);
}

static void wch_app_init(MachineState *machine)
{
    WCHAppState *s = WCH_APP(machine);
    MemoryRegion *sysmem = get_system_memory();
    bool v2 = object_dynamic_cast(OBJECT(machine), TYPE_WCH_V003_APP) != NULL;
    hwaddr entry = v2 ? 0x2000 : 0x3000;
    uint64_t flash_size = v2 ? 16 * KiB : 128 * KiB;
    ram_addr_t ram_size = v2 ? 2 * KiB : 32 * KiB;

    if (!machine->kernel_filename) {
        error_report("wch-app: supply -kernel APPLICATION.bin");
        exit(EXIT_FAILURE);
    }
    memory_region_init_rom(&s->flash, NULL, "wch.flash", flash_size,
                           &error_fatal);
    /* Explicit erased-flash test condition outside the supplied app.
     * The original bootloader/calibration pages are not available.
     */
    memset(memory_region_get_ram_ptr(&s->flash), 0xff, flash_size);
    memory_region_add_subregion(sysmem, 0, &s->flash);
    memory_region_init_alias(&s->flash_alias, OBJECT(machine),
                             "wch.flash-alias", &s->flash, 0, flash_size);
    memory_region_add_subregion(sysmem, 0x08000000, &s->flash_alias);
    /* The V003's 2 KiB is deliberately smaller than a host allocation
     * page. Its guest-visible range is the chip's exact SRAM size.
     */
    memory_region_init_ram(&s->ram, NULL, "wch.sram", ram_size, &error_fatal);
    memory_region_add_subregion(sysmem, 0x20000000, &s->ram);
    if (load_image_targphys(machine->kernel_filename, entry, flash_size - entry,
                            &error_fatal) <= 0) {
        error_report("wch-app: empty or invalid application image");
        exit(EXIT_FAILURE);
    }

    object_initialize_child(OBJECT(machine), "cpus", &s->cpus,
                            TYPE_RISCV_HART_ARRAY);
    object_property_set_str(OBJECT(&s->cpus), "cpu-type", machine->cpu_type,
                            &error_abort);
    object_property_set_int(OBJECT(&s->cpus), "num-harts", 1, &error_abort);
    object_property_set_int(OBJECT(&s->cpus), "resetvec", entry, &error_abort);
    sysbus_realize(SYS_BUS_DEVICE(&s->cpus), &error_fatal);

    /* Deliberately fail at the first unsupported peripheral access, rather
     * than allowing invented register defaults to masquerade as a boot.
     */
    memory_region_init_io(&s->missing_mmio, OBJECT(machine), &missing_ops, s,
                          "wch.missing-mmio", 0x20000000);
    memory_region_add_subregion(sysmem, 0x40000000, &s->missing_mmio);
    memory_region_init_io(&s->missing_core_mmio, OBJECT(machine),
                          &missing_core_ops, s, "wch.missing-core", 0x2000);
    memory_region_add_subregion(sysmem, 0xe000e000, &s->missing_core_mmio);
    if (v2) {
        wch_v003_peripherals(s, sysmem);
    }
}

static void wch_app_class_init(ObjectClass *oc, const void *data)
{
    MachineClass *mc = MACHINE_CLASS(oc);

    mc->init = wch_app_init;
    mc->max_cpus = mc->min_cpus = mc->default_cpus = 1;
    mc->no_floppy = mc->no_cdrom = mc->no_parallel = 1;
}

static char *wch_get_strap(Object *obj, Error **errp)
{
    WCHAppState *s = WCH_APP(obj);

    return g_strdup(s->strap_level < 0 ? "unset" :
                    s->strap_level ? "high" : "low");
}

static void wch_set_strap(Object *obj, const char *value, Error **errp)
{
    WCHAppState *s = WCH_APP(obj);

    if (!strcmp(value, "high")) {
        s->strap_level = 1;
    } else if (!strcmp(value, "low")) {
        s->strap_level = 0;
    } else {
        error_setg(errp, "address-strap must be low or high");
    }
}

static void wch_app_instance_init(Object *obj)
{
    WCHAppState *s = WCH_APP(obj);

    s->strap_level = -1;
}

static void wch_v003_class_init(ObjectClass *oc, const void *data)
{
    MachineClass *mc = MACHINE_CLASS(oc);
    static const char *const cpus[] = { TYPE_RISCV_CPU_QINGKE_V2, NULL };

    mc->desc = "Experimental CH32V003-family application entry (no PFIC yet)";
    mc->default_cpu_type = TYPE_RISCV_CPU_QINGKE_V2;
    mc->valid_cpu_types = cpus;
    mc->default_ram_size = 2 * KiB;
    object_class_property_add_str(oc, "address-strap", wch_get_strap,
                                  wch_set_strap);
}

static void wch_v30x_class_init(ObjectClass *oc, const void *data)
{
    MachineClass *mc = MACHINE_CLASS(oc);
    static const char *const cpus[] = { TYPE_RISCV_CPU_QINGKE_V4, NULL };

    mc->desc = "Experimental CH32V30x D8-class app entry (not a proven SKU)";
    mc->default_cpu_type = TYPE_RISCV_CPU_QINGKE_V4;
    mc->valid_cpu_types = cpus;
    mc->default_ram_size = 32 * KiB;
}

static const TypeInfo wch_types[] = {
    {
        .name = TYPE_WCH_APP,
        .parent = TYPE_MACHINE,
        .abstract = true,
        .instance_size = sizeof(WCHAppState),
        .instance_init = wch_app_instance_init,
        .class_init = wch_app_class_init,
    }, {
        .name = TYPE_WCH_V003_APP,
        .parent = TYPE_WCH_APP,
        .class_init = wch_v003_class_init,
        .interfaces = riscv32_machine_interfaces,
    }, {
        .name = TYPE_WCH_V30X_APP,
        .parent = TYPE_WCH_APP,
        .class_init = wch_v30x_class_init,
        .interfaces = riscv32_machine_interfaces,
    },
};

DEFINE_TYPES(wch_types)
