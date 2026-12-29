/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef T113_GC9503_H
#define T113_GC9503_H
#include "t113_k2_panel.h"
#include "fixtures/confirmed/f008-c13-gc9503.h"

/* The fitted GC9503 is a 9-bit SPI peripheral driving a parallel RGB
 * panel. Sample on actual rising SCL edges under active-low CS. A
 * command has D/C=0; parameters have D/C=1. The working released image
 * toggles CS on each word, so preserve the command across CS boundaries. */
typedef struct T113GC9503 {
    T113PanelState reset;
    bool observed, selected, clock, command_valid;
    unsigned bits, word, count, gamma;
    uint8_t cmd, params[65];
    bool format, unlocked, power, awake, display;
    int64_t wake_at;
    const char *fault;
} T113GC9503;

static inline void t113_gc9503_clear(T113GC9503 *g)
{
    T113PanelReset pin = g->reset.primary;
    memset(g, 0, sizeof(*g));
    g->reset.primary = pin;
}

static inline void t113_gc9503_finish(T113GC9503 *g)
{
    static const uint8_t unlock[] = { 0x55, 0xaa, 0x52, 0x08, 0x00 };
    if (!g->command_valid) {
        return;
    }
    switch (g->cmd) {
    case 0x3a:
        g->format = g->count == 1 &&
                    g->params[0] == F008_GC9503_FORMAT;
        break;
    case 0xf0:
        g->unlocked = g->count == sizeof(unlock) &&
                      !memcmp(g->params, unlock, sizeof(unlock));
        break;
    case 0xf6:
        g->power = g->unlocked && g->count == 2 &&
                   g->params[0] == 0x5a && g->params[1] == 0x87;
        break;
    case 0xd1: case 0xd2: case 0xd3:
    case 0xd4: case 0xd5: case 0xd6:
        if (g->unlocked && g->count == 52) {
            g->gamma |= 1 << (g->cmd - 0xd1);
        }
        break;
    }
}

static inline void t113_gc9503_word(T113GC9503 *g, unsigned word, int64_t now)
{
    if (word & 0x100) {
        if (!g->command_valid || g->count == sizeof(g->params)) {
            g->fault = "rgb-parameter-framing";
        } else {
            g->params[g->count++] = word;
        }
        return;
    }
    t113_gc9503_finish(g);
    g->cmd = word;
    g->count = 0;
    g->command_valid = true;
    switch (g->cmd) {
    case 0x11:
        if (!g->format || !g->unlocked || !g->power || g->gamma != 0x3f) {
            g->fault = "rgb-wake-before-programming";
        } else {
            g->awake = true;
            g->wake_at = now;
        }
        break;
    case 0x29:
        if (!g->awake ||
            !t113_panel_waited(now, g->wake_at, F008_GC9503_WAKE_MS)) {
            g->fault = "rgb-display-before-wake-settle";
        } else {
            g->display = true;
        }
        break;
    case 0x28:
        g->display = false;
        break;
    case 0x10:
        g->display = g->awake = false;
        break;
    }
}

static inline void t113_gc9503_observe(T113GC9503 *g,
    bool rst_out, bool rst_high, bool bus_out, bool cs_high,
    bool clock, bool data, int64_t now)
{
    t113_panel_reset_pin(&g->reset, &g->reset.primary, rst_out, rst_high,
                         now, F008_GC9503_RESET_HIGH_MS,
                         F008_GC9503_RESET_LOW_MS);
    if (!rst_out || !rst_high || g->reset.primary.phase != 3) {
        t113_gc9503_clear(g);
        return;
    }
    if (!bus_out) {
        g->observed = false;
        return;
    }
    if (!g->observed) {
        g->observed = true;
        g->clock = clock;
        g->selected = !cs_high;
        return;
    }
    if (cs_high) {
        if (g->selected && g->bits) {
            g->fault = "rgb-incomplete-spi-word";
        }
        g->selected = false;
        g->bits = g->word = 0;
    } else if (!g->selected) {
        g->selected = true;
        g->bits = g->word = 0;
    } else if (!g->clock && clock) {
        g->word = (g->word << 1) | data;
        if (++g->bits == 9) {
            if (!t113_panel_waited(now, g->reset.primary.at,
                                   F008_GC9503_RESET_FINAL_MS)) {
                g->fault = "rgb-command-before-reset-settle";
            } else {
                t113_gc9503_word(g, g->word, now);
            }
            g->bits = g->word = 0;
        }
    }
    g->clock = clock;
}

static inline const char *t113_gc9503_status(T113GC9503 *g)
{
    if (g->reset.primary.phase != 3) {
        return "rgb-reset-incomplete";
    }
    if (g->fault) {
        return g->fault;
    }
    if (!g->observed || !g->command_valid) {
        return "rgb-no-spi-command";
    }
    return g->display ? "ready" : "rgb-display-off";
}
#endif
