/* SPDX-License-Identifier: GPL-2.0-or-later */
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "qemu/hw/arm/t113_k2_panel.h"
#include "qemu/hw/arm/t113_nv3049_panel.h"

int main(int argc, char **argv)
{
    T113PanelState p = {0};
    int64_t now = 0;
    unsigned cmd, val, delay, idx = 0;
    if (argc != 2) {
        return 2;
    }
    t113_nv3049_primary(&p, true, false, now);
    if (strcmp(argv[1], "primary")) {
        t113_nv3049_primary(&p, true, true, now);
    }
    t113_panel_reset_pin(&p, &p.secondary, true, true, now, 10, 10);
    now += 10;
    t113_panel_reset_pin(&p, &p.secondary, true, false, now, 10, 10);
    now += 10;
    t113_panel_reset_pin(&p, &p.secondary, true, true, now, 10, 10);
    now += !strcmp(argv[1], "reset") ? 60 : 70;
    while (scanf("%u %u %u", &cmd, &val, &delay) == 3) {
        if (!strcmp(argv[1], "vendor") && idx == 20) {
            val ^= 1;
        }
        if (!strcmp(argv[1], "format") && idx == 157) {
            val = 0x66;
        }
        if (!strcmp(argv[1], "wake") && idx == 158) {
            delay = 1;
        }
        uint8_t bytes[] = {cmd, val};
        const char *reset = t113_nv3049_reset_problem(&p, now);
        if (!reset) {
            t113_nv3049_dcs(&p, bytes, 2, now);
        } else if (!p.fault) {
            p.fault = reset;
        }
        idx++;
        now += delay;
    }
    printf("%s count=%u digest=%08x display=%d remaining=%lld\n",
           p.fault ? p.fault : "ready", p.nv_count, p.nv_digest, p.display_on,
           (long long)(p.scanout_at - now));
    return 0;
}
