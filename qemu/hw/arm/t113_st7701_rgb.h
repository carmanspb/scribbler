/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef T113_ST7701_RGB_H
#define T113_ST7701_RGB_H
#include "t113_plus_rgb.h"
#include "fixtures/provisional/f008-st7701-stock.h"

/* The register expectations are stock reference sequences, not proof that
 * the physical panel rejects every deviation. These opt-in provisional
 * contracts deliberately require the whole source-derived wake sequence. */
typedef struct T113ST7701Profile {
    const char *id;
    const T113ST7701Record *records;
    unsigned count;
    unsigned first_word_settle_ms;
} T113ST7701Profile;

#define ST7701_PROFILE(name, suffix, settle) \
    { "f008-st7701-spi-" suffix, f008_st7701_##name, \
      sizeof(f008_st7701_##name) / sizeof(f008_st7701_##name[0]), settle }
static const T113ST7701Profile t113_st7701_profiles[] = {
    ST7701_PROFILE(tjc, "tjc", 235),
    ST7701_PROFILE(lc, "lc", 185),
    ST7701_PROFILE(lc6, "lc6", 185),
    ST7701_PROFILE(dc, "dc", 185),
};
#undef ST7701_PROFILE

static inline const T113ST7701Profile *t113_st7701_profile(const char *id)
{
    for (unsigned i = 0; i < sizeof(t113_st7701_profiles) /
                            sizeof(t113_st7701_profiles[0]); i++) {
        if (!strcmp(id, t113_st7701_profiles[i].id)) {
            return &t113_st7701_profiles[i];
        }
    }
    return NULL;
}

typedef struct T113ST7701Protocol {
    unsigned record, byte;
    int64_t settled_at;
    bool display, awake;
    uint8_t page, format;
    const char *fault;
} T113ST7701Protocol;

/* Command/data tags, parameters and vendor page selection must match the
 * independently reconstructed stock sequence. Complete a record only
 * when the last required data byte has actually arrived over GPIO. */
static inline void t113_st7701_word(T113ST7701Protocol *p,
    const T113ST7701Profile *profile, unsigned word, int64_t now)
{
    if (p->fault) {
        return;
    }
    if (p->record == profile->count) {
        /* Normal display off/sleep in the default page is allowed. A
         * later reset is required to begin another initialization. */
        if (word == 0x01) {
            /* A software reset destroys the programmed controller state;
             * this strict stock-init contract requires a new hardware
             * reset and full initialization before accepting pixels. */
            memset(p, 0, sizeof(*p));
            p->fault = "st7701-software-reset-after-init";
        } else if (word == 0x28 || word == 0x10) {
            p->display = false;
        }
        return;
    }
    if (now + 1 < p->settled_at) {
        p->fault = "st7701-command-before-settle";
        return;
    }
    const T113ST7701Record *record = &profile->records[p->record];
    unsigned expected = record->bytes[p->byte] | (p->byte ? 0x100 : 0);
    if (word != expected) {
        p->fault = "st7701-wrong-command-or-parameter";
        return;
    }
    if (++p->byte != record->len) {
        return;
    }
    if (record->bytes[0] == 0xff && record->len == 6) {
        p->page = record->bytes[5];
    } else if (!p->page && record->bytes[0] == 0x3a) {
        p->format = record->bytes[1];
    } else if (!p->page && record->bytes[0] == 0x11) {
        p->awake = true;
    } else if (!p->page && record->bytes[0] == 0x29) {
        p->display = p->awake && p->format != 0;
    }
    p->byte = 0;
    p->record++;
    p->settled_at = now + record->settle_ms;
}

typedef struct T113ST7701RGB {
    T113PanelState reset;
    T113PlusRGBBus bus;
    T113ST7701Protocol protocol;
    T113PlusRGBStart start;
} T113ST7701RGB;

static inline void t113_st7701_observe(T113ST7701RGB *s,
    const T113ST7701Profile *profile, bool rst_out, bool rst_high,
    bool bus_out, bool cs_high, bool clock, bool data, int64_t now)
{
    t113_panel_reset_pin(&s->reset, &s->reset.primary, rst_out, rst_high,
                         now, 50, 50);
    if (!rst_out || !rst_high || s->reset.primary.phase != 3) {
        memset(&s->bus, 0, sizeof(s->bus));
        memset(&s->protocol, 0, sizeof(s->protocol));
        memset(&s->start, 0, sizeof(s->start));
        return;
    }
    unsigned word;
    T113PlusRGBEvent event = t113_plus_rgb_bus(&s->bus, bus_out,
                                              cs_high, clock, data, &word);
    if (event == RGB_BUS_SHORT) {
        s->protocol.fault = "rgb-incomplete-spi-word";
    } else if (event == RGB_BUS_WORD) {
        if (!t113_panel_waited(now, s->reset.primary.at,
                               profile->first_word_settle_ms)) {
            s->protocol.fault = "rgb-command-before-reset-settle";
        } else {
            t113_st7701_word(&s->protocol, profile, word, now);
        }
    }
}

static inline void t113_st7701_start(T113ST7701RGB *s,
    const T113ST7701Profile *profile, bool video, bool light, int64_t now)
{
    /* Ignore unpowered/reset board phases only until the reset has
     * actually been released. Still sample the first video/light edge. */
    if (s->reset.primary.phase == 3) {
        t113_plus_rgb_start(&s->start, video, light,
            s->protocol.record == profile->count && !s->protocol.fault,
            s->protocol.settled_at, now);
    }
}

static inline const char *t113_st7701_status(T113ST7701RGB *s,
    const T113ST7701Profile *profile)
{
    if (s->reset.primary.phase != 3) {
        return "rgb-reset-incomplete";
    }
    if (s->protocol.fault) {
        return s->protocol.fault;
    }
    if (!s->bus.observed || !s->protocol.record) {
        return "rgb-no-spi-command";
    }
    if (s->start.fault) {
        return s->start.fault;
    }
    if (s->protocol.record != profile->count || !s->protocol.display) {
        return "st7701-wake-incomplete";
    }
    if (!s->start.video || !s->start.light) {
        return "rgb-video-or-backlight-off";
    }
    return "ready";
}
#endif
