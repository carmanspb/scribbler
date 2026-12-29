/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef T113_K2_PANEL_H
#define T113_K2_PANEL_H
#include "fixtures/confirmed/f012-tjc-stock.h"
#include "fixtures/provisional/f012-f021-nv3049-stock.h"

/* This is the panel's state, not a trace of the kernel. A cold reset clears
 * the command registers, and the panel remains blank until it can accept
 * video. The controller can independently finish DSI transfers regardless
 * of whether this peripheral accepted a command. */
typedef struct T113PanelReset {
    unsigned phase;
    bool driven, high;
    int64_t at;
} T113PanelReset;

typedef struct T113PanelState {
    T113PanelReset primary, secondary;
    uint8_t page, format;
    unsigned wake_stage, software_resets;
    unsigned nv_count;
    uint32_t nv_digest;
    bool power_programmed, display_on;
    int64_t next_command_at, scanout_at;
    const char *fault, *wait_reason;
} T113PanelState;

static inline bool t113_panel_waited(int64_t now, int64_t start, int ms)
{
    return now - start >= ms - 1;
}

static inline void t113_panel_clear_commands(T113PanelState *p)
{
    p->page = p->format = p->wake_stage = 0;
    p->software_resets = 0;
    p->nv_count = 0;
    p->nv_digest = 2166136261u;
    p->power_programmed = p->display_on = false;
    p->next_command_at = p->scanout_at = 0;
    p->fault = p->wait_reason = NULL;
}

static inline void t113_panel_reset_pin(T113PanelState *p, T113PanelReset *r,
                                        bool driven, bool high, int64_t now,
                                        int high_ms, int low_ms)
{
    if (!driven) {
        if (r->driven) {
            t113_panel_clear_commands(p);
        }
        r->phase = 0;
        r->driven = false;
        return;
    }
    if (r->driven && r->high == high) {
        return;
    }
    if (!high) {
        t113_panel_clear_commands(p);
        r->phase = (r->phase == 1 || r->phase == 3) &&
                   t113_panel_waited(now, r->at, high_ms) ? 2 : 0;
    } else {
        r->phase = r->phase == 2 && t113_panel_waited(now, r->at, low_ms)
                   ? 3 : 1;
    }
    r->at = now;
    r->high = high;
    r->driven = true;
}

/* Shared DSI board reset observation; NV3049 has a distinct waveform. */
static inline void t113_nv3049_primary(T113PanelState *p, bool driven,
                                       bool high, int64_t now)
{
    T113PanelReset *r = &p->primary;
    if (!driven || !high) {
        if (r->driven && r->high) {
            t113_panel_clear_commands(p);
        }
        r->phase = driven ? 2 : 0;
    } else if (!r->driven || !r->high) {
        r->phase = r->phase == 2 ? 3 : 0;
        r->at = now;
    }
    r->driven = driven;
    r->high = high;
}

static inline const char *t113_nv3049_reset_problem(T113PanelState *p,
                                                    int64_t now)
{
    if (p->primary.phase != 3) {
        return "nv3049-primary-reset-incomplete";
    }
    if (p->secondary.phase != 3 || !t113_panel_waited(now, p->secondary.at,
                                                     NV3049_SECONDARY_FINAL_MS)) {
        return "nv3049-secondary-reset-or-stock-settle";
    }
    return NULL;
}

static inline const char *t113_panel_reset_problem(T113PanelState *p,
                                                   int64_t now)
{
    if (p->primary.phase != 3 || !t113_panel_waited(now, p->primary.at,
                                                F012_TJC_PRIMARY_FINAL_MS)) {
        return "primary-reset-incomplete";
    }
    if (p->secondary.phase != 3 || !t113_panel_waited(now, p->secondary.at,
                                                F012_TJC_SECONDARY_FINAL_MS)) {
        return "secondary-reset-incomplete";
    }
    return NULL;
}

