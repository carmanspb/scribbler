"""Exercise the stateful GC9503 peripheral independent of the guest test."""
import subprocess
import tempfile
from pathlib import Path
import unittest

ARM = Path(__file__).resolve().parents[2] / 'qemu/hw/arm'


class PlusPanelContractTests(unittest.TestCase):
    def test_gpio_programming_reset_and_wake(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / 'test.c'
            exe = Path(tmp) / 'test'
            source.write_text(CONTROLS)
            subprocess.run(['cc', '-std=c11', '-Wall', '-Wextra', '-Werror',
                            '-I', ARM, source, '-o', exe], check=True)
            subprocess.run([exe], check=True)


CONTROLS = r"""
#include <stdint.h>
#include <stdbool.h>
#include <stddef.h>
#include <string.h>
#include <assert.h>
#include "t113_gc9503.h"

static void word(T113GC9503 *g, unsigned value, int64_t now)
{
    t113_gc9503_observe(g, true, true, true, false, true, false, now);
    for (int bit = 8; bit >= 0; --bit) {
        bool data = value & (1 << bit);
        t113_gc9503_observe(g, true, true, true, false, false, data, now);
        t113_gc9503_observe(g, true, true, true, false, true, data, now);
    }
    t113_gc9503_observe(g, true, true, true, true, true, false, now);
}

static void setup(T113GC9503 *g)
{
    memset(g, 0, sizeof(*g));
    t113_gc9503_observe(g, true, true, true, true, true, true, 0);
    t113_gc9503_observe(g, true, false, true, true, true, true, 50);
    t113_gc9503_observe(g, true, true, true, true, true, true, 100);
}

static void program(T113GC9503 *g, bool format)
{
    const unsigned unlock[] = {0x155, 0x1aa, 0x152, 0x108, 0x100};
    word(g, 0x3a, 255);
    word(g, format ? 0x160 : 0x177, 255);
    word(g, 0xf0, 255);
    for (unsigned i = 0; i < sizeof(unlock)/sizeof(*unlock); i++)
        word(g, unlock[i], 255);
    word(g, 0xf6, 255);
    word(g, 0x15a, 255);
    word(g, 0x187, 255);
    for (unsigned i = 0xd1; i <= 0xd6; i++) {
        word(g, i, 255);
        for (unsigned j = 0; j < 52; j++)
            word(g, 0x100, 255);
    }
    word(g, 0x11, 255);
}

int main(void)
{
    T113GC9503 g;
    setup(&g);
    program(&g, true);
    word(&g, 0x29, 375);
    assert(!strcmp(t113_gc9503_status(&g), "ready"));
    t113_gc9503_observe(&g, true, false, true, true, true, true, 400);
    assert(!strcmp(t113_gc9503_status(&g), "rgb-reset-incomplete"));
    setup(&g);
    program(&g, false);
    assert(!strcmp(t113_gc9503_status(&g), "rgb-wake-before-programming"));
    setup(&g);
    program(&g, true);
    word(&g, 0x29, 300);
    assert(!strcmp(t113_gc9503_status(&g), "rgb-display-before-wake-settle"));
    setup(&g);
    word(&g, 0x3a, 150);
    assert(!strcmp(t113_gc9503_status(&g), "rgb-command-before-reset-settle"));
    return 0;
}
"""
