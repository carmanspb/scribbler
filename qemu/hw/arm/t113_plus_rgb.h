/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef T113_PLUS_RGB_H
#define T113_PLUS_RGB_H
#include "t113_k2_panel.h"
#include "fixtures/confirmed/f008-c13-gc9503.h"

/* F008 board transport: PB12 active-low CS, PB11 clock, PB10 data.
 * A selected rising SCL edge receives one bit. The ninth bit completes
 * a command/data word. Preserve command state outside this transport:
 * the stock serial callback toggles CS on each individual word. */
typedef struct T113PlusRGBBus {
    bool observed, selected, clock;
    unsigned bits, word;
} T113PlusRGBBus;

typedef enum T113PlusRGBEvent {
    RGB_BUS_IDLE, RGB_BUS_WORD, RGB_BUS_SHORT
} T113PlusRGBEvent;

static inline T113PlusRGBEvent t113_plus_rgb_bus(T113PlusRGBBus *b,
    bool bus_out, bool cs_high, bool clock, bool data, unsigned *word)
{
    T113PlusRGBEvent event = RGB_BUS_IDLE;

    if (!bus_out) {
        b->observed = false;
        return event;
    }
    if (!b->observed) {
        b->observed = true;
        b->clock = clock;
        b->selected = !cs_high;
        return event;
    }
    if (cs_high) {
        if (b->selected && b->bits) {
            event = RGB_BUS_SHORT;
        }
        b->selected = false;
        b->bits = b->word = 0;
    } else if (!b->selected) {
        b->selected = true;
        b->bits = b->word = 0;
    } else if (!b->clock && clock) {
        b->word = (b->word << 1) | data;
        if (++b->bits == 9) {
            *word = b->word;
            event = RGB_BUS_WORD;
            b->bits = b->word = 0;
        }
    }
    b->clock = clock;
    return event;
}

/* The ST7701 stock open flow has separate board phases after the panel
 * reports its own final command/settle completion. These are software
 * timing contracts, not electrical rail or pixel-clock measurements. */
typedef struct T113PlusRGBStart {
    bool video, light;
    int64_t video_at;
    const char *fault;
} T113PlusRGBStart;

/* D1/T113 TCON-LCD0 module clock, bus gate and reset release.
 * These are effective register-level signals, not analog clock quality. */
static inline bool t113_plus_rgb_clock_ready(uint32_t module_clock,
                                             uint32_t bus_gate_reset)
{
    return (module_clock & (1u << 31)) &&
        (bus_gate_reset & ((1u << 16) | 1u)) == ((1u << 16) | 1u);
}

static inline bool t113_plus_rgb_video_running(uint32_t global_control,
    uint32_t lcd_control, uint32_t module_clock, uint32_t bus_gate_reset)
{
    return (global_control & (1u << 31)) && (lcd_control & (1u << 31)) &&
        t113_plus_rgb_clock_ready(module_clock, bus_gate_reset);
}

static inline void t113_plus_rgb_start(T113PlusRGBStart *s, bool video,
    bool light, bool programmed, int64_t programmed_at, int64_t now)
{
    if (video && !s->video) {
        s->video_at = now;
        if (!s->fault && (!programmed ||
            !t113_panel_waited(now, programmed_at, 200))) {
            s->fault = "rgb-scanout-before-init-settle";
        }
    }
    if (!s->fault && light && !s->light && (!video ||
        !t113_panel_waited(now, s->video_at, 150))) {
        s->fault = "rgb-backlight-before-scanout-settle";
    }
    s->video = video;
    s->light = light;
}
#endif
