/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef T113_NV3049_PANEL_H
#define T113_NV3049_PANEL_H
/* Dedicated provisional NV3049 panel protocol. Shared board wiring,
 * transport packet validation and GT911 remain outside this layer. */
static inline void t113_nv3049_dcs(T113PanelState *p, const uint8_t *data,
                                    unsigned len, int64_t now)
{
    if (p->fault) {
        return;
    }
    if (len != 2) {
        p->fault = "nv3049-command-packet-length";
        return;
    }
    if (now + 1 < p->next_command_at) {
        p->fault = p->wait_reason;
        return;
    }
    uint8_t cmd = data[0], val = data[1];
    unsigned i = p->nv_count++;
    if (!i) {
        p->nv_digest = 2166136261u;
    }
    p->nv_digest = (p->nv_digest ^ cmd) * 16777619u;
    p->nv_digest = (p->nv_digest ^ val) * 16777619u;
    if (i < 2) {
        if (cmd != 0x01 || val != 0x00) {
            p->fault = "nv3049-software-reset-missing";
            return;
        }
        p->next_command_at = now + (i == 0 ? NV3049_SW_FIRST_MS : NV3049_SW_SECOND_MS);
        p->wait_reason = "nv3049-software-reset-settle";
    } else if (i == NV3049_DCS_COUNT - 3) {
        p->format = val;
        if (cmd != 0x3a || val != NV3049_FORMAT) {
            p->fault = "nv3049-wrong-panel-pixel-format";
        }
    } else if (i == NV3049_DCS_COUNT - 2) {
        if (cmd != 0x11 || val || p->format != NV3049_FORMAT) {
            p->fault = "nv3049-sleep-out-order";
            return;
        }
        p->wake_stage = 1;
        p->next_command_at = now + NV3049_WAKE_MS;
        p->wait_reason = "nv3049-sleep-out-settle";
    } else if (i == NV3049_DCS_COUNT - 1) {
        if (cmd != 0x29 || val || p->wake_stage != 1 || p->nv_digest != NV3049_DCS_FNV) {
            p->fault = "nv3049-vendor-sequence-or-display-on";
            return;
        }
        p->display_on = true;
        p->scanout_at = now + NV3049_DISPLAY_MS;
    } else if (i >= NV3049_DCS_COUNT) {
        if (cmd == 0x28 || cmd == 0x10) {
            p->display_on = false;
        } else {
            p->fault = "nv3049-unexpected-post-initialization-command";
        }
    }
}
#endif
