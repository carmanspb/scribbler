"""Negative controls against the same compiled panel peripheral model."""
import json
import subprocess
import tempfile
from pathlib import Path
import unittest

ARM = Path(__file__).resolve().parents[2] / 'qemu/hw/arm'


class PanelContractTests(unittest.TestCase):
    def test_confirmed_profile_is_capability_specific(self):
        folder = ARM / 'fixtures/confirmed'
        profile = json.loads((folder / 'f012-tjc-profile.json').read_text())
        self.assertEqual(profile['status'], 'confirmed')
        self.assertEqual(profile['fixture_id'], 'f012-c10-tjc-goodix-stock1183')
        self.assertEqual({item['name'] for item in profile['capabilities']},
                         {'display.optical-initialization', 'touch.coordinates-and-irq'})
        self.assertIn('wifi.driver-registration', profile['not_qualified_by_this_fixture'])
        self.assertTrue((folder / profile['physical_evidence']['artifacts']).is_file())
        self.assertTrue((folder / 'AGENTS.md').is_file())
        self.assertTrue((ARM / 'fixtures/provisional/AGENTS.md').is_file())

    def test_stateful_controls(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / 'test.c'
            exe = Path(tmp) / 'test'
            source.write_text(CONTROLS)
            subprocess.run(['cc', '-std=c11', '-Wall', '-Werror', '-Wextra',
                            '-I', ARM, source, '-o', exe], check=True)
            subprocess.run([exe], check=True)


CONTROLS = r'''
#include <stdint.h>
#include <stdbool.h>
#include <stddef.h>
#include <string.h>
#include <assert.h>
#include "t113_k2_panel.h"

static void resets(T113PanelState *p, bool secondary)
{
    t113_panel_reset_pin(p, &p->primary, true, true, 0, 50, 50);
    t113_panel_reset_pin(p, &p->primary, true, false, 50, 50, 50);
    t113_panel_reset_pin(p, &p->primary, true, true, 100, 50, 50);
    if (secondary) {
        t113_panel_reset_pin(p, &p->secondary, true, true, 120, 30, 30);
        t113_panel_reset_pin(p, &p->secondary, true, false, 150, 30, 30);
        t113_panel_reset_pin(p, &p->secondary, true, true, 180, 30, 30);
    }
}
#define DCS(time, ...) do { const uint8_t data[] = {__VA_ARGS__}; \
    t113_panel_dcs(p, data, sizeof(data), time); } while (0)
static void commands(T113PanelState *p, int delay, bool format)
{
    DCS(340, 0x01, 0x00);
    DCS(350, 0x01, 0x00);
    DCS(470, 0xff, 0x77, 1, 0, 0, 0x11);
    DCS(470, 0xd0, 0x88);
    DCS(470+delay, 0xff, 0x77, 1, 0, 0, 0x13);
    DCS(724, 0xe8, 0, 0x0e);
    DCS(724, 0xff, 0x77, 1, 0, 0, 0);
    DCS(724, 0x11, 0);
    DCS(978, 0xff, 0x77, 1, 0, 0, 0x13);
    DCS(978, 0xe8, 0, 0x0c);
    DCS(1232, 0xe8, 0, 0);
    DCS(1232, 0xff, 0x77, 1, 0, 0, 0);
    DCS(1232, 0x11, 0);
    if (format) DCS(1352, 0x3a, 0x66);
    DCS(1352, 0x29, 0);
}
static void goodix_negative_controls(void)
{
    T113GoodixState g = {0};
    t113_goodix_observe(&g, true, false, false, false, 0);
    t113_goodix_observe(&g, true, false, true, true, 20000000);
    t113_goodix_observe(&g, true, true, true, true, 21000000);
    assert(g.reset_done && !g.irq_ready);
    t113_goodix_observe(&g, true, true, true, false, 30000000);
    t113_goodix_observe(&g, true, true, true, true, 30001000);
    t113_goodix_observe(&g, true, true, false, false, 82000000);
    assert(!g.irq_ready); /* a brief low pulse cannot count time high */
    t113_goodix_observe(&g, true, true, true, false, 83000000);
    t113_goodix_observe(&g, true, true, false, false, 133000000);
    assert(g.irq_ready);
    t113_goodix_observe(&g, true, true, true, false, 140000000);
    t113_goodix_observe(&g, true, true, false, false, 140010000);
    assert(!g.irq_ready); /* early input release also invalidates sync */
    memset(&g, 0, sizeof(g));
    t113_goodix_observe(&g, true, false, true, true, 0);
    t113_goodix_observe(&g, false, false, true, true, 1000);
    t113_goodix_observe(&g, true, true, true, true, 20000000);
    assert(!g.reset_done); /* a floating reset pin did not hold low */
}
int main(void)
{
    goodix_negative_controls();
    T113PanelState state = {0}, *p = &state;
    resets(p, true);
    commands(p, 254, true);
    assert(p->display_on && !p->fault && p->scanout_at == 1666);
    t113_panel_reset_pin(p, &p->primary, true, false, 2000, 50, 50);
    assert(!p->display_on);
    memset(p, 0, sizeof(*p));
    resets(p, false);
    commands(p, 254, true);
    assert(!p->display_on && !strcmp(p->fault, "secondary-reset-incomplete"));
    memset(p, 0, sizeof(*p));
    resets(p, true);
    commands(p, 30, true);
    assert(!p->display_on && !strcmp(p->fault, "vendor-d0-before-254ms-settle"));
    memset(p, 0, sizeof(*p));
    resets(p, true);
    commands(p, 254, false);
    assert(!p->display_on && !strcmp(p->fault, "display-on-before-wake-format"));
    return 0;
}
'''
