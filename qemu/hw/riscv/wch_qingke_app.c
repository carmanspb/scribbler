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
    uint32_t uart_status_pc[16];
    unsigned uart_status_pc_count;
    QEMUTimer *uart_idle_timer;
    bool uart_status_seen, uart_idle_enabled;
    hwaddr uart_base;
    unsigned uart_irq;
    bool v4;
    int strap_level;
    int pll_variant;
    MemoryRegion uid_mmio, factory_word_mmio;
    uint32_t factory_word;
    bool factory_word_supplied;
    uint8_t virtual_uid[12];
    bool uid_supplied;
    unsigned flash_kib;
    bool flash_blank_wch;
    uint32_t flash_ctrl, flash_status, flash_addr;
    unsigned flash_key_stage[2];
    uint64_t app_end;
    MemoryRegion pll_option_mmio, dma_mmio, v30_gpio_mmio[5];
    uint16_t gpio_inputs[5];
    unsigned gpio_input_mask;
    struct WCHV30GPIO {
        WCHAppState *soc;
        unsigned port;
        uint32_t config[2];
        uint16_t output;
    } v30_gpio[5];
    MemoryRegion adc_mmio[2], v30_tim1_mmio;
    uint16_t v30_tim1[0x54 / 4];
    QEMUTimer *v30_tim1_timer;
    uint16_t tim1_arr, tim1_psc, tim1_compare[4], tim1_count, tim1_next;
    bool tim1_down, tim1_started;
    int64_t tim1_anchor, tim1_deadline;
    MemoryRegion v30_spi1_mmio, v30_afio_mmio, v30_exti_mmio, v30_gp_mmio[3], iwdg_mmio, wwdg_mmio;
    QEMUTimer *iwdg_timer, *wwdg_timer;
    uint8_t wwdg_counter;
    uint16_t wwdg_config;
    bool wwdg_running, wwdg_ewif;
    int64_t wwdg_anchor;
    uint16_t iwdg_reload, iwdg_prescale;
    bool iwdg_unlocked, iwdg_running;
    struct WCHGPTimer {
        WCHAppState *soc;
        QEMUTimer *timer;
        unsigned id;
        uint32_t regs[0x54 / 4], active_arr, count;
        uint16_t active_psc;
        int64_t anchor, deadline;
    } gp[3];
    uint32_t v30_afio[8], v30_exti[6];
    uint16_t v30_spi1[0x28 / 4];
    QEMUTimer *spi1_timer;
    uint8_t spi1_pending_rx;
    int encoder_angle;
    uint8_t encoder_status, encoder_regs[4], encoder_pos;
    uint16_t encoder_addr;
    uint8_t encoder_cmd, encoder_config[0x12];
    unsigned encoder_extra_count;
    struct { uint16_t address; uint8_t value; } encoder_extra[32];
    bool encoder_cs;
    uint16_t adc_inputs[18];
    uint32_t adc_input_mask;
    uint64_t v30_stk_cnt, v30_stk_cmp;
    int64_t v30_stk_deadline;
    bool v30_stk_matched;
    struct WCHADC {
        WCHAppState *soc;
        uint32_t regs[0x58 / 4];
        bool calibrated;
        bool converting, injected_valid;
        uint16_t injected[4];
        unsigned sequence_length;
        QEMUTimer *timer;
    } adc[2];
    bool ideal_adc_calibration;
    uint32_t dma_flags;
    struct WCHDMA {
        uint32_t config, count, peripheral, memory, initial_count, transferred;
    } dma[7];
    uint32_t rcc[12], afio[2], flash_actlr;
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
static void wch_uart_check_irq(WCHAppState *s);
static uint32_t v30_pclk2(WCHAppState *s);
static void v30_adc_irq(WCHAppState *s);
static void v30_tim1_irq(WCHAppState *s);
static void v30_gp_irq(struct WCHGPTimer *t);
static void v003_tim2_reset(WCHAppState *s);
static void v003_tim2_clock_gate(WCHAppState *s, uint32_t value);

static uint64_t v003_rcc_read(void *opaque, hwaddr offset, unsigned size)
{
    WCHAppState *s = opaque;

    if (offset == 0x20 || offset >= 0x28) {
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
            wch_uart_check_irq(s);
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
#define USART_IDLE (1u << 4)
#define USART_RXNE (1u << 5)
#define USART_TC (1u << 6)
#define USART_TXE (1u << 7)
#define USART_RE (1u << 2)
#define USART_TE (1u << 3)
#define USART_UE (1u << 13)

/* CH32F/V20x_V30x_V31x RM ch.11: USART3 TX/RX map to DMA1
 * channels 2/3. The experimental USART transfer is byte-functional,
 * not a wire timing or DMA bus-contention model. */
#define DMA_EN 1u
#define DMA_DIR (1u << 4)
#define DMA_CIRC (1u << 5)
#define DMA_MINC (1u << 7)
#define USART_DMAR (1u << 6)
#define USART_DMAT (1u << 7)

static void wch_dma_irq(WCHAppState *s, unsigned ch)
{
    CPURISCVState *env = &s->cpus.harts[0].env;
    unsigned irq = 27 + ch;
    unsigned shift = ch * 4;
    uint32_t mask = 1u << (irq % 32);

    if ((s->dma_flags >> shift) & s->dma[ch].config & 0xe) {
        env->wch_pfic_level[irq / 32] |= mask;
    } else {
        env->wch_pfic_level[irq / 32] &= ~mask;
    }
    wch_pfic_update(env);
}

static void wch_dma_advance(WCHAppState *s, unsigned ch)
{
    struct WCHDMA *d = &s->dma[ch];
    unsigned shift = ch * 4;

    ++d->transferred;
    --d->count;
    if (d->count == d->initial_count / 2) {
        s->dma_flags |= 5u << shift;
    }
    if (!d->count) {
        s->dma_flags |= 3u << shift;
        if (d->config & DMA_CIRC) {
            d->count = d->initial_count;
            d->transferred = 0;
        }
    }
    wch_dma_irq(s, ch);
}

static uint8_t *wch_dma_byte(WCHAppState *s, unsigned ch)
{
    struct WCHDMA *d = &s->dma[ch];
    uint64_t address = (uint64_t)d->memory +
        ((d->config & DMA_MINC) ? d->transferred : 0);

    /* Only the explicitly implemented byte-width USART3 transfer
     * into actual mapped SRAM is supported; no synthetic data. */
    if ((d->config & 0x4f40) || d->peripheral != s->uart_base + 4 ||
        address < 0x20000000 ||
        address - 0x20000000 >= memory_region_size(&s->ram)) {
        error_report("wch-app: unsupported DMA1 channel %u transfer"
                     " cfg=0x%x count=%u peripheral=0x%x memory=0x%x",
                     ch + 1, d->config, d->count, d->peripheral, d->memory);
        exit(EXIT_FAILURE);
    }
    return (uint8_t *)memory_region_get_ram_ptr(&s->ram) +
        address - 0x20000000;
}

static void wch_dma_tx(WCHAppState *s)
{
    struct WCHDMA *d = &s->dma[1];

    if (!s->v4 || !(s->usart[5] & USART_DMAT) ||
        (s->usart[3] & (USART_UE | USART_TE)) != (USART_UE | USART_TE) ||
        !(d->config & DMA_EN) || !d->count) {
        return;
    }
    if (!(d->config & DMA_DIR) || (d->config & DMA_CIRC)) {
        error_report("wch-app: unsupported USART3 TX DMA direction/circular");
        exit(EXIT_FAILURE);
    }
    while (d->count) {
        uint8_t *byte = wch_dma_byte(s, 1);

        if (qemu_chr_fe_write_all(&s->uart_chr, byte, 1) != 1) {
            error_report("wch-app: USART3 DMA character write failed");
            exit(EXIT_FAILURE);
        }
        wch_dma_advance(s, 1);
    }
    s->usart[0] |= USART_TC | USART_TXE;
}

static uint64_t wch_dma_read(void *opaque, hwaddr offset, unsigned size)
{
    WCHAppState *s = opaque;
    unsigned ch, reg;

    if (!offset) {
        return s->dma_flags;
    }
    if (offset == 4) {
        return 0;
    }
    ch = (offset - 8) / 0x14;
    reg = (offset - 8) % 0x14;
    if (ch >= ARRAY_SIZE(s->dma)) {
        return missing_read(opaque, 0x20000 + offset, size);
    }
    switch (reg) {
    case 0: return s->dma[ch].config;
    case 4: return s->dma[ch].count;
    case 8: return s->dma[ch].peripheral;
    case 12: return s->dma[ch].memory;
    default: return missing_read(opaque, 0x20000 + offset, size);
    }
}

static void wch_dma_write(void *opaque, hwaddr offset, uint64_t value,
                          unsigned size)
{
    WCHAppState *s = opaque;
    unsigned ch, reg;
    struct WCHDMA *d;

    if (offset == 4) {
        for (ch = 0; ch < ARRAY_SIZE(s->dma); ++ch) {
            unsigned shift = ch * 4;
            uint32_t clear = (value >> shift) & 0xf;

            s->dma_flags &= ~((clear & 1 ? 0xf : clear) << shift);
            if (!(s->dma_flags & (0xeu << shift))) {
                s->dma_flags &= ~(1u << shift);
            }
            wch_dma_irq(s, ch);
        }
        return;
    }
    ch = (offset - 8) / 0x14;
    reg = (offset - 8) % 0x14;
    if (offset < 8 || ch >= ARRAY_SIZE(s->dma)) {
        missing_write(opaque, 0x20000 + offset, value, size);
    }
    d = &s->dma[ch];
    if (reg == 0) {
        bool was_enabled = d->config & DMA_EN;

        if ((value & DMA_EN) && ch != 1 && ch != 2) {
            missing_write(opaque, 0x20000 + offset, value, size);
        }
        if (was_enabled) {
            /* Configuration is write-protected while channel enabled. */
            d->config = (d->config & ~DMA_EN) | (value & DMA_EN);
        } else {
            d->config = value & 0x7fff;
        }
        if (!was_enabled && (d->config & DMA_EN)) {
            d->initial_count = d->count;
            d->transferred = 0;
        }
    } else if (!(d->config & DMA_EN)) {
        switch (reg) {
        case 4: d->count = value & 0xffff; break;
        case 8: d->peripheral = value; break;
        case 12: d->memory = value; break;
        default: missing_write(opaque, 0x20000 + offset, value, size);
        }
    }
    wch_dma_tx(s);
    wch_dma_irq(s, ch);
    wch_uart_check_irq(s);
}

static const MemoryRegionOps wch_dma_ops = {
    .read = wch_dma_read,
    .write = wch_dma_write,
    .endianness = DEVICE_LITTLE_ENDIAN,
    .valid = { .min_access_size = 4, .max_access_size = 4 },
};

static void wch_uart_check_irq(WCHAppState *s)
{
    CPURISCVState *env = &s->cpus.harts[0].env;
    unsigned bank = s->uart_irq / 32;
    uint32_t mask = 1u << (s->uart_irq % 32);

    /* V003 USART1 IRQ32; V30x USART3 IRQ55. The basic USART register
     * flag and corresponding enable positions match both family manuals.
     */
    if ((s->usart[3] & USART_UE) &&
        (s->usart[0] & s->usart[3] & (USART_IDLE | USART_RXNE | USART_TC | USART_TXE))) {
        env->wch_pfic_level[bank] |= mask;
    } else {
        env->wch_pfic_level[bank] &= ~mask;
    }
    wch_pfic_update(env);
}

static int wch_uart_can_rx(void *opaque)
{
    WCHAppState *s = opaque;

    return ((s->usart[3] & (USART_UE | USART_RE)) == (USART_UE | USART_RE)) &&
           !(s->usart[0] & USART_RXNE);
}

/* RM §19 USART_STATR: IDLE is set once after received data and
 * one idle frame. Status-read then data-read clears it; DMA receiver
 * remains a genuine guest SRAM transfer. No artificial protocol reply. */
static void v30_uart_idle(void *opaque)
{
    WCHAppState *s = opaque;
    if ((s->usart[3] & (USART_UE | USART_RE)) == (USART_UE | USART_RE)) {
        s->usart[0] |= USART_IDLE;
        s->uart_status_seen = false;
        wch_uart_check_irq(s);
    }
}

static void v30_uart_idle_arm(WCHAppState *s)
{
    static const unsigned shifts[8] = {0,0,0,0,1,2,3,4};
    static const unsigned stop_halfbits[4] = {2,1,4,3};
    unsigned apb1 = (s->rcc[1] >> 8) & 7, apb2 = (s->rcc[1] >> 11) & 7;
    uint32_t pclk1 = (v30_pclk2(s) << shifts[apb2]) >> shifts[apb1];
    unsigned frame_bits_x2 = 2 * (1 + ((s->usart[3] & (1u << 12)) ? 9 : 8)) +
                            stop_halfbits[(s->usart[4] >> 12) & 3];
    if ((s->usart[3] & ((1u << 12) | (1u << 10))) || !s->usart[2]) {
        error_report("wch-app: USART3 RX requires configured 8-bit no-parity baud");
        exit(EXIT_FAILURE);
    }
    timer_mod_ns(s->uart_idle_timer, qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL) +
                 muldiv64(frame_bits_x2 * s->usart[2], 500000000, pclk1) + 1);
}

static void wch_uart_rx(void *opaque, const uint8_t *buffer, int size)
{
    WCHAppState *s = opaque;

    if (size != 1 || !wch_uart_can_rx(s)) {
        error_report("wch-app: USART RX overrun not implemented");
        exit(EXIT_FAILURE);
    }
    if (s->v4 && s->uart_idle_enabled) {
        s->uart_rx = buffer[0];
        v30_uart_idle_arm(s);
    }
    if (s->v4 && (s->usart[5] & USART_DMAR) &&
        (s->dma[2].config & DMA_EN) && s->dma[2].count) {
        if (s->dma[2].config & DMA_DIR) {
            error_report("wch-app: invalid USART3 RX DMA direction");
            exit(EXIT_FAILURE);
        }
        uint8_t *destination = wch_dma_byte(s, 2);

        *destination = buffer[0];
        memory_region_set_dirty(&s->ram,
            destination - (uint8_t *)memory_region_get_ram_ptr(&s->ram), 1);
        wch_dma_advance(s, 2);
        return;
    }
    s->uart_rx = buffer[0];
    s->usart[0] |= USART_RXNE;
    wch_uart_check_irq(s);
}

static uint64_t wch_uart_read(void *opaque, hwaddr offset, unsigned size)
{
    WCHAppState *s = opaque;
    unsigned index = offset / 4;

    if ((offset & 3) || index >= ARRAY_SIZE(s->usart)) {
        return missing_read(opaque, s->uart_base - 0x40000000 + offset, size);
    }
    if (index == 0 && s->v4 && s->uart_idle_enabled) {
        s->uart_status_seen = !!(s->usart[0] & USART_IDLE);
        uint32_t pc = s->cpus.harts[0].env.pc;
        bool seen = false;
        for (unsigned i = 0; i < s->uart_status_pc_count; ++i) {
            seen |= s->uart_status_pc[i] == pc;
        }
        if (!seen && s->uart_status_pc_count < ARRAY_SIZE(s->uart_status_pc)) {
            s->uart_status_pc[s->uart_status_pc_count++] = pc;
            error_report("wch-app: virtual USART3 status read PC=%x maskarg=%x STATR=%x",
                         pc, (unsigned)s->cpus.harts[0].env.gpr[11], s->usart[0]);
        }
    }
    if (index == 1) {
        uint16_t value = s->uart_rx;

        s->usart[0] &= ~USART_RXNE;
        if (s->v4 && s->uart_status_seen) {
            s->usart[0] &= ~USART_IDLE;
            s->uart_status_seen = false;
        }
        qemu_chr_fe_accept_input(&s->uart_chr);
        wch_uart_check_irq(s);
        return value;
    }
    return s->usart[index];
}

static void wch_uart_write(void *opaque, hwaddr offset, uint64_t value,
                            unsigned size)
{
    WCHAppState *s = opaque;
    unsigned index = offset / 4;

    if ((offset & 3) || index >= ARRAY_SIZE(s->usart)) {
        missing_write(opaque, s->uart_base - 0x40000000 + offset, value, size);
    }
    if (s->uart_idle_timer && timer_pending(s->uart_idle_timer) &&
        ((index == 2 && value != s->usart[2]) ||
         (index == 3 && ((value ^ s->usart[3]) & 0x1400) &&
          (value & (USART_UE | USART_RE)) == (USART_UE | USART_RE)) ||
         (index == 4 && ((value ^ s->usart[4]) & 0x3000)))) {
        error_report("wch-app: changing USART3 frame format during RX idle interval unsupported");
        exit(EXIT_FAILURE);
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
                error_report("wch-app: 9-bit/unconnected USART TX unsupported");
                exit(EXIT_FAILURE);
            }
            if (qemu_chr_fe_write_all(&s->uart_chr, &byte, 1) != 1) {
                error_report("wch-app: USART character transport write failed");
                exit(EXIT_FAILURE);
            }
            s->usart[0] |= USART_TC | USART_TXE;
        }
        break;
    case 3:
        s->usart[index] = value & 0x3fff;
        if (s->uart_idle_timer &&
            (value & (USART_UE | USART_RE)) != (USART_UE | USART_RE)) {
            timer_del(s->uart_idle_timer);
        }
        qemu_chr_fe_accept_input(&s->uart_chr);
        break;
    case 4:
    case 5:
        /* Only V30x USART3 DMA is modeled; no synchronous/flow control. */
        if ((index == 4 && (value & (1u << 11))) ||
            (index == 5 && (value & (s->v4 ? 0x300 : 0x3c0)))) {
            missing_write(opaque, s->uart_base - 0x40000000 + offset, value, size);
        }
        s->usart[index] = value;
        break;
    default:
        s->usart[index] = value;
        break;
    }
    wch_dma_tx(s);
    wch_uart_check_irq(s);
}

