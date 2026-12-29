"""Exercise independent panel protocol and shared board transport phases."""
import subprocess
import tempfile
from pathlib import Path
import unittest

ARM = Path(__file__).resolve().parents[2] / 'qemu/hw/arm'


class ST7701RGBContractTests(unittest.TestCase):
    def test_each_panel_and_negative_board_and_protocol_controls(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / 'test.c'
            exe = Path(tmp) / 'test'
            source.write_text(CONTROLS)
            subprocess.run(['cc', '-std=c11', '-Wall', '-Werror', '-Wextra',
                            '-I', ARM, source, '-o', exe], check=True)
            subprocess.run([exe], check=True)


CONTROLS = r"""
#include <stdint.h>
#include <stdbool.h>
#include <stddef.h>
#include <string.h>
#include <assert.h>
#include "t113_st7701_rgb.h"

static void send_word(T113ST7701RGB *s, const T113ST7701Profile *p,
                      unsigned value, int64_t now)
{
    t113_st7701_observe(s, p, true, true, true, false, true, false, now);
    for (int bit = 8; bit >= 0; --bit) {
        bool data = value & (1 << bit);
        t113_st7701_observe(s, p, true, true, true, false, false, data, now);
        t113_st7701_observe(s, p, true, true, true, false, true, data, now);
    }
    t113_st7701_observe(s, p, true, true, true, true, true, false, now);
}

static void reset(T113ST7701RGB *s, const T113ST7701Profile *p, bool low)
{
    memset(s, 0, sizeof(*s));
    t113_st7701_observe(s, p, true, true, true, true, true, true, 0);
    if (low) {
        t113_st7701_observe(s, p, true, false, true, true, true, true, 50);
    }
    t113_st7701_observe(s, p, true, true, true, true, true, true, 100);
}

static int64_t program(T113ST7701RGB *s, const T113ST7701Profile *p,
                       bool corrupt, bool early)
{
    int64_t now = 100 + p->first_word_settle_ms;
    for (unsigned i = 0; i < p->count; i++) {
        const T113ST7701Record *r = &p->records[i];
        for (unsigned b = 0; b < r->len; b++) {
            unsigned word = r->bytes[b] | (b ? 0x100 : 0);
            if (corrupt && i == 5 && b == 1) {
                word ^= 1;
            }
            send_word(s, p, word, now);
        }
        if (!early) {
            now += r->settle_ms;
        }
    }
    return now;
}

int main(void)
{
    for (unsigned i = 0; i < sizeof(t113_st7701_profiles) /
                            sizeof(t113_st7701_profiles[0]); i++) {
        T113ST7701RGB s;
        const T113ST7701Profile *p = &t113_st7701_profiles[i];
        reset(&s, p, true);
        int64_t end = program(&s, p, false, false);
        t113_st7701_start(&s, p, true, false, end + 200);
        t113_st7701_start(&s, p, true, true, end + 350);
        assert(!strcmp(t113_st7701_status(&s, p), "ready"));

        /* A tagged data byte 0x01 is not a DCS reset command. */
        send_word(&s, p, 0x101, end + 399);
        assert(!strcmp(t113_st7701_status(&s, p), "ready"));
        send_word(&s, p, 0x01, end + 400);
        assert(!strcmp(t113_st7701_status(&s, p),
                       "st7701-software-reset-after-init"));
        assert(!s.protocol.record && !s.protocol.awake &&
               !s.protocol.display && !s.protocol.format);
        reset(&s, p, true);
        end = program(&s, p, false, false);
        t113_st7701_start(&s, p, true, false, end + 200);
        t113_st7701_start(&s, p, true, true, end + 350);
        assert(!strcmp(t113_st7701_status(&s, p), "ready"));

        reset(&s, p, false);
        program(&s, p, false, false);
        assert(!strcmp(t113_st7701_status(&s, p), "rgb-reset-incomplete"));

        reset(&s, p, true);
        program(&s, p, true, false);
        assert(!strcmp(t113_st7701_status(&s, p),
                       "st7701-wrong-command-or-parameter"));

        reset(&s, p, true);
        program(&s, p, false, true);
        assert(!strcmp(t113_st7701_status(&s, p),
                       "st7701-command-before-settle"));

        reset(&s, p, true);
        end = program(&s, p, false, false);
        t113_st7701_start(&s, p, true, false, end + 100);
        assert(!strcmp(t113_st7701_status(&s, p),
                       "rgb-scanout-before-init-settle"));

        reset(&s, p, true);
        end = program(&s, p, false, false);
        t113_st7701_start(&s, p, true, false, end + 200);
        t113_st7701_start(&s, p, true, true, end + 220);
        assert(!strcmp(t113_st7701_status(&s, p),
                       "rgb-backlight-before-scanout-settle"));

        /* A TCON enable is not scanout when any CCU element is off.
         * Releasing the gate after the backlight cannot fake 150 ms. */
        for (unsigned gate = 0; gate < 3; gate++) {
            reset(&s, p, true);
            end = program(&s, p, false, false);
            uint32_t module = gate == 0 ? 0 : (1u << 31);
            uint32_t bgr = gate == 1 ? (1u << 16) :
                           gate == 2 ? 1u : (1u << 16) | 1u;
            bool video = t113_plus_rgb_video_running(
                1u << 31, 1u << 31, module, bgr);
            assert(!video);
            t113_st7701_start(&s, p, video, false, end + 200);
            t113_st7701_start(&s, p, video, true, end + 350);
            video = t113_plus_rgb_video_running(
                1u << 31, 1u << 31, 1u << 31, (1u << 16) | 1u);
            assert(video);
            t113_st7701_start(&s, p, video, true, end + 350);
            assert(!strcmp(t113_st7701_status(&s, p),
                           "rgb-backlight-before-scanout-settle"));
        }

        /* A gate interruption before the light rises restarts the timer. */
        reset(&s, p, true);
        end = program(&s, p, false, false);
        t113_st7701_start(&s, p, true, false, end + 200);
        t113_st7701_start(&s, p, false, false, end + 350);
        t113_st7701_start(&s, p, true, false, end + 550);
        t113_st7701_start(&s, p, true, true, end + 560);
        assert(!strcmp(t113_st7701_status(&s, p),
                       "rgb-backlight-before-scanout-settle"));
    }
    return 0;
}
"""