static inline void t113_panel_dcs(T113PanelState *p, const uint8_t *data,
                                 unsigned len, int64_t now)
{
    const char *reset = t113_panel_reset_problem(p, now);
    uint8_t cmd = len ? data[0] : 0, val = len > 1 ? data[1] : 0;

    if (reset) {
        p->fault = reset;
        return;
    }
    if (!len) {
        p->fault = "empty-dcs-packet";
        return;
    }
    if (now + 1 < p->next_command_at) {
        p->fault = p->wait_reason;
        return;
    }
    if (!p->page && cmd == 0x01) {
        /* DCS software reset restores sleep, display off and default
         * register values. A hardware reset remains necessary. */
        unsigned count = p->software_resets + 1;
        t113_panel_clear_commands(p);
        p->software_resets = count;
        p->next_command_at = now + (count == 1 ? F012_TJC_SW_RESET_FIRST_MS :
                                                 F012_TJC_SW_RESET_SECOND_MS);
        p->wait_reason = "software-reset-settle";
        return;
    }
    if (p->fault) {
        return;
    }
    if (!p->software_resets) {
        p->fault = "software-reset-missing";
        return;
    }
    if (cmd == 0xff && len == 6 && data[1] == 0x77 && data[2] == 1 &&
        data[3] == 0 && data[4] == 0) {
        p->page = data[5];
        return;
    }
    if (p->page == 0x11 && cmd == 0xd0 && val == 0x88 && len == 2) {
        p->power_programmed = true;
        p->next_command_at = now + F012_TJC_D0_WAIT_MS;
        p->wait_reason = "vendor-d0-before-254ms-settle";
    } else if (p->page == 0x13 && cmd == 0xe8 && len == 3 && !val) {
        switch (data[2]) {
        case 0x0e:
            if (p->power_programmed && !p->wake_stage) {
                p->wake_stage = 1;
            } else {
                p->fault = "vendor-power-order";
            }
            break;
        case 0x0c:
            if (p->wake_stage == 2) {
                p->wake_stage = 3;
                p->next_command_at = now + F012_TJC_E8_WAIT_MS;
                p->wait_reason = "vendor-e8-before-254ms-settle";
            } else {
                p->fault = "vendor-wake-order";
            }
            break;
        case 0x00:
            if (p->wake_stage == 3) {
                p->wake_stage = 4;
            } else {
                p->fault = "vendor-wake-order";
            }
            break;
        }
    } else if (!p->page) {
        switch (cmd) {
        case 0x11:
            if (p->wake_stage == 1) {
                p->wake_stage = 2;
                p->next_command_at = now + F012_TJC_WAKE_WAIT_MS;
                p->wait_reason = "first-sleep-out-before-254ms-settle";
            } else if (p->wake_stage == 4) {
                p->wake_stage = 5;
                p->next_command_at = now + F012_TJC_FINAL_WAKE_WAIT_MS;
                p->wait_reason = "final-sleep-out-before-120ms-settle";
            } else {
                p->fault = "sleep-out-order";
            }
            break;
        case 0x3a:
            p->format = val;
            if (p->wake_stage != 5 || val != F012_TJC_FORMAT) {
                p->fault = "wrong-panel-pixel-format";
            }
            break;
        case 0x29:
            if (p->wake_stage == 5 && p->format == F012_TJC_FORMAT) {
                p->display_on = true;
                p->scanout_at = now + F012_TJC_DISPLAY_ON_WAIT_MS;
            } else {
                p->fault = "display-on-before-wake-format";
            }
            break;
        case 0x28:
            p->display_on = false;
            break;
        case 0x10:
            p->display_on = false;
            p->wake_stage = 0;
            break;
        }
    }
}

/* GT911 is independent of panel readiness. The physical reset and INT
 * synchronization must both be continuous, including address selection. */
typedef struct T113GoodixState {
    bool reset_low, address_high, reset_done, sync_low, irq_ready;
    int64_t reset_at, address_at, sync_at;
} T113GoodixState;

static inline void t113_goodix_observe(T113GoodixState *g,
                                       bool rst_out, bool rst_high,
                                       bool irq_out, bool irq_high, int64_t now)
{
    if (!rst_out && g->reset_low) {
        g->reset_low = g->address_high = g->reset_done = false;
        g->sync_low = g->irq_ready = false;
        return;
    }
    if (rst_out && !rst_high) {
        if (!g->reset_low) {
            g->reset_low = true;
            g->reset_at = now;
            g->address_high = false;
            g->reset_done = g->sync_low = g->irq_ready = false;
        }
        if (irq_out && irq_high && !g->address_high) {
            g->address_high = true;
            g->address_at = now;
        } else if (!irq_out || !irq_high) {
            g->address_high = false;
        }
        return;
    }
    if (rst_out && rst_high && g->reset_low) {
        /* GT911 selects 7-bit address 0x14 with INT high. Linux documents
         * T2 >10ms and T3 >100us in goodix_reset_no_int_sync. */
        g->reset_low = false;
        g->reset_done = g->address_high && irq_out && irq_high &&
            now - g->reset_at >= F012_GOODIX_RESET_LOW_NS &&
            now - g->address_at >= F012_GOODIX_ADDR_SETUP_NS;
        g->reset_at = now;
    }
    if (!g->reset_done) {
        return;
    }
    if (irq_out && irq_high) {
        /* INT returned high: previous low sync duration is invalid. */
        g->sync_low = g->irq_ready = false;
    } else if (irq_out && !g->sync_low) {
        g->irq_ready = false;
        if (now - g->reset_at >= F012_GOODIX_RELEASE_WAIT_NS) {
            g->sync_low = true;
            g->sync_at = now;
        }
    } else if (!irq_out && g->sync_low) {
        g->irq_ready = now - g->sync_at >= F012_GOODIX_SYNC_LOW_NS;
        g->sync_low = false;
    }
}

#endif