static const MemoryRegionOps wch_uart_ops = {
    .read = wch_uart_read,
    .write = wch_uart_write,
    .endianness = DEVICE_LITTLE_ENDIAN,
    .valid = { .min_access_size = 2, .max_access_size = 4 },
};

/* WCH V2 manual section 3.1: interrupt enable/pending are read-only
 * through status banks, and W1S/W1C through independent control banks.
 */
static uint64_t wch_pfic_read(void *opaque, hwaddr offset, unsigned size)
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

static void wch_pfic_write(void *opaque, hwaddr offset, uint64_t value,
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
                (value >> (8 * i)) & (s->v4 ? 0xe0 : 0xc0);
        }
    } else {
        missing_core_write(opaque, offset, value, size);
    }
    wch_pfic_update(env);
}

static const MemoryRegionOps wch_pfic_ops = {
    .read = wch_pfic_read,
    .write = wch_pfic_write,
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
    wch_pfic_update(env);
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
    wch_pfic_update(env);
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

static void wch_uart_and_pfic(WCHAppState *s, MemoryRegion *sysmem)
{
    s->uart_base = s->v4 ? 0x40004800 : 0x40013800;
    if (s->v4) {
        s->uart_idle_timer = timer_new_ns(QEMU_CLOCK_VIRTUAL, v30_uart_idle, s);
    }
    s->uart_irq = s->v4 ? 55 : 32;
    memory_region_init_io(&s->usart_mmio, OBJECT(s), &wch_uart_ops, s,
                          "wch.usart", 0x1c);
    memory_region_add_subregion_overlap(sysmem, s->uart_base, &s->usart_mmio, 1);
    memory_region_init_io(&s->pfic_mmio, OBJECT(s), &wch_pfic_ops, s,
                          "wch.pfic", 0x1000);
    memory_region_add_subregion_overlap(sysmem, 0xe000e000, &s->pfic_mmio, 1);
    qemu_chr_fe_init(&s->uart_chr, serial_hd(0), &error_fatal);
    qemu_chr_fe_set_handlers(&s->uart_chr, wch_uart_can_rx, wch_uart_rx,
                             NULL, NULL, s, NULL, true);
}

static void wch_v003_peripherals(WCHAppState *s, MemoryRegion *sysmem)
{
    static const hwaddr ports[] = {0x40010800, 0x40011000, 0x40011400};

    memory_region_init_io(&s->rcc_mmio, OBJECT(s), &v003_rcc_ops, s,
                          "wch.rcc", 0x28);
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
    wch_uart_and_pfic(s, sysmem);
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

/*
 * V30x-family RCC subset (CH32FV2x_V3x RM chapter 3).
 * The initial trace uses HSI, HSE, primary PLL and clock selection.
 * Like V003, clocks are idealized, not an electrical/timing model.
 * Model only the D8-class common fields: PLL2/3 and RTC remain
 * explicit unsupported operations. ADC and TIM1 reset are modeled.
 */
static void v30_adc_reset(struct WCHADC *adc)
{
    memset(adc->regs, 0, sizeof(adc->regs));
    adc->regs[0x24 / 4] = 0xfff;
    adc->calibrated = false;
    adc->converting = adc->injected_valid = false;
    if (adc->timer) {
        timer_del(adc->timer);
    }
}

static void v30_tim1_reset(WCHAppState *s)
{
    memset(s->v30_tim1, 0, sizeof(s->v30_tim1));
    s->v30_tim1[0x2c / 4] = s->tim1_arr = 0xffff;
    s->tim1_psc = s->tim1_count = s->tim1_next = 0;
    memset(s->tim1_compare, 0, sizeof(s->tim1_compare));
    s->tim1_down = s->tim1_started = false;
    s->tim1_anchor = qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL);
    s->tim1_deadline = 0;
    if (s->v30_tim1_timer) {
        timer_del(s->v30_tim1_timer);
    }
}

static void v30_spi1_reset(WCHAppState *s)
{
    memset(s->v30_spi1, 0, sizeof(s->v30_spi1));
    s->v30_spi1[2] = 2; /* TXE */
    s->v30_spi1[4] = 7; /* CRC polynomial */
    if (s->spi1_timer) {
        timer_del(s->spi1_timer);
    }
    s->encoder_cs = false;
    s->encoder_pos = s->encoder_addr = 0;
    s->encoder_cmd = 0;
}

static void v30_gp_reset(struct WCHGPTimer *t)
{
    memset(t->regs, 0, sizeof(t->regs));
    t->active_arr = t->regs[11] = 0xffff;
    t->count = 0;
    t->active_psc = 0;
    t->anchor = qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL);
    if (t->timer) {
        timer_del(t->timer);
    }
}

static uint64_t v30x_rcc_read(void *opaque, hwaddr offset, unsigned size)
{
    WCHAppState *s = opaque;

    if (offset >= sizeof(s->rcc) || (offset & 3)) {
        return missing_read(opaque, 0x21000 + offset, size);
    }
    return s->rcc[offset / 4];
}

static bool v30_clock_events_active(WCHAppState *s)
{
    return (s->stk_ctl & 1) || (s->v30_tim1[0] & 1) ||
           (s->gp[0].regs[0] & 1) || (s->gp[1].regs[0] & 1) ||
           (s->gp[2].regs[0] & 1) || s->adc[0].converting ||
           s->adc[1].converting || s->wwdg_running ||
           timer_pending(s->spi1_timer) || timer_pending(s->uart_idle_timer);
}

static void v30_reject_active_clock_change(WCHAppState *s, hwaddr offset,
                                           uint32_t value)
{
    uint32_t old = s->rcc[offset / 4], cleared = old & ~value;
    bool unsupported = false;
    switch (offset) {
    case 0:
        unsupported = ((old ^ value) & 0x01010001) &&
                      v30_clock_events_active(s);
        break;
    case 4:
        unsupported = ((old ^ value) & 0x003ffff3) &&
                      v30_clock_events_active(s);
        break;
    case 0x14:
        unsupported = (cleared & 1) &&
                      ((s->dma[1].config | s->dma[2].config) & DMA_EN);
        break;
    case 0x18:
        unsupported = ((cleared & (1u << 9)) && s->adc[0].converting) ||
                      ((cleared & (1u << 10)) && s->adc[1].converting) ||
                      ((cleared & (1u << 11)) && (s->v30_tim1[0] & 1)) ||
                      ((cleared & (1u << 12)) && timer_pending(s->spi1_timer));
        break;
    case 0x1c:
        for (unsigned i = 0; i < ARRAY_SIZE(s->gp); ++i) {
            unsupported |= (cleared & (1u << i)) && (s->gp[i].regs[0] & 1);
        }
        unsupported |= ((cleared & (1u << 11)) && s->wwdg_running) ||
                       ((cleared & (1u << 18)) && (s->usart[3] & USART_UE));
        break;
    }
    if (unsupported) {
        error_report("wch-app: dynamic active V30x clock change unsupported"
                     " RCC offset=0x%" HWADDR_PRIx, offset);
        exit(EXIT_FAILURE);
    }
}

static void v30x_rcc_write(void *opaque, hwaddr offset, uint64_t value,
                           unsigned size)
{
    WCHAppState *s = opaque;
    uint32_t *rcc = s->rcc;
    uint32_t source;

    if (offset == 0 || offset == 4 || offset == 0x14 ||
        offset == 0x18 || offset == 0x1c) {
        v30_reject_active_clock_change(s, offset, value);
    }
    switch (offset) {
    case 0:
        if (value & 0x14000000) {
            missing_write(opaque, 0x21000 + offset, value, size);
        }
        rcc[0] = (rcc[0] & 0xff00) | (value & 0x010d00f9);
        if (rcc[0] & 1) {
            rcc[0] |= 2;
        }
        if (rcc[0] & (1 << 16)) {
            rcc[0] |= 1 << 17;
        }
        if ((rcc[0] & (1 << 24)) &&
            (rcc[0] & ((rcc[1] & (1 << 16)) ? (1 << 17) : 2))) {
            rcc[0] |= 1 << 25;
        }
        break;
    case 4:
        rcc[1] = (rcc[1] & 0xc) | (value & 0x0ffffff3);
        source = rcc[1] & 3;
        if (source < 3 &&
            (rcc[0] & (1u << (source == 0 ? 1 : source == 1 ? 17 : 25)))) {
            rcc[1] = (rcc[1] & ~0xc) | (source << 2);
        }
        break;
    case 8:
        if (value & 0x7f00) {
            missing_write(opaque, 0x21000 + offset, value, size);
        }
        rcc[2] &= ~((value >> 16) & 0xff);
        break;
    case 0xc:
        if (value & 1) {
            memset(s->v30_afio, 0, sizeof(s->v30_afio));
        }
        for (int i = 0; i < ARRAY_SIZE(s->adc); ++i) {
            if (value & (1u << (9 + i))) {
                v30_adc_reset(&s->adc[i]);
            }
        }
        v30_adc_irq(s);
        if (value & (1u << 11)) {
            v30_tim1_reset(s);
            v30_tim1_irq(s);
        }
        if (value & (1u << 12)) {
            v30_spi1_reset(s);
        }
        rcc[offset / 4] = value;
        break;
    case 0x10:
        if (value & (1u << 18)) {
            memset(s->usart, 0, sizeof(s->usart));
            s->usart[0] = USART_TC | USART_TXE;
            s->uart_rx = 0;
            s->uart_status_seen = false;
            timer_del(s->uart_idle_timer);
            wch_uart_check_irq(s);
        }
        if ((value & (1u << 11)) && s->wwdg_running) {
            error_report("wch-app: resetting active V30x WWDG unsupported");
            exit(EXIT_FAILURE);
        }
        for (int i = 0; i < ARRAY_SIZE(s->gp); ++i) {
            if (value & (1u << i)) {
                v30_gp_reset(&s->gp[i]);
                v30_gp_irq(&s->gp[i]);
            }
        }
        rcc[offset / 4] = value;
        break;
    case 0x14:
    case 0x18:
    case 0x1c:
    case 0x28:
        rcc[offset / 4] = value;
        break;
    case 0x2c:
        /* Configuration 2 varies across V30x variants. Only the
         * stock startup's reset value is accepted until identified.
         */
        if (value) {
            missing_write(opaque, 0x21000 + offset, value, size);
        }
        break;
    default:
        missing_write(opaque, 0x21000 + offset, value, size);
    }
}

static const MemoryRegionOps v30x_rcc_ops = {
    .read = v30x_rcc_read,
    .write = v30x_rcc_write,
    .endianness = DEVICE_LITTLE_ENDIAN,
    .valid = { .min_access_size = 4, .max_access_size = 4 },
};

static void wch_v30x_reset(void *opaque)
{
    WCHAppState *s = opaque;

    memset(s->rcc, 0, sizeof(s->rcc));
    s->rcc[0] = 0x83;
    s->rcc[5] = 0x14;
    s->rcc[9] = 0x0c000000;
    memset(s->usart, 0, sizeof(s->usart));
    s->usart[0] = USART_TC | USART_TXE;
    s->uart_rx = 0;
    s->uart_status_seen = false;
    if (s->uart_idle_timer) {
        timer_del(s->uart_idle_timer);
    }
    memset(s->dma, 0, sizeof(s->dma));
    s->dma_flags = 0;
    for (int i = 0; i < ARRAY_SIZE(s->adc); ++i) {
        v30_adc_reset(&s->adc[i]);
    }
    v30_tim1_reset(s);
    v30_spi1_reset(s);
    s->flash_ctrl = 0x8080;
    s->flash_status = s->flash_addr = 0;
    memset(s->flash_key_stage, 0, sizeof(s->flash_key_stage));
    s->stk_ctl = s->stk_sr = 0;
    s->v30_stk_cnt = s->v30_stk_cmp = 0;
    s->v30_stk_matched = false;
    s->stk_anchor = qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL);
    timer_del(s->systick_timer);
    s->iwdg_reload = 0xfff;
    s->iwdg_prescale = 0;
    s->iwdg_unlocked = s->iwdg_running = false;
    timer_del(s->iwdg_timer);
    s->wwdg_counter = 0x7f;
    s->wwdg_config = 0x7f;
    s->wwdg_running = s->wwdg_ewif = false;
    timer_del(s->wwdg_timer);
    for (int i = 0; i < ARRAY_SIZE(s->gp); ++i) {
        v30_gp_reset(&s->gp[i]);
    }
    memset(s->v30_afio, 0, sizeof(s->v30_afio));
    memset(s->v30_exti, 0, sizeof(s->v30_exti));
    for (int i = 0; i < ARRAY_SIZE(s->v30_gpio); ++i) {
        s->v30_gpio[i].config[0] = s->v30_gpio[i].config[1] = 0x44444444;
        s->v30_gpio[i].output = 0;
    }
}

/*
 * WCH's open CH32V30x RCC_GetClocksFreq implementation distinguishes
 * CH32V307 multiplier decoding from other V30x using system flash
 * word 0x1FFFF70C bit14. Stock motor code makes the same access.
 * The package does not identify the fitted SKU: make the requested
 * experimental variant explicit and expose only the tested bit.
 */
static uint64_t v30x_pll_option_read(void *opaque, hwaddr offset, unsigned size)
{
    WCHAppState *s = opaque;

    if (s->pll_variant < 0) {
        error_report("wch-app: select pll-variant=other or v307; SKU unknown");
        exit(EXIT_FAILURE);
    }
    return s->pll_variant ? 1u << 14 : 0;
}

static void v30x_pll_option_write(void *opaque, hwaddr offset, uint64_t value,
                                  unsigned size)
{
    error_report("wch-app: system flash PLL option is read-only");
    exit(EXIT_FAILURE);
}

static const MemoryRegionOps v30x_pll_option_ops = {
    .read = v30x_pll_option_read,
    .write = v30x_pll_option_write,
    .endianness = DEVICE_LITTLE_ENDIAN,
    .valid = { .min_access_size = 4, .max_access_size = 4 },
};

/* V30x RM ch.32: ordinary and fast unlock, standard page erase
 * and halfword programming in volatile emulated data pages only.
 * The supplied firmware file and executable range are never modified.
 */
static uint8_t *v30_flash_data(WCHAppState *s, uint32_t addr, unsigned size)
{
    uint32_t offset = addr >= 0x08000000 ? addr - 0x08000000 : addr;
    if (offset < s->app_end || offset + (uint64_t)size >
        memory_region_size(&s->flash)) {
        error_report("wch-app: flash operation outside disposable data pages"
                     " address=0x%x size=%u", addr, size);
        exit(EXIT_FAILURE);
    }
    return (uint8_t *)memory_region_get_ram_ptr(&s->flash) + offset;
}

static void v30_flash_key(WCHAppState *s, unsigned which, uint64_t value)
{
    uint32_t lock = which ? 0x8000 : 0x80;

    if (!(s->flash_ctrl & lock)) {
        return;
    }
    if (!s->flash_key_stage[which] && value == 0x45670123) {
        s->flash_key_stage[which] = 1;
    } else if (s->flash_key_stage[which] == 1 && value == 0xcdef89ab) {
        s->flash_ctrl &= ~lock;
        s->flash_key_stage[which] = 0;
    } else {
        error_report("wch-app: unsupported/invalid flash unlock sequence");
        exit(EXIT_FAILURE);
    }
}

static uint64_t v30x_flash_ctl_read(void *opaque, hwaddr offset,
                                    unsigned size)
{
    WCHAppState *s = opaque;
    switch (offset) {
    case 0xc: return s->flash_status;
    case 0x10: return s->flash_ctrl;
    case 0x14: return s->flash_addr;
    default: return missing_read(s, 0x22000 + offset, size);
    }
}

static void v30x_flash_ctl_write(void *opaque, hwaddr offset, uint64_t value,
                                 unsigned size)
{
    WCHAppState *s = opaque;

    switch (offset) {
    case 4: v30_flash_key(s, 0, value); return;
    case 0x24: v30_flash_key(s, 1, value); return;
    case 0xc: s->flash_status &= ~(value & 0x34); return;
    case 0x14: s->flash_addr = value; return;
    case 0x10:
        if (s->flash_ctrl & 0x80) {
            /* Normal lock protects mode changes. */
            if (value & ~0x03408080) {
                missing_write(s, 0x22000 + offset, value, size);
            }
            return;
        }
        /* LOCK and FLOCK set again only through writing one. Erase/program
         * outside explicitly supported configuration operations fails. */
        s->flash_ctrl = (s->flash_ctrl & 0x8080) | (value & ~0x40u);
        if (value & 0x40) {
            unsigned page;
            uint8_t *data;
            if (value & 0x20000 && !(s->flash_ctrl & 0x8000)) {
                page = 256;
            } else if (value & 2) {
                page = 1024;
            } else {
                error_report("wch-app: unsupported flash erase request"
                             " CTLR=0x%" PRIx64 " ADDR=0x%x", value,
                             s->flash_addr);
                exit(EXIT_FAILURE);
            }
            if (s->flash_addr & (page - 1)) {
                error_report("wch-app: unaligned virtual flash erase");
                exit(EXIT_FAILURE);
            }
            data = v30_flash_data(s, s->flash_addr, page);
            for (unsigned i = 0; i < page; i += 2) {
                data[i] = 0x39;
                data[i + 1] = 0xe3;
            }
            s->flash_status |= 0x20; /* EOP */
        }
        if (value & (1u << 21)) {
            error_report("wch-app: fast-page programming needs write buffer");
            exit(EXIT_FAILURE);
        }
        return;
    default:
        missing_write(s, 0x22000 + offset, value, size);
    }
}

static uint64_t v30_flash_read(void *opaque, hwaddr offset, unsigned size)
{
    WCHAppState *s = opaque;
    uint8_t *p = memory_region_get_ram_ptr(&s->flash);
    uint64_t value = 0;
    for (unsigned i = 0; i < size; ++i) {
        value |= (uint64_t)p[offset + i] << (8 * i);
    }
    return value;
}

static void v30_flash_write(void *opaque, hwaddr offset, uint64_t value,
                            unsigned size)
{
    WCHAppState *s = opaque;
    uint8_t *data = v30_flash_data(s, offset, size);
    if ((s->flash_ctrl & 0x80) || !(s->flash_ctrl & 1) ||
        size != 2 || (offset & 1)) {
        error_report("wch-app: unsupported virtual flash write"
                     " offset=0x%" HWADDR_PRIx " CTLR=0x%x size=%u",
                     offset, s->flash_ctrl, size);
        exit(EXIT_FAILURE);
    }
    if (!((data[0] == 0x39 && data[1] == 0xe3) ||
          (data[0] == 0xff && data[1] == 0xff))) {
        error_report("wch-app: coding an unerased virtual flash cell");
        exit(EXIT_FAILURE);
    }
    data[0] = value;
    data[1] = value >> 8;
    s->flash_status |= 0x20;
}

static const MemoryRegionOps v30_flash_ops = {
    .read = v30_flash_read,
    .write = v30_flash_write,
    .endianness = DEVICE_LITTLE_ENDIAN,
    .valid = { .min_access_size = 1, .max_access_size = 4 },
    .impl = { .min_access_size = 1, .max_access_size = 4 },
};

static const MemoryRegionOps v30x_flash_ctl_ops = {
    .read = v30x_flash_ctl_read,
    .write = v30x_flash_ctl_write,
    .endianness = DEVICE_LITTLE_ENDIAN,
    .valid = { .min_access_size = 4, .max_access_size = 4 },
};

/* V30x RM ch.8: configuration/output registers are controller
 * state, independent of which motor PCB pins are fitted. Reading
 * input levels needs a board plant; do not invent those yet.
 */
static uint64_t v30_gpio_read(void *opaque, hwaddr offset, unsigned size)
{
    struct WCHV30GPIO *gpio = opaque;

    switch (offset) {
    case 0: return gpio->config[0];
    case 4: return gpio->config[1];
    case 8: {
        WCHAppState *s = gpio->soc;
        uint16_t inputs = s->gpio_inputs[gpio->port];

        if (!(s->gpio_input_mask & (1u << gpio->port))) {
            error_report("wch-app: virtual GPIO%c input word not supplied"
                         " guest PC=%x a1=%x config=%x/%x output=%x",
                         'A' + gpio->port, (unsigned)s->cpus.harts[0].env.pc,
                         (unsigned)s->cpus.harts[0].env.gpr[11],
                         gpio->config[0], gpio->config[1], gpio->output);
            exit(EXIT_FAILURE);
        }
        for (unsigned i = 0; i < 16; ++i) {
            unsigned mode = (gpio->config[i / 8] >> ((i % 8) * 4)) & 0xf;
            if ((mode & 3) && !(mode & 8)) {
                inputs = (inputs & ~(1u << i)) | (gpio->output & (1u << i));
            }
        }
        return inputs;
    }
    case 0xc: return gpio->output;
    default:
        error_report("wch-app: V30x GPIO read offset 0x%" HWADDR_PRIx
                     " requires a pin/lock model", offset);
        exit(EXIT_FAILURE);
    }
}

/* Explicit stationary MT6826S-compatible virtual encoder:
 * stock output PA4 selects SPI device. 15-bit ANGLE[14:0], status and
 * CRC register encoding follow MagnTek MT6826S Rev.1.1 §8.6.7.
 * Exact fitted PCB SKU and mechanical plant are not established. */
static uint8_t v30_encoder_crc(uint8_t crc, uint8_t data)
{
    crc ^= data;
    for (unsigned i = 0; i < 8; ++i) {
        crc = (crc << 1) ^ ((crc & 0x80) ? 7 : 0);
    }
    return crc;
}

static void v30_encoder_select(WCHAppState *s, bool selected)
{
    if (selected == s->encoder_cs) {
        return;
    }
    if (s->v30_spi1[2] & 0x80) {
        error_report("wch-app: SPI1 encoder CS changed during active shift");
        exit(EXIT_FAILURE);
    }
    if (selected) {
        s->encoder_pos = 0;
        s->encoder_addr = 0;
        s->encoder_cmd = 0;
        if (s->encoder_angle >= 0) {
            uint8_t crc = 0;
            s->encoder_regs[0] = s->encoder_angle >> 7;
            s->encoder_regs[1] = s->encoder_angle << 1;
            s->encoder_regs[2] = s->encoder_status;
            for (unsigned i = 0; i < 3; ++i) {
                crc = v30_encoder_crc(crc, s->encoder_regs[i]);
            }
            s->encoder_regs[3] = crc;
        }
    }
    s->encoder_cs = selected;
}

static void v30_gpio_write(void *opaque, hwaddr offset, uint64_t value,
                           unsigned size)
{
    struct WCHV30GPIO *gpio = opaque;

    switch (offset) {
    case 0: gpio->config[0] = value; break;
    case 4: gpio->config[1] = value; break;
    case 0xc: gpio->output = value; break;
    case 0x10: gpio->output = (gpio->output & ~(value >> 16)) | value; break;
    case 0x14: gpio->output &= ~value; break;
    default:
        error_report("wch-app: unsupported V30x GPIO write offset 0x%"
                     HWADDR_PRIx, offset);
        exit(EXIT_FAILURE);
    }
    if (gpio->port == 0) {
        v30_encoder_select(gpio->soc, !(gpio->output & (1u << 4)));
    }
}

static const MemoryRegionOps v30_gpio_ops = {
    .read = v30_gpio_read,
    .write = v30_gpio_write,
    .endianness = DEVICE_LITTLE_ENDIAN,
    .valid = { .min_access_size = 4, .max_access_size = 4 },
};

/* Clock tree subset from the WCH SDK RCC_GetClocksFreq and RM ch.3.
 * The 8 MHz HSE is the declared virtual oscillator, not PCB evidence.
 * Only the stock-observed primary HSE PLL path is accepted for events. */
static uint32_t v30_pclk2(WCHAppState *s)
{
    static const unsigned ahb_shift[16] = {0,0,0,0,0,0,0,0,1,2,3,4,6,7,8,9};
    static const unsigned apb_shift[8] = {0,0,0,0,1,2,3,4};
    uint32_t cfgr = s->rcc[1], hz = 8000000;
    unsigned mul = ((cfgr >> 18) & 15) + 2;
    unsigned variant = s->pll_variant;
    if ((cfgr & 0xc) != 8 || !(cfgr & (1u << 16)) ||
        s->pll_variant < 0) {
        error_report("wch-app: unsupported V30x event clock tree 0x%x", cfgr);
        exit(EXIT_FAILURE);
    }
    if (!variant && mul == 17) {
        mul = 18;
    } else if (variant) {
        if (mul == 2) {
            mul = 18;
        } else if (mul == 15) {
            hz /= 2;
            mul = 13;
        } else if (mul >= 16) {
            --mul;
        }
    }
    if (cfgr & (1u << 17)) {
        hz /= 2;
    }
    return (hz * mul) >> (ahb_shift[(cfgr >> 4) & 15] +
                          apb_shift[(cfgr >> 11) & 7]);
}

static void v30_irq(WCHAppState *s, unsigned irq, bool level)
{
    CPURISCVState *env = &s->cpus.harts[0].env;
    uint32_t mask = 1u << (irq % 32);

    if (level) {
        env->wch_pfic_level[irq / 32] |= mask;
    } else {
        env->wch_pfic_level[irq / 32] &= ~mask;
    }
    wch_pfic_update(env);
}

/* PFIC vector 34 (ADC1/2) shares the two peripheral interrupt sources. */
static void v30_adc_irq(WCHAppState *s)
{
    bool asserted = false;

    for (int i = 0; i < ARRAY_SIZE(s->adc); ++i) {
        uint32_t *r = s->adc[i].regs;

        asserted |= (r[0] & 4 && r[1] & 0x80) ||
                    (r[0] & 2 && r[1] & 0x20) ||
                    (r[0] & 1 && r[1] & 0x40);
    }
    v30_irq(s, 34, asserted);
}

static void v30_adc_injected_done(void *opaque)
{
    struct WCHADC *adc = opaque;
    uint32_t *regs = adc->regs;

    for (unsigned i = 0; i < adc->sequence_length; ++i) {
        regs[0x3c / 4 + i] = adc->injected[i];
    }
    adc->converting = false;
    adc->injected_valid = true;
    regs[0] |= 6; /* JEOC/EOC */
    v30_adc_irq(adc->soc);
}

/* Explicit static virtual ADC input codes, no motor physics and no
 * generated protocol data. Schedule conversion completion from the
 * configured sample time and ADC clock. Missing channel input fails. */
static void v30_adc_injected_start(struct WCHADC *adc)
{
    static const unsigned cycles_x2[8] = {3,15,27,57,83,111,143,479};
    WCHAppState *s = adc->soc;
    uint32_t *r = adc->regs, ctl = r[1], seq = r[0x38 / 4];
    unsigned n = ((seq >> 20) & 3) + 1;
    unsigned total = 0;
    uint32_t hz = v30_pclk2(s) / (2 * (1 + ((s->rcc[1] >> 14) & 3)));

    if (!(r[2] & 1) || adc->converting || ctl & 0x00c03e00 ||
        (n > 1 && !(ctl & 0x100)) || hz > 14000000 || r[0x54 / 4]) {
        error_report("wch-app: unsupported V30x injected ADC state "
                     "CTLR1=%x CTLR2=%x ISQR=%x", ctl, r[2], seq);
        exit(EXIT_FAILURE);
    }
    for (unsigned i = 0; i < n; ++i) {
        unsigned ch = (seq >> ((4 - n + i) * 5)) & 31;
        unsigned smp, val;

        if (ch >= ARRAY_SIZE(s->adc_inputs) ||
            !(s->adc_input_mask & (1u << ch))) {
            error_report("wch-app: missing explicit virtual ADC channel %u", ch);
            exit(EXIT_FAILURE);
        }
        smp = (r[ch < 10 ? 4 : 3] >> ((ch < 10 ? ch : ch - 10) * 3)) & 7;
        total += cycles_x2[smp] + 22;
        val = s->adc_inputs[ch] - (r[5 + i] & 0xfff);
        adc->injected[i] = r[2] & 0x800 ? val << 4 : val;
    }
    adc->sequence_length = n;
    adc->converting = true;
    r[0] |= 8; /* JSTRT */
    r[2] &= ~(1u << 21);
    timer_mod_ns(adc->timer, qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL) +
                 muldiv64(total, 500000000, hz) + 1);
}

static void v30_adc_tim1_trigger(WCHAppState *s, unsigned trigger)
{
    uint32_t *r = s->adc[0].regs;
    if ((r[2] & 0xf001) != (0x8001 | (trigger << 12))) {
        return;
    }
    if (((r[1] >> 16) & 15) != 5) {
        error_report("wch-app: unimplemented non-dual injected trigger");
        exit(EXIT_FAILURE);
    }
    v30_adc_injected_start(&s->adc[0]);
    v30_adc_injected_start(&s->adc[1]);
}

/* V30x RM §12.2.3 and §12.4.3: optional ideal internal calibration
 * assumes zero capacitor mismatch, independent of external analog pins.
 * Real conversion still requires a separately declared analog plant.
 */
static uint64_t v30_adc_read(void *opaque, hwaddr offset, unsigned size)
{
    struct WCHADC *device = opaque;
    uint32_t *adc = device->regs;

    if (offset <= 0x38 || offset == 0x54) {
        return adc[offset / 4];
    }
    /* RDATAR contains the self-calibration code after CAL completes,
     * not an external pin sample. */
    if (offset >= 0x3c && offset <= 0x48 && !(offset & 3) &&
        device->injected_valid) {
        return adc[offset / 4];
    }
    if (offset == 0x4c && device->calibrated) {
        return 0;
    }
    error_report("wch-app: V30x ADC sample read requires analog plant");
    exit(EXIT_FAILURE);
}

static void v30_adc_write(void *opaque, hwaddr offset, uint64_t value,
                          unsigned size)
{
    struct WCHADC *device = opaque;
    uint32_t *adc = device->regs;

    if (offset == 0) {
        adc[0] &= value;
        v30_adc_irq(device->soc);
    } else if (offset == 8) {
        bool injected_slave = device == &device->soc->adc[1] &&
            ((device->soc->adc[0].regs[1] >> 16) & 0xf) == 5;
        bool software_injected = device == &device->soc->adc[0] &&
            ((adc[1] >> 16) & 0xf) == 5 &&
            (value & 0x20f001) == 0x20f001 &&
            device->soc->adc_input_mask;

        /* RM §12.2.6: in dual injected simultaneous mode, ADC2's
         * conversion trigger comes from ADC1. A slave JSWSTART write
         * is register state only; it does not trigger a sample. */
        if (((value & 1) && ((value & (1u << 22)) ||
                            ((value & (1u << 21)) && !injected_slave &&
                             !software_injected))) ||
            ((adc[2] & value & 1) && value == adc[2] && !software_injected) ||
            ((value & 4) && (!device->soc->ideal_adc_calibration ||
                             !(adc[2] & value & 1)))) {
            error_report("wch-app: V30x ADC calibration/conversion requires"
                         " analog plant (CTLR2=0x%" PRIx64 ", CTLR1=0x%x, ISQR=0x%x)",
                         value, adc[1], adc[0x38 / 4]);
            for (int i = 0; i < 2; ++i) {
                uint32_t *a = device->soc->adc[i].regs;
                error_report("ADC%d: CTLR1=%x CTLR2=%x ISQR=%x IOFR=%x/%x/%x/%x",
                             i + 1, a[1], a[2], a[0x38 / 4], a[5], a[6],
                             a[7], a[8]);
            }
            exit(EXIT_FAILURE);
        }
        if (!(value & 1) && device->converting) {
            error_report("wch-app: active ADC power-off unsupported");
            exit(EXIT_FAILURE);
        }
        if (!(value & 1)) {
            device->injected_valid = false;
            adc[0] &= ~0x0e;
            v30_adc_irq(device->soc);
        }
        /* RSTCAL and CAL self-clear after idealized internal operation.
         * CAL requires a powered ADC and explicit zero-mismatch model;
         * no external sample or conversion flags are created. */
        if (value & 8 || !(value & 1)) {
            device->calibrated = false;
        }
        if (value & 4) {
            device->calibrated = true;
        }
        adc[offset / 4] = value & 0x00fef903;
        if (software_injected) {
            v30_adc_injected_start(device);
            v30_adc_injected_start(&device->soc->adc[1]);
        }
    } else if (offset <= 0x38 || offset == 0x54) {
        adc[offset / 4] = value;
        if (offset == 4) {
            v30_adc_irq(device->soc);
        }
    } else {
        error_report("wch-app: unsupported V30x ADC write offset 0x%"
                     HWADDR_PRIx, offset);
        exit(EXIT_FAILURE);
    }
}

static const MemoryRegionOps v30_adc_ops = {
    .read = v30_adc_read,
    .write = v30_adc_write,
    .endianness = DEVICE_LITTLE_ENDIAN,
    .valid = { .min_access_size = 2, .max_access_size = 4 },
    .impl = { .min_access_size = 2, .max_access_size = 4 },
};

/* RM chapter 14: bounded center-aligned PWM counter. Only mode 1
 * (compare flag on downward count), internal clock, no repetition,
 * and output-mode channels are implemented. Preloads transfer at UEV.
 * No motor electrical/mechanical output or physical pin timing is claimed.
 */
static uint32_t v30_tim1_hz(WCHAppState *s)
{
    return v30_pclk2(s) * (((s->rcc[1] >> 11) & 7) >= 4 ? 2 : 1);
}

static void v30_tim1_irq(WCHAppState *s)
{
    uint16_t *r = s->v30_tim1;
    v30_irq(s, 41, r[3] & r[4] & 1);
    v30_irq(s, 43, r[3] & r[4] & 0x1e);
}

static void v30_tim1_preload(WCHAppState *s)
{
    uint16_t *r = s->v30_tim1;

    s->tim1_arr = r[11];
    s->tim1_psc = r[10];
    for (unsigned i = 0; i < 4; ++i) {
        s->tim1_compare[i] = r[13 + i];
    }
}

static void v30_tim1_check_mode(WCHAppState *s)
{
    uint16_t *r = s->v30_tim1;

    if ((r[0] & 0x68) != 0x20 || !(r[0] & 0x80) ||
        ((r[1] & 0x70) && (r[1] & 0x70) != 0x20) ||
        r[2] || r[3] & ~0x1f || r[12] ||
        ((r[6] | r[7]) & 0x0303) || !s->tim1_arr ||
        r[17] & 0x7f00 || !(s->rcc[6] & (1u << 11))) {
        error_report("wch-app: unsupported active TIM1 mode:"
                     " CTLR1=%x CTLR2=%x SMCFGR=%x DMAINTENR=%x "
                     "CHCTLR=%x/%x RPTCR=%u ARR=%u BDTR=%x APB2PCENR=%x",
                     r[0], r[1], r[2], r[3], r[6], r[7], r[12],
                     s->tim1_arr, r[17], s->rcc[6]);
        exit(EXIT_FAILURE);
    }
}

static uint16_t v30_tim1_now(WCHAppState *s)
{
    uint64_t elapsed = qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL) - s->tim1_anchor;
    uint64_t ticks;

    if (!(s->v30_tim1[0] & 1)) {
        return s->tim1_count;
    }
    ticks = muldiv64(elapsed, v30_tim1_hz(s), 1000000000u) /
            (s->tim1_psc + 1);
    if (s->tim1_down) {
        return s->tim1_count - MIN(ticks, s->tim1_count - s->tim1_next);
    }
    return s->tim1_count + MIN(ticks, s->tim1_next - s->tim1_count);
}

static void v30_tim1_arm(WCHAppState *s)
{
    uint16_t next;
    uint64_t ticks;

    timer_del(s->v30_tim1_timer);
    if (!(s->v30_tim1[0] & 1)) {
        return;
    }
    v30_tim1_check_mode(s);
    if (s->tim1_count > s->tim1_arr) {
        error_report("wch-app: TIM1 counter exceeds active ARR");
        exit(EXIT_FAILURE);
    }
    next = s->tim1_down ? 0 : s->tim1_arr;
    if (s->tim1_down) {
        for (unsigned i = 0; i < 4; ++i) {
            uint16_t compare = s->tim1_compare[i];

            if (compare < s->tim1_count) {
                next = MAX(next, compare);
            }
        }
    }
    s->tim1_next = next;
    ticks = s->tim1_down ? s->tim1_count - next : next - s->tim1_count;
    if (!ticks) {
        error_report("wch-app: TIM1 zero-length counter interval");
        exit(EXIT_FAILURE);
    }
    s->tim1_deadline = s->tim1_anchor +
        muldiv64(ticks * (uint64_t)(s->tim1_psc + 1),
                 1000000000u, v30_tim1_hz(s)) + 1;
    timer_mod_ns(s->v30_tim1_timer, s->tim1_deadline);
}

static void v30_tim1_match_down(WCHAppState *s)
{
    uint16_t *r = s->v30_tim1;

    for (unsigned i = 0; i < 4; ++i) {
        if (s->tim1_count == s->tim1_compare[i]) {
            r[4] |= 1u << (1 + i);
            if (i == 3) {
                v30_adc_tim1_trigger(s, 1);
            }
        }
    }
}

static void v30_tim1_event(void *opaque)
{
    WCHAppState *s = opaque;
    uint16_t *r = s->v30_tim1;

    s->tim1_count = s->tim1_next;
    /* Preserve programmed event time despite host callback latency. */
    s->tim1_anchor = s->tim1_deadline;
    if (s->tim1_down) {
        v30_tim1_match_down(s);
        if (!s->tim1_count) {
            s->tim1_down = false;
            if (!(r[0] & 2)) {
                v30_tim1_preload(s);
                r[4] |= 1;
                if ((r[1] & 0x70) == 0x20) {
                    v30_adc_tim1_trigger(s, 0);
                }
            }
        }
    } else {
        s->tim1_down = true;
        if (!(r[0] & 2)) {
            v30_tim1_preload(s);
            r[4] |= 1;
            if ((r[1] & 0x70) == 0x20) {
                v30_adc_tim1_trigger(s, 0);
            }
        }
        v30_tim1_match_down(s);
    }
    v30_tim1_irq(s);
    v30_tim1_arm(s);
}

static uint64_t v30_tim1_read(void *opaque, hwaddr offset, unsigned size)
{
    WCHAppState *s = opaque;

    if (offset & 3 || offset / 4 >= ARRAY_SIZE(s->v30_tim1) ||
        offset == 0x4c) {
        return missing_read(s, 0x12c00 + offset, size);
    }
    if (offset == 0) {
        return (s->v30_tim1[0] & ~0x10) | (s->tim1_down ? 0x10 : 0);
    }
    if (offset == 0x14) {
        return 0;
    }
    if (offset == 0x24) {
        return v30_tim1_now(s);
    }
    return s->v30_tim1[offset / 4];
}

static void v30_tim1_write(void *opaque, hwaddr offset, uint64_t value,
                           unsigned size)
{
    WCHAppState *s = opaque;
    uint16_t *r = s->v30_tim1;
    bool running = r[0] & 1;

    if (offset & 3 || offset / 4 >= ARRAY_SIZE(s->v30_tim1) ||
        offset == 0x4c) {
        missing_write(s, 0x12c00 + offset, value, size);
    }
    if (((offset == 0 && (value & 1)) ||
         (offset == 0x44 && (value & 0x8000))) && !s->adc_input_mask) {
        error_report("wch-app: V30x TIM1 active counter/PWM requires timer"
                     " and plant (offset=0x%" HWADDR_PRIx " value=0x%" PRIx64
                     ", CTLR1=0x%x CTLR2=0x%x PSC=%u ARR=%u BDTR=0x%x)",
                     offset, value, r[0], r[1], r[10], r[11], r[17]);
        error_report("TIM1 SMCFGR=%x DMAINTENR=%x INTFR=%x CHCTLR=%x/%x "
                     "CCER=%x CNT=%u RPTCR=%u CHCVR=%u/%u/%u/%u RCC=%x/%x",
                     r[2], r[3], r[4], r[6], r[7], r[8], r[9], r[12],
                     r[13], r[14], r[15], r[16], s->rcc[0], s->rcc[1]);
        exit(EXIT_FAILURE);
    }
    if (offset == 0x10) {
        r[4] &= value;
        v30_tim1_irq(s);
        return;
    }
    if (offset == 0x14) {
        if (value & ~1u || (value && (r[3] & ~0x1f ||
                                         ((r[1] & 0x70) && (r[1] & 0x70) != 0x20)))) {
            error_report("wch-app: TIM1 software event unsupported "
                         "SWEVGR=0x%" PRIx64 " CTLR1=%x CTLR2=%x DMAINTENR=%x",
                         value, r[0], r[1], r[3]);
            exit(EXIT_FAILURE);
        }
        if (value & 1) {
            r[9] = s->tim1_count = 0;
            s->tim1_down = false;
            s->tim1_anchor = qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL);
            v30_tim1_preload(s);
            if (!(r[0] & 6)) {
                r[4] |= 1;
            }
            if (!(r[0] & 2) && (r[1] & 0x70) == 0x20) {
                v30_adc_tim1_trigger(s, 0);
            }
            v30_tim1_irq(s);
            v30_tim1_arm(s);
        }
        return;
    }
    if (offset == 0) {
        if (running) {
            s->tim1_count = v30_tim1_now(s);
        }
        r[0] = value & 0x3ef;
        if (!running && (value & 1) && !s->tim1_started) {
            /* First activation loads initial configuration. Later CEN
             * toggles preserve the live count, direction and preloads. */
            s->tim1_started = true;
            v30_tim1_preload(s);
        }
        s->tim1_anchor = qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL);
        v30_tim1_arm(s);
        return;
    }
    if (offset == 0x44 && (value & 0x7f00)) {
        /* Lock/break/dead-band effects are not qualified. */
        missing_write(s, 0x12c00 + offset, value, size);
    }
    if (running && offset == 0x24) {
        missing_write(s, 0x12c00 + offset, value, size);
    }
    r[offset / 4] = value;
    if (offset == 0x24) {
        s->tim1_count = value;
    }
    if (running) {
        v30_tim1_check_mode(s);
    }
    if (offset >= 0x34 && offset <= 0x40) {
        unsigned ch = (offset - 0x34) / 4;
        if (!(r[6 + ch / 2] & (8u << ((ch % 2) * 8)))) {
            if (running) {
                error_report("wch-app: live non-preloaded TIM1 compare");
                exit(EXIT_FAILURE);
            }
            /* No preload: CCR is active immediately, also while stopped. */
            s->tim1_compare[ch] = value;
        }
    }
    if (offset == 0xc) {
        v30_tim1_irq(s);
    }
}

static const MemoryRegionOps v30_tim1_ops = {
    .read = v30_tim1_read,
    .write = v30_tim1_write,
    .endianness = DEVICE_LITTLE_ENDIAN,
    .valid = { .min_access_size = 2, .max_access_size = 4 },
    .impl = { .min_access_size = 2, .max_access_size = 4 },
};

/* RM chapter 20: SPI1 configuration and documented reset status.
 * The first data transfer is an explicit device/board-identity boundary,
 * not a fabricated magnetic encoder response. */
static void v30_spi1_complete(void *opaque)
{
    WCHAppState *s = opaque;

    if (!s->encoder_cs) {
        error_report("wch-app: virtual encoder CS released before byte completed");
        exit(EXIT_FAILURE);
    }
    if (s->v30_spi1[2] & 1) {
        error_report("wch-app: SPI1 receive overrun");
        exit(EXIT_FAILURE);
    }
    s->v30_spi1[3] = s->spi1_pending_rx;
    s->v30_spi1[2] = (s->v30_spi1[2] & ~0x80) | 3;
}

static uint64_t v30_spi1_read(void *opaque, hwaddr offset, unsigned size)
{
    WCHAppState *s = opaque;

    if ((offset & 3) || offset / 4 >= ARRAY_SIZE(s->v30_spi1)) {
        return missing_read(s, 0x13000 + offset, size);
    }
    if (offset == 0xc) {
        s->v30_spi1[2] &= ~1u;
    }
    return s->v30_spi1[offset / 4];
}

static void v30_spi1_write(void *opaque, hwaddr offset, uint64_t value,
                           unsigned size)
{
    WCHAppState *s = opaque;
    uint16_t *r = s->v30_spi1;

    if (offset == 0xc) {
        uint8_t rx = 0xff; /* explicit high-impedance pulled-up MISO */
        if (s->encoder_angle < 0 || !s->encoder_cs ||
            (r[0] & 0xffc7) != 0x0347 || r[1] ||
            (r[2] & 0x82) != 2) {
            error_report("wch-app: SPI1 data transfer needs attached device"
                         " (DATA=0x%" PRIx64 " CTLR1=0x%x CTLR2=0x%x "
                         "STATR=0x%x CS=%d PAout=%04x PC=%x)", value, r[0], r[1], r[2],
                         s->encoder_cs, s->v30_gpio[0].output,
                         (unsigned)s->cpus.harts[0].env.pc);
            exit(EXIT_FAILURE);
        }
        /* Stock sends 0x30, 0x03 and two dummy bytes in one CS window;
         * this is the same continuation supported by Klipper's upstream
         * MT6826S driver. Separately support documented user config fields. */
        if (s->encoder_pos == 0) {
            s->encoder_cmd = value >> 4;
            s->encoder_addr = (value & 15) << 8;
            if (s->encoder_cmd != 3 && s->encoder_cmd != 6) {
                error_report("wch-app: unsupported virtual encoder command 0x%"
                             PRIx64, value);
                exit(EXIT_FAILURE);
            }
        }
        if (s->encoder_pos == 1) {
            s->encoder_addr |= value & 0xff;
        } else if (s->encoder_pos >= 2) {
            unsigned addr = s->encoder_addr++;
            if (s->encoder_cmd == 3 && addr >= 3 && addr <= 6) {
                rx = s->encoder_regs[addr - 3];
            } else if ((addr >= 7 && addr <= 0xe) || addr == 0x11) {
                /* Documented user register fields are only state;
                 * outputs are not connected to any motor mechanics. */
                static const uint8_t writable[0x12] = {
                    [7] = 0xff, [8] = 0xf3, [9] = 0xff, [10] = 0xff,
                    [11] = 0xff, [12] = 0x1f, [13] = 0x17, [14] = 0xf0,
                    [0x11] = 0x87,
                };
                if (s->encoder_cmd == 3) {
                    rx = s->encoder_config[addr];
                } else if (s->encoder_pos == 2 &&
                           !((value ^ s->encoder_config[addr]) & ~writable[addr])) {
                    s->encoder_config[addr] = value;
                } else {
                    error_report("wch-app: unsupported virtual encoder write"
                                 " addr=0x%x value=0x%" PRIx64, addr, value);
                    exit(EXIT_FAILURE);
                }
            } else {
                bool found = false;
                for (unsigned i = 0; i < s->encoder_extra_count; ++i) {
                    if (s->encoder_cmd == 3 && s->encoder_extra[i].address == addr) {
                        rx = s->encoder_extra[i].value;
                        error_report("wch-app: explicit virtual encoder register"
                                     " 0x%x=0x%02x", addr, rx);
                        found = true;
                        break;
                    }
                }
                if (!found) {
                    error_report("wch-app: unsupported virtual encoder register"
                                 " addr=0x%x cmd=%x", addr, s->encoder_cmd);
                    exit(EXIT_FAILURE);
                }
            }
        }
        ++s->encoder_pos;
        /* Completion at one configured eight-bit SPI shift interval,
         * not an instantaneous invented response. No bus timing
         * qualification: this only paces the virtual device. */
        s->spi1_pending_rx = rx;
        r[2] = (r[2] & ~2u) | 0x80;
        uint64_t ticks = 8u * (2u << ((r[0] >> 3) & 7));
        timer_mod_ns(s->spi1_timer, qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL) +
                     muldiv64(ticks, 1000000000u, v30_pclk2(s)) + 1);
        return;
    }
    if (offset & 3 || offset / 4 >= ARRAY_SIZE(s->v30_spi1) ||
        (offset != 0 && offset != 4 && offset != 0x10 &&
         !(offset == 0x1c && !(value & 0x800)))) {
        error_report("wch-app: SPI1 unsupported configuration 0x%" HWADDR_PRIx
                     " value=0x%" PRIx64, offset, value);
        exit(EXIT_FAILURE);
    }
    if ((r[2] & 0x80) && value != r[offset / 4]) {
        error_report("wch-app: SPI1 configuration changed during active shift");
        exit(EXIT_FAILURE);
    }
    r[offset / 4] = value;
}

static const MemoryRegionOps v30_spi1_ops = {
    .read = v30_spi1_read,
    .write = v30_spi1_write,
    .endianness = DEVICE_LITTLE_ENDIAN,
    .valid = { .min_access_size = 2, .max_access_size = 4 },
    .impl = { .min_access_size = 2, .max_access_size = 4 },
};

/* RM ch.8 remap register state. No unknown external pin is sampled. */
static uint64_t v30_afio_read(void *opaque, hwaddr offset, unsigned size)
{
    WCHAppState *s = opaque;

    if (offset == 4 || offset == 0x1c ||
        (offset >= 8 && offset <= 0x14 && !(offset & 3))) {
        return s->v30_afio[offset / 4];
    }
    return missing_read(s, 0x10000 + offset, size);
}

static void v30_afio_write(void *opaque, hwaddr offset, uint64_t value,
                           unsigned size)
{
    WCHAppState *s = opaque;

    if (offset == 4 || offset == 0x1c ||
        (offset >= 8 && offset <= 0x14 && !(offset & 3))) {
        s->v30_afio[offset / 4] = value;
        return;
    }
    missing_write(s, 0x10000 + offset, value, size);
}

static const MemoryRegionOps v30_afio_ops = {
    .read = v30_afio_read,
    .write = v30_afio_write,
    .endianness = DEVICE_LITTLE_ENDIAN,
    .valid = { .min_access_size = 4, .max_access_size = 4 },
};

/* RM ch.15 ordinary up-counter update events, with no external
 * capture, encoder, DMA, or PWM output. */
static uint32_t v30_gp_hz(struct WCHGPTimer *t)
{
    WCHAppState *s = t->soc;
    static const unsigned shifts[] = {0,0,0,0,1,2,3,4};
    unsigned apb1 = (s->rcc[1] >> 8) & 7;
    unsigned apb2 = (s->rcc[1] >> 11) & 7;

    return (v30_pclk2(s) << shifts[apb2]) >> (shifts[apb1] - (apb1 >= 4));
}

static void v30_gp_irq(struct WCHGPTimer *t)
{
    v30_irq(t->soc, 44 + t->id, t->regs[3] & t->regs[4] & 1);
}

/* RM §15.3: external clock mode 1, TI1FP1 filtered input.
 * For the explicitly stationary bench plant there are no STEP edges;
 * keep the real software-written counter value without inventing pulses. */
static bool v30_gp_external_idle(struct WCHGPTimer *t)
{
    uint32_t *r = t->regs;
    return t->soc->encoder_angle >= 0 && t->id == 1 &&
           (r[2] & 0xfff8) == 0x450 && (r[2] & 7) == 7 &&
           (r[6] & 3) == 1 && (r[8] & 1) && !(r[8] & ~3u);
}

static void v30_gp_check_mode(struct WCHGPTimer *t)
{
    uint32_t *r = t->regs;

    if (r[0] & ~0x9f || r[1] & 0x70 || r[3] & ~1u ||
        ((r[2] || r[8]) && !v30_gp_external_idle(t)) ||
        !(t->soc->rcc[7] & (1u << t->id))) {
        error_report("wch-app: unsupported active TIM%u mode"
                     " CTLR1=%x CTLR2=%x SMCFGR=%x DMAINTENR=%x"
                     " CHCTLR=%x/%x CCER=%x PSC=%x ARR=%x",
                     2 + t->id, r[0], r[1], r[2], r[3], r[6], r[7], r[8],
                     r[10], r[11]);
        exit(EXIT_FAILURE);
    }
}

static uint32_t v30_gp_now(struct WCHGPTimer *t)
{
    uint64_t elapsed, ticks;
    if (!(t->regs[0] & 1) || v30_gp_external_idle(t)) {
        return t->count;
    }
    elapsed = qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL) - t->anchor;
    ticks = muldiv64(elapsed, v30_gp_hz(t), 1000000000u) /
            (t->active_psc + 1);
    return t->count + MIN(ticks, t->active_arr - t->count);
}

static void v30_gp_arm(struct WCHGPTimer *t)
{
    uint64_t ticks;
    timer_del(t->timer);
    if (!(t->regs[0] & 1)) {
        return;
    }
    v30_gp_check_mode(t);
    if (t->count > t->active_arr) {
        error_report("wch-app: TIM%u counter exceeds active ARR", 2 + t->id);
        exit(EXIT_FAILURE);
    }
    if (v30_gp_external_idle(t)) {
        return;
    }
    ticks = (uint64_t)t->active_arr + 1 - t->count;
    t->deadline = t->anchor +
        muldiv64(ticks * (t->active_psc + 1), 1000000000u, v30_gp_hz(t)) + 1;
    timer_mod_ns(t->timer, t->deadline);
}

static void v30_gp_update(void *opaque)
{
    struct WCHGPTimer *t = opaque;
    uint32_t *r = t->regs;

    t->count = 0;
    t->anchor = t->deadline;
    if (!(r[0] & 2)) {
        t->active_psc = r[10];
        t->active_arr = r[11];
        r[4] |= 1;
    }
    if (r[0] & 8) {
        r[0] &= ~1u;
    }
    v30_gp_irq(t);
    v30_gp_arm(t);
}

static uint64_t v30_gp_read(void *opaque, hwaddr offset, unsigned size)
{
    struct WCHGPTimer *t = opaque;
    if (offset & 3 || offset / 4 >= ARRAY_SIZE(t->regs) ||
        offset == 0x30 || offset == 0x44 || offset == 0x4c) {
        return missing_read(t->soc, t->id * 0x400 + offset, size);
    }
    if (offset == 0x24) {
        return v30_gp_now(t);
    }
    if (offset == 0x14) {
        return 0;
    }
    return t->regs[offset / 4];
}

static void v30_gp_write(void *opaque, hwaddr offset, uint64_t value,
                         unsigned size)
{
    struct WCHGPTimer *t = opaque;
    uint32_t *r = t->regs;
    bool running = r[0] & 1;

    if (offset & 3 || offset / 4 >= ARRAY_SIZE(t->regs) ||
        offset == 0x30 || offset == 0x44 || offset == 0x4c) {
        missing_write(t->soc, t->id * 0x400 + offset, value, size);
    }
    if (offset == 0x10) {
        r[4] &= value;
        v30_gp_irq(t);
        return;
    }
    if (offset == 0x14) {
        if (value & ~1u) {
            missing_write(t->soc, t->id * 0x400 + offset, value, size);
        }
        if (value) {
            t->count = 0;
            t->anchor = qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL);
            t->active_psc = r[10];
            t->active_arr = r[11];
            if (!(r[0] & 6)) {
                r[4] |= 1;
            }
            v30_gp_irq(t);
            v30_gp_arm(t);
        }
        return;
    }
    if (offset == 0) {
        if (running) {
            t->count = v30_gp_now(t);
        }
        r[0] = value;
        t->anchor = qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL);
        v30_gp_arm(t);
        return;
    }
    if (offset == 0x24) {
        t->count = value;
        t->anchor = qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL);
        v30_gp_arm(t);
        return;
    }
    if (running && (offset == 8 || offset == 0x18 || offset == 0x1c ||
                    offset == 0x20) && value != r[offset / 4]) {
        error_report("wch-app: changing active TIM%u input mode unsupported", 2 + t->id);
        exit(EXIT_FAILURE);
    }
    r[offset / 4] = value;
    if (running) {
        v30_gp_check_mode(t);
    }
    /* Unbuffered ARR writes take effect even while CEN is clear. */
    if (offset == 0x2c && !(r[0] & 0x80)) {
        if (running) {
            t->count = v30_gp_now(t);
            t->anchor = qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL);
        }
        t->active_arr = r[11];
        if (running) {
            v30_gp_arm(t);
        }
    }
    if (offset == 0xc) {
        v30_gp_irq(t);
    }
}

static const MemoryRegionOps v30_gp_ops = {
    .read = v30_gp_read,
    .write = v30_gp_write,
    .endianness = DEVICE_LITTLE_ENDIAN,
    .valid = { .min_access_size = 2, .max_access_size = 4 },
    .impl = { .min_access_size = 2, .max_access_size = 4 },
};

/* RM ch.7: ideal nominal 40 kHz independent watchdog. On expiry
 * ask for a system reset (which ends a -no-reboot application proof). */
static void v30_iwdg_expired(void *opaque)
{
    error_report("wch-app: V30x independent watchdog expired");
    qemu_system_reset_request(SHUTDOWN_CAUSE_GUEST_RESET);
}

static void v30_iwdg_reload(WCHAppState *s)
{
    if (s->iwdg_running) {
        uint64_t ticks = (s->iwdg_reload + 1) *
                         (4u << MIN(s->iwdg_prescale, 6));
        timer_mod_ns(s->iwdg_timer, qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL) +
                     ticks * 25000);
    }
}

static uint64_t v30_iwdg_read(void *opaque, hwaddr offset, unsigned size)
{
    WCHAppState *s = opaque;
    switch (offset) {
    case 0: case 12: return 0;
    case 4: return s->iwdg_prescale;
    case 8: return s->iwdg_reload;
    default: return missing_read(s, 0x3000 + offset, size);
    }
}

static void v30_iwdg_write(void *opaque, hwaddr offset, uint64_t value,
                           unsigned size)
{
    WCHAppState *s = opaque;
    switch (offset) {
    case 0:
        s->iwdg_unlocked = value == 0x5555;
        if (value == 0xcccc && !s->iwdg_running) {
            s->iwdg_running = true;
            v30_iwdg_reload(s);
        } else if (value == 0xaaaa) {
            v30_iwdg_reload(s);
        }
        return;
    case 4:
        if (s->iwdg_unlocked) {
            if (s->iwdg_running) {
                missing_write(s, 0x3000 + offset, value, size);
            }
            s->iwdg_prescale = value & 7;
        }
        return;
    case 8:
        if (s->iwdg_unlocked) {
            s->iwdg_reload = value & 0xfff;
        }
        return;
    default:
        missing_write(s, 0x3000 + offset, value, size);
    }
}

static const MemoryRegionOps v30_iwdg_ops = {
    .read = v30_iwdg_read,
    .write = v30_iwdg_write,
    .endianness = DEVICE_LITTLE_ENDIAN,
    .valid = { .min_access_size = 2, .max_access_size = 4 },
    .impl = { .min_access_size = 2, .max_access_size = 4 },
};

/* RM ch.8: window watchdog countdown and early refresh failure.
 * The reset is a real QEMU guest-reset event, not suppressed. */
static uint64_t v30_wwdg_tick_ns(WCHAppState *s)
{
    uint32_t pclk1 = v30_gp_hz(&s->gp[0]) /
                     (((s->rcc[1] >> 8) & 7) >= 4 ? 2 : 1);
    return muldiv64(4096u << ((s->wwdg_config >> 7) & 3),
                    1000000000u, pclk1) + 1;
}

static uint8_t v30_wwdg_now(WCHAppState *s)
{
    uint64_t ticks;
    if (!s->wwdg_running) {
        return s->wwdg_counter;
    }
    ticks = (qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL) - s->wwdg_anchor) /
            v30_wwdg_tick_ns(s);
    return s->wwdg_counter - MIN(ticks, s->wwdg_counter);
}

static void v30_wwdg_irq(WCHAppState *s)
{
    v30_irq(s, 16, s->wwdg_ewif && (s->wwdg_config & 0x200));
}

static void v30_wwdg_expired(void *opaque)
{
    WCHAppState *s = opaque;
    uint8_t current = v30_wwdg_now(s);

    if (current < 0x40) {
        error_report("wch-app: V30x window watchdog expired");
        qemu_system_reset_request(SHUTDOWN_CAUSE_GUEST_RESET);
        return;
    }
    s->wwdg_ewif = true;
    v30_wwdg_irq(s);
    timer_mod_ns(s->wwdg_timer, s->wwdg_anchor +
                 (s->wwdg_counter - 0x3f) * v30_wwdg_tick_ns(s));
}

static void v30_wwdg_arm(WCHAppState *s)
{
    timer_del(s->wwdg_timer);
    if (s->wwdg_running) {
        timer_mod_ns(s->wwdg_timer, s->wwdg_anchor +
                     (s->wwdg_counter - 0x40) * v30_wwdg_tick_ns(s));
    }
}

static uint64_t v30_wwdg_read(void *opaque, hwaddr offset, unsigned size)
{
    WCHAppState *s = opaque;
    switch (offset) {
    case 0: return v30_wwdg_now(s) | (s->wwdg_running ? 0x80 : 0);
    case 4: return s->wwdg_config;
    case 8: return s->wwdg_ewif;
    default: return missing_read(s, 0x2c00 + offset, size);
    }
}

static void v30_wwdg_write(void *opaque, hwaddr offset, uint64_t value,
                           unsigned size)
{
    WCHAppState *s = opaque;
    switch (offset) {
    case 0:
        if (s->wwdg_running && v30_wwdg_now(s) > (s->wwdg_config & 0x7f)) {
            error_report("wch-app: V30x window watchdog refreshed too early");
            qemu_system_reset_request(SHUTDOWN_CAUSE_GUEST_RESET);
            return;
        }
        s->wwdg_counter = value & 0x7f;
        s->wwdg_running |= (value & 0x80) != 0;
        if (s->wwdg_running && s->wwdg_counter < 0x40) {
            qemu_system_reset_request(SHUTDOWN_CAUSE_GUEST_RESET);
            return;
        }
        s->wwdg_anchor = qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL);
        v30_wwdg_arm(s);
        return;
    case 4:
        if (s->wwdg_running && ((s->wwdg_config ^ value) & 0x180)) {
            missing_write(s, 0x2c00 + offset, value, size);
        }
        s->wwdg_config = value & 0x3ff;
        v30_wwdg_irq(s);
        return;
    case 8:
        s->wwdg_ewif &= (value & 1) != 0;
        v30_wwdg_irq(s);
        return;
    default:
        missing_write(s, 0x2c00 + offset, value, size);
    }
}

static const MemoryRegionOps v30_wwdg_ops = {
    .read = v30_wwdg_read,
    .write = v30_wwdg_write,
    .endianness = DEVICE_LITTLE_ENDIAN,
    .valid = { .min_access_size = 2, .max_access_size = 4 },
    .impl = { .min_access_size = 2, .max_access_size = 4 },
};

/* QingKe V4 §5.2: 64-bit SysTick up/down counter with W1 INIT. */
static uint32_t v30_stk_hz(WCHAppState *s)
{
    static const unsigned shifts[] = {0,0,0,0,1,2,3,4};
    uint32_t hclk = v30_pclk2(s) << shifts[(s->rcc[1] >> 11) & 7];
    return hclk / ((s->stk_ctl & 4) ? 1 : 8);
}

static uint64_t v30_stk_count(WCHAppState *s)
{
    uint64_t elapsed, ticks;

    if (!(s->stk_ctl & 1)) {
        return s->v30_stk_cnt;
    }
    elapsed = qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL) - s->stk_anchor;
    ticks = muldiv64(elapsed, v30_stk_hz(s), 1000000000u);
    return s->stk_ctl & 0x10 ? s->v30_stk_cnt - ticks :
                             s->v30_stk_cnt + ticks;
}

static void v30_stk_irq(WCHAppState *s)
{
    v30_irq(s, 12, (s->stk_ctl & 2) && s->stk_sr);
    v30_irq(s, 14, s->stk_ctl & (1u << 31));
}

static void v30_stk_arm(WCHAppState *s)
{
    uint64_t ticks, ns;
    timer_del(s->systick_timer);
    if (!(s->stk_ctl & 1) ||
        (s->v30_stk_matched && !(s->stk_ctl & 8))) {
        return;
    }
    ticks = s->stk_ctl & 0x10 ? s->v30_stk_cnt :
                              s->v30_stk_cmp - s->v30_stk_cnt;
    if (ticks > INT64_MAX / 1000000000u) {
        /* No representable event in the current bounded experiment. */
        return;
    }
    ns = muldiv64(ticks, 1000000000u, v30_stk_hz(s)) + 1;
    s->v30_stk_deadline = s->stk_anchor + ns;
    timer_mod_ns(s->systick_timer, s->v30_stk_deadline);
}

static void v30_stk_match(void *opaque)
{
    WCHAppState *s = opaque;
    bool down = s->stk_ctl & 0x10, reload = s->stk_ctl & 8;

    s->v30_stk_cnt = down ? (reload ? s->v30_stk_cmp : 0) :
                           (reload ? 0 : s->v30_stk_cmp);
    s->stk_anchor = s->v30_stk_deadline;
    s->stk_sr = 1;
    s->v30_stk_matched = true;
    v30_stk_irq(s);
    v30_stk_arm(s);
}

static uint64_t v30_stk_read(void *opaque, hwaddr offset, unsigned size)
{
    WCHAppState *s = opaque;
    switch (offset) {
    case 0: return s->stk_ctl;
    case 4: return s->stk_sr;
    case 8: return (uint32_t)v30_stk_count(s);
    case 12: return v30_stk_count(s) >> 32;
    case 16: return (uint32_t)s->v30_stk_cmp;
    case 20: return s->v30_stk_cmp >> 32;
    default: return missing_core_read(s, 0x1000 + offset, size);
    }
}

static void v30_stk_write(void *opaque, hwaddr offset, uint64_t value,
                          unsigned size)
{
    WCHAppState *s = opaque;

    s->v30_stk_cnt = v30_stk_count(s);
    s->stk_anchor = qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL);
    switch (offset) {
    case 0:
        s->stk_ctl = value & 0x8000001f;
        if (value & 0x20) {
            s->v30_stk_cnt = value & 0x10 ? s->v30_stk_cmp : 0;
            s->v30_stk_matched = false;
        }
        break;
    case 4:
        s->stk_sr &= value;
        break;
    case 8:
        s->v30_stk_cnt = (s->v30_stk_cnt & 0xffffffff00000000ULL) |
                         (uint32_t)value;
        s->v30_stk_matched = false;
        break;
    case 12:
        s->v30_stk_cnt = (uint32_t)s->v30_stk_cnt | (value << 32);
        s->v30_stk_matched = false;
        break;
    case 16:
        s->v30_stk_cmp = (s->v30_stk_cmp & 0xffffffff00000000ULL) |
                        (uint32_t)value;
        s->v30_stk_matched = false;
        break;
    case 20:
        s->v30_stk_cmp = (uint32_t)s->v30_stk_cmp | (value << 32);
        s->v30_stk_matched = false;
        break;
    default:
        missing_core_write(s, 0x1000 + offset, value, size);
    }
    v30_stk_irq(s);
    v30_stk_arm(s);
}

static const MemoryRegionOps v30_stk_ops = {
    .read = v30_stk_read,
    .write = v30_stk_write,
    .endianness = DEVICE_LITTLE_ENDIAN,
    .valid = { .min_access_size = 4, .max_access_size = 4 },
};

/* RM ch.31 system signature: the three UID words are read-only.
 * This identity belongs to an explicitly declared virtual controller. */
static uint64_t v30_uid_read(void *opaque, hwaddr offset, unsigned size)
{
    WCHAppState *s = opaque;
    uint64_t value = 0;

    if (!s->uid_supplied) {
        error_report("wch-app: specify experimental virtual-uid; no board UID inferred");
        exit(EXIT_FAILURE);
    }
    for (unsigned i = 0; i < size; ++i) {
        value |= (uint64_t)s->virtual_uid[offset + i] << (8 * i);
    }
    return value;
}

static void v30_uid_write(void *opaque, hwaddr offset, uint64_t value,
                          unsigned size)
{
    error_report("wch-app: UID signature is read-only");
    exit(EXIT_FAILURE);
}

static const MemoryRegionOps v30_uid_ops = {
    .read = v30_uid_read,
    .write = v30_uid_write,
    .endianness = DEVICE_LITTLE_ENDIAN,
    .valid = { .min_access_size = 1, .max_access_size = 4 },
};

/* RM external interrupt/event controller: register routing and
 * software events, no external pin edges in the stationary experiment. */
static void v30_exti_irq(WCHAppState *s)
{
    uint32_t p = s->v30_exti[0] & s->v30_exti[5];

    for (unsigned i = 0; i < 5; ++i) {
        v30_irq(s, 22 + i, p & (1u << i));
    }
    v30_irq(s, 39, p & 0x3e0);
    v30_irq(s, 56, p & 0xfc00);
}

static uint64_t v30_exti_read(void *opaque, hwaddr offset, unsigned size)
{
    WCHAppState *s = opaque;
    if (!(offset & 3) && offset / 4 < ARRAY_SIZE(s->v30_exti)) {
        return s->v30_exti[offset / 4];
    }
    return missing_read(s, 0x10400 + offset, size);
}

static void v30_exti_write(void *opaque, hwaddr offset, uint64_t value,
                           unsigned size)
{
    WCHAppState *s = opaque;
    if (offset & 3 || offset / 4 >= ARRAY_SIZE(s->v30_exti) ||
        value & 0xffff0000) {
        missing_write(s, 0x10400 + offset, value, size);
    }
    if (offset == 0x10) {
        s->v30_exti[5] |= value;
        s->v30_exti[4] = value;
    } else if (offset == 0x14) {
        s->v30_exti[5] &= ~value;
        s->v30_exti[4] &= ~value;
    } else {
        s->v30_exti[offset / 4] = value;
    }
    v30_exti_irq(s);
}

static const MemoryRegionOps v30_exti_ops = {
    .read = v30_exti_read,
    .write = v30_exti_write,
    .endianness = DEVICE_LITTLE_ENDIAN,
    .valid = { .min_access_size = 4, .max_access_size = 4 },
};

/* Stock app PC 0x5fae reads this factory calibration word, then uses
 * its two halfwords in a temperature conversion. The exact factory
 * measurement is unavailable; only an explicitly supplied raw virtual
 * value may be read. Do not infer real calibration or alter the guest. */
static uint64_t v30_factory_word_read(void *opaque, hwaddr offset, unsigned size)
{
    WCHAppState *s = opaque;
    if (!s->factory_word_supplied) {
        error_report("wch-app: supply explicit virtual factory-word at 0x1ffff720");
        exit(EXIT_FAILURE);
    }
    return s->factory_word;
}
static void v30_factory_word_write(void *opaque, hwaddr offset,
                                   uint64_t value, unsigned size)
{
    error_report("wch-app: factory calibration word is read-only");
    exit(EXIT_FAILURE);
}
static const MemoryRegionOps v30_factory_word_ops = {
    .read = v30_factory_word_read, .write = v30_factory_word_write,
    .endianness = DEVICE_LITTLE_ENDIAN,
    .valid = { .min_access_size = 4, .max_access_size = 4 },
};

static void wch_v30x_peripherals(WCHAppState *s, MemoryRegion *sysmem)
{
    memory_region_init_io(&s->rcc_mmio, OBJECT(s), &v30x_rcc_ops, s,
                          "wch.v30x-rcc", sizeof(s->rcc));
    memory_region_add_subregion_overlap(sysmem, 0x40021000, &s->rcc_mmio, 1);
    memory_region_init_io(&s->uid_mmio, OBJECT(s), &v30_uid_ops,
                          s, "wch.v30x-uid", 12);
    memory_region_add_subregion(sysmem, 0x1ffff7e8, &s->uid_mmio);
    memory_region_init_io(&s->factory_word_mmio, OBJECT(s),
                          &v30_factory_word_ops, s, "wch.factory-word", 4);
    memory_region_add_subregion(sysmem, 0x1ffff720, &s->factory_word_mmio);
    memory_region_init_io(&s->pll_option_mmio, OBJECT(s),
                          &v30x_pll_option_ops, s, "wch.pll-option", 4);
    memory_region_add_subregion(sysmem, 0x1ffff70c, &s->pll_option_mmio);
    memory_region_init_io(&s->flash_ctl_mmio, OBJECT(s), &v30x_flash_ctl_ops,
                          s, "wch.v30x-flash-ctl", 0x40);
    memory_region_add_subregion_overlap(sysmem, 0x40022000,
                                        &s->flash_ctl_mmio, 1);
    for (int i = 0; i < ARRAY_SIZE(s->v30_gpio); ++i) {
        s->v30_gpio[i].soc = s;
        s->v30_gpio[i].port = i;
        memory_region_init_io(&s->v30_gpio_mmio[i], OBJECT(s), &v30_gpio_ops,
                              &s->v30_gpio[i], "wch.v30x-gpio", 0x1c);
        memory_region_add_subregion_overlap(sysmem, 0x40010800 + i * 0x400,
                                            &s->v30_gpio_mmio[i], 1);
    }
    for (int i = 0; i < ARRAY_SIZE(s->adc); ++i) {
        s->adc[i].soc = s;
        s->adc[i].timer = timer_new_ns(QEMU_CLOCK_VIRTUAL,
                                      v30_adc_injected_done, &s->adc[i]);
        memory_region_init_io(&s->adc_mmio[i], OBJECT(s), &v30_adc_ops,
                              &s->adc[i], "wch.v30x-adc", 0x58);
        memory_region_add_subregion_overlap(sysmem, 0x40012400 + i * 0x400,
                                            &s->adc_mmio[i], 1);
    }
    for (int i = 0; i < ARRAY_SIZE(s->gp); ++i) {
        s->gp[i].soc = s;
        s->gp[i].id = i;
        s->gp[i].timer = timer_new_ns(QEMU_CLOCK_VIRTUAL, v30_gp_update,
                                      &s->gp[i]);
        memory_region_init_io(&s->v30_gp_mmio[i], OBJECT(s), &v30_gp_ops,
                              &s->gp[i], "wch.v30x-tim-gp", 0x54);
        memory_region_add_subregion_overlap(sysmem, 0x40000000 + 0x400 * i,
                                            &s->v30_gp_mmio[i], 1);
    }
    s->systick_timer = timer_new_ns(QEMU_CLOCK_VIRTUAL, v30_stk_match, s);
    memory_region_init_io(&s->systick_mmio, OBJECT(s), &v30_stk_ops,
                          s, "wch.v30x-systick", 0x18);
    memory_region_add_subregion_overlap(sysmem, 0xe000f000,
                                        &s->systick_mmio, 1);
    s->wwdg_timer = timer_new_ns(QEMU_CLOCK_VIRTUAL, v30_wwdg_expired, s);
    memory_region_init_io(&s->wwdg_mmio, OBJECT(s), &v30_wwdg_ops,
                          s, "wch.v30x-wwdg", 0xc);
    memory_region_add_subregion_overlap(sysmem, 0x40002c00, &s->wwdg_mmio, 1);
    s->iwdg_timer = timer_new_ns(QEMU_CLOCK_VIRTUAL, v30_iwdg_expired, s);
    memory_region_init_io(&s->iwdg_mmio, OBJECT(s), &v30_iwdg_ops,
                          s, "wch.v30x-iwdg", 0x10);
    memory_region_add_subregion_overlap(sysmem, 0x40003000, &s->iwdg_mmio, 1);
    s->v30_tim1_timer = timer_new_ns(QEMU_CLOCK_VIRTUAL, v30_tim1_event, s);
    memory_region_init_io(&s->v30_tim1_mmio, OBJECT(s), &v30_tim1_ops,
                          s, "wch.v30x-tim1", 0x54);
    memory_region_add_subregion_overlap(sysmem, 0x40012c00,
                                        &s->v30_tim1_mmio, 1);
    memory_region_init_io(&s->v30_exti_mmio, OBJECT(s), &v30_exti_ops,
                          s, "wch.v30x-exti", 0x18);
    memory_region_add_subregion_overlap(sysmem, 0x40010400,
                                        &s->v30_exti_mmio, 1);
    memory_region_init_io(&s->v30_afio_mmio, OBJECT(s), &v30_afio_ops,
                          s, "wch.v30x-afio", 0x20);
    memory_region_add_subregion_overlap(sysmem, 0x40010000,
                                        &s->v30_afio_mmio, 1);
    s->spi1_timer = timer_new_ns(QEMU_CLOCK_VIRTUAL, v30_spi1_complete, s);
    memory_region_init_io(&s->v30_spi1_mmio, OBJECT(s), &v30_spi1_ops,
                          s, "wch.v30x-spi1", 0x28);
    memory_region_add_subregion_overlap(sysmem, 0x40013000,
                                        &s->v30_spi1_mmio, 1);
    wch_uart_and_pfic(s, sysmem);
    memory_region_init_io(&s->dma_mmio, OBJECT(s), &wch_dma_ops, s,
                          "wch.dma1", 0x94);
    memory_region_add_subregion_overlap(sysmem, 0x40020000, &s->dma_mmio, 1);
    qemu_register_reset(wch_v30x_reset, s);
}

static void wch_app_init(MachineState *machine)
{
    WCHAppState *s = WCH_APP(machine);
    MemoryRegion *sysmem = get_system_memory();
    bool v2 = object_dynamic_cast(OBJECT(machine), TYPE_WCH_V003_APP) != NULL;
    hwaddr entry = v2 ? 0x2000 : 0x3000;
    uint64_t flash_size = v2 ? 16 * KiB : s->flash_kib * KiB;
    ram_addr_t ram_size = v2 ? 2 * KiB : 32 * KiB;

    if (!machine->kernel_filename) {
        error_report("wch-app: supply -kernel APPLICATION.bin");
        exit(EXIT_FAILURE);
    }
    if (v2) {
        memory_region_init_rom(&s->flash, NULL, "wch.flash", flash_size,
                               &error_fatal);
    } else {
        memory_region_init_rom_device(&s->flash, NULL, &v30_flash_ops, s,
                                      "wch.flash", flash_size, &error_fatal);
    }
    /* Explicit erased-flash test condition outside the supplied app.
     * The original bootloader/calibration pages are not available.
     */
    if (!v2 && s->flash_blank_wch) {
        uint8_t *blank = memory_region_get_ram_ptr(&s->flash);
        /* RM §32.5.4/7 documents the WCH erased data pattern. */
        for (uint64_t i = 0; i < flash_size; i += 2) {
            blank[i] = 0x39;
            blank[i + 1] = 0xe3;
        }
    } else {
        memset(memory_region_get_ram_ptr(&s->flash), 0xff, flash_size);
    }
    memory_region_add_subregion(sysmem, 0, &s->flash);
    memory_region_init_alias(&s->flash_alias, OBJECT(machine),
                             "wch.flash-alias", &s->flash, 0, flash_size);
    memory_region_add_subregion(sysmem, 0x08000000, &s->flash_alias);
    /* The V003's 2 KiB is deliberately smaller than a host allocation
     * page. Its guest-visible range is the chip's exact SRAM size.
     */
    memory_region_init_ram(&s->ram, NULL, "wch.sram", ram_size, &error_fatal);
    memory_region_add_subregion(sysmem, 0x20000000, &s->ram);
    int64_t image_size = load_image_targphys(machine->kernel_filename, entry,
                                            flash_size - entry, &error_fatal);
    if (image_size <= 0) {
        error_report("wch-app: empty or invalid application image");
        exit(EXIT_FAILURE);
    }
    s->app_end = entry + image_size;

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
    s->v4 = !v2;
    if (v2) {
        wch_v003_peripherals(s, sysmem);
    } else {
        wch_v30x_peripherals(s, sysmem);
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
    s->pll_variant = -1;
    s->flash_kib = 128;
    s->encoder_angle = -1;
    /* Documented user-field factory defaults; reserved bits zero in
     * this explicit virtual part, not actual PCB factory data. */
    s->encoder_config[0xd] = 1; /* hysteresis */
    s->encoder_config[0xe] = 0x30; /* AUTOCAL_FREQ */
    s->encoder_config[0x11] = 5; /* BW=baseline x32 */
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

static char *wch_get_pll_variant(Object *obj, Error **errp)
{
    WCHAppState *s = WCH_APP(obj);

    return g_strdup(s->pll_variant < 0 ? "unset" :
                    s->pll_variant ? "v307" : "other");
}

static void wch_set_pll_variant(Object *obj, const char *value, Error **errp)
{
    WCHAppState *s = WCH_APP(obj);

    if (!strcmp(value, "other")) {
        s->pll_variant = 0;
    } else if (!strcmp(value, "v307")) {
        s->pll_variant = 1;
    } else {
        error_setg(errp, "pll-variant must be other or v307");
    }
}

static bool wch_get_ideal_adc_calibration(Object *obj, Error **errp)
{
    return WCH_APP(obj)->ideal_adc_calibration;
}

static bool wch_get_uart_idle(Object *obj, Error **errp)
{
    return WCH_APP(obj)->uart_idle_enabled;
}

static void wch_set_uart_idle(Object *obj, bool value, Error **errp)
{
    WCH_APP(obj)->uart_idle_enabled = value;
}

static void wch_set_ideal_adc_calibration(Object *obj, bool value, Error **errp)
{
    WCH_APP(obj)->ideal_adc_calibration = value;
}

/* Experimental raw channel codes are caller inputs, never invented
 * protocol replies. Require explicit values for each converted channel. */
static char *wch_get_adc_inputs(Object *obj, Error **errp)
{
    WCHAppState *s = WCH_APP(obj);
    GString *out = g_string_new(NULL);

    for (unsigned i = 0; i < ARRAY_SIZE(s->adc_inputs); ++i) {
        if (s->adc_input_mask & (1u << i)) {
            g_string_append_printf(out, "%s%u:%u", out->len ? ";" : "",
                                   i, s->adc_inputs[i]);
        }
    }
    return g_string_free(out, false);
}

static void wch_set_adc_inputs(Object *obj, const char *value, Error **errp)
{
    WCHAppState *s = WCH_APP(obj);
    g_auto(GStrv) fields = g_strsplit(value, ";", -1);
    uint32_t mask = 0;

    for (unsigned i = 0; fields[i]; ++i) {
        unsigned ch, raw;
        char trailing;

        if (sscanf(fields[i], "%u:%u%c", &ch, &raw, &trailing) != 2 ||
            ch >= ARRAY_SIZE(s->adc_inputs) || raw > 4095 ||
            (mask & (1u << ch))) {
            error_setg(errp, "adc-inputs must be unique channel:raw12 pairs"
                        " separated by semicolons (channels 0..17)");
            return;
        }
        mask |= 1u << ch;
        s->adc_inputs[ch] = raw;
    }
    s->adc_input_mask = mask;
}

static char *wch_get_virtual_uid(Object *obj, Error **errp)
{
    WCHAppState *s = WCH_APP(obj);
    GString *out = g_string_new(NULL);

    if (s->uid_supplied) {
        for (unsigned i = 0; i < sizeof(s->virtual_uid); ++i) {
            g_string_append_printf(out, "%02x", s->virtual_uid[i]);
        }
    }
    return g_string_free(out, false);
}

static void wch_set_virtual_uid(Object *obj, const char *value, Error **errp)
{
    WCHAppState *s = WCH_APP(obj);

    if (strlen(value) != 24) {
        error_setg(errp, "virtual-uid requires 24 hexadecimal characters");
        return;
    }
    for (unsigned i = 0; i < sizeof(s->virtual_uid); ++i) {
        int high = g_ascii_xdigit_value(value[2 * i]);
        int low = g_ascii_xdigit_value(value[2 * i + 1]);

        if (high < 0 || low < 0) {
            error_setg(errp, "virtual-uid requires 24 hexadecimal characters");
            return;
        }
        s->virtual_uid[i] = (high << 4) | low;
    }
    s->uid_supplied = true;
}

static char *wch_get_factory_word(Object *obj, Error **errp)
{
    WCHAppState *s = WCH_APP(obj);
    return s->factory_word_supplied ? g_strdup_printf("%08x", s->factory_word)
                                    : g_strdup("");
}
static void wch_set_factory_word(Object *obj, const char *value, Error **errp)
{
    WCHAppState *s = WCH_APP(obj);
    unsigned raw;
    char trailing;
    if (strlen(value) != 8 || sscanf(value, "%8x%c", &raw, &trailing) != 1) {
        error_setg(errp, "factory-word requires eight hexadecimal characters");
        return;
    }
    s->factory_word = raw;
    s->factory_word_supplied = true;
}

static char *wch_get_flash_kib(Object *obj, Error **errp)
{
    return g_strdup_printf("%u", WCH_APP(obj)->flash_kib);
}

static void wch_set_flash_kib(Object *obj, const char *value, Error **errp)
{
    WCHAppState *s = WCH_APP(obj);

    if (!strcmp(value, "128")) {
        s->flash_kib = 128;
    } else if (!strcmp(value, "256")) {
        s->flash_kib = 256;
    } else {
        error_setg(errp, "flash-kib must be 128 or 256");
    }
}

static char *wch_get_encoder_angle(Object *obj, Error **errp)
{
    return g_strdup_printf("%d", WCH_APP(obj)->encoder_angle);
}

static void wch_set_encoder_angle(Object *obj, const char *value, Error **errp)
{
    unsigned angle;
    char trailing;

    if (sscanf(value, "%u%c", &angle, &trailing) != 1 || angle > 32767) {
        error_setg(errp, "encoder-angle must be an explicit 15-bit raw angle");
        return;
    }
    WCH_APP(obj)->encoder_angle = angle;
}

static char *wch_get_encoder_status(Object *obj, Error **errp)
{
    return g_strdup_printf("%u", WCH_APP(obj)->encoder_status);
}

static void wch_set_encoder_status(Object *obj, const char *value, Error **errp)
{
    unsigned status;
    char trailing;

    if (sscanf(value, "%u%c", &status, &trailing) != 1 || status > 7) {
        error_setg(errp, "encoder-status must be a 3-bit value");
        return;
    }
    WCH_APP(obj)->encoder_status = status;
}

static char *wch_get_gpio_inputs(Object *obj, Error **errp)
{
    WCHAppState *s = WCH_APP(obj);
    GString *out = g_string_new(NULL);

    for (unsigned i = 0; i < ARRAY_SIZE(s->gpio_inputs); ++i) {
        if (s->gpio_input_mask & (1u << i)) {
            g_string_append_printf(out, "%s%c:%04x", out->len ? ";" : "",
                                   'A' + i, s->gpio_inputs[i]);
        }
    }
    return g_string_free(out, false);
}

static void wch_set_gpio_inputs(Object *obj, const char *value, Error **errp)
{
    WCHAppState *s = WCH_APP(obj);
    g_auto(GStrv) fields = g_strsplit(value, ";", -1);
    unsigned mask = 0;

    for (unsigned i = 0; fields[i]; ++i) {
        unsigned raw;
        char port, trailing;
        if (sscanf(fields[i], "%c:%x%c", &port, &raw, &trailing) != 2 ||
            port < 'A' || port > 'E' || raw > 0xffff ||
            (mask & (1u << (port - 'A')))) {
            error_setg(errp, "gpio-inputs requires explicit unique port:hex16 pairs");
            return;
        }
        s->gpio_inputs[port - 'A'] = raw;
        mask |= 1u << (port - 'A');
    }
    s->gpio_input_mask = mask;
}

static bool wch_get_flash_blank_wch(Object *obj, Error **errp)
{
    return WCH_APP(obj)->flash_blank_wch;
}

static void wch_set_flash_blank_wch(Object *obj, bool value, Error **errp)
{
    WCH_APP(obj)->flash_blank_wch = value;
}

/* Explicit lab register image, including known-register initial bytes.
 * Unknown registers remain read-only; reserved bits in documented
 * configuration registers can only be preserved, never modified. */
static char *wch_get_encoder_extra(Object *obj, Error **errp)
{
    WCHAppState *s = WCH_APP(obj);
    GString *out = g_string_new(NULL);
    for (unsigned i = 0; i < s->encoder_extra_count; ++i) {
        g_string_append_printf(out, "%s%x:%02x", out->len ? ";" : "",
                               s->encoder_extra[i].address,
                               s->encoder_extra[i].value);
    }
    return g_string_free(out, false);
}

static void wch_set_encoder_extra(Object *obj, const char *value, Error **errp)
{
    WCHAppState *s = WCH_APP(obj);
    g_auto(GStrv) fields = g_strsplit(value, ";", -1);
    s->encoder_extra_count = 0;
    for (unsigned i = 0; fields[i]; ++i) {
        unsigned addr, raw;
        char trailing;
        if (sscanf(fields[i], "%x:%x%c", &addr, &raw, &trailing) != 2 ||
            addr > 0xfff || raw > 0xff || i >= ARRAY_SIZE(s->encoder_extra) ||
            (addr >= 3 && addr <= 6)) {
            error_setg(errp, "encoder-extra needs explicit non-angle register:byte pairs");
            return;
        }
        for (unsigned j = 0; j < i; ++j) {
            if (s->encoder_extra[j].address == addr) {
                error_setg(errp, "duplicate encoder-extra address");
                return;
            }
        }
        s->encoder_extra[i].address = addr;
        s->encoder_extra[i].value = raw;
        if ((addr >= 7 && addr <= 0xe) || addr == 0x11) {
            s->encoder_config[addr] = raw;
        }
        ++s->encoder_extra_count;
    }
}

static void wch_v30x_class_init(ObjectClass *oc, const void *data)
{
    MachineClass *mc = MACHINE_CLASS(oc);
    static const char *const cpus[] = { TYPE_RISCV_CPU_QINGKE_V4, NULL };

    mc->desc = "Experimental CH32V30x D8-class app entry (not a proven SKU)";
    mc->default_cpu_type = TYPE_RISCV_CPU_QINGKE_V4;
    mc->valid_cpu_types = cpus;
    mc->default_ram_size = 32 * KiB;
    object_class_property_add_str(oc, "pll-variant", wch_get_pll_variant,
                                  wch_set_pll_variant);
    object_class_property_add_bool(oc, "uart-idle",
                                   wch_get_uart_idle, wch_set_uart_idle);
    object_class_property_add_bool(oc, "ideal-adc-calibration",
                                   wch_get_ideal_adc_calibration,
                                   wch_set_ideal_adc_calibration);
    object_class_property_add_str(oc, "adc-inputs",
                                  wch_get_adc_inputs, wch_set_adc_inputs);
    object_class_property_add_str(oc, "virtual-uid",
                                  wch_get_virtual_uid, wch_set_virtual_uid);
    object_class_property_add_str(oc, "factory-word",
                                  wch_get_factory_word, wch_set_factory_word);
    object_class_property_add_str(oc, "flash-kib",
                                  wch_get_flash_kib, wch_set_flash_kib);
    object_class_property_add_bool(oc, "flash-blank-wch",
                                   wch_get_flash_blank_wch,
                                   wch_set_flash_blank_wch);
    object_class_property_add_str(oc, "encoder-angle",
                                  wch_get_encoder_angle, wch_set_encoder_angle);
    object_class_property_add_str(oc, "encoder-status",
                                  wch_get_encoder_status, wch_set_encoder_status);
    object_class_property_add_str(oc, "encoder-extra",
                                  wch_get_encoder_extra, wch_set_encoder_extra);
    object_class_property_add_str(oc, "gpio-inputs",
                                  wch_get_gpio_inputs, wch_set_gpio_inputs);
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
