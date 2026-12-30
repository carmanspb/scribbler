/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef T113_PANEL_VMSTATE_H
#define T113_PANEL_VMSTATE_H

/* Opt-in contract snapshot state. IDs are immutable migration ABI: append
 * new reasons, never renumber. Do not serialise host pointer values or
 * infer readiness from restored GPIO registers. */
static const char *const panel_migration_reasons[] = {
    NULL,
    "display-on-before-wake-format",
    "dsi-header-ecc",
    "dsi-long-packet-crc-or-length",
    "dsi-video-start-before-display-on",
    "dsi-video-start-before-display-settle",
    "empty-dcs-packet",
    "final-sleep-out-before-120ms-settle",
    "first-sleep-out-before-254ms-settle",
    "nv3049-command-packet-length",
    "nv3049-primary-reset-incomplete",
    "nv3049-secondary-reset-or-stock-settle",
    "nv3049-sleep-out-order",
    "nv3049-sleep-out-settle",
    "nv3049-software-reset-missing",
    "nv3049-software-reset-settle",
    "nv3049-unexpected-post-initialization-command",
    "nv3049-vendor-sequence-or-display-on",
    "nv3049-wrong-panel-pixel-format",
    "primary-reset-incomplete",
    "rgb-backlight-before-scanout-settle",
    "rgb-command-before-reset-settle",
    "rgb-display-before-wake-settle",
    "rgb-incomplete-spi-word",
    "rgb-parameter-framing",
    "rgb-scanout-before-init-settle",
    "rgb-wake-before-programming",
    "secondary-reset-incomplete",
    "sleep-out-order",
    "software-reset-missing",
    "software-reset-settle",
    "st7701-command-before-settle",
    "st7701-software-reset-after-init",
    "st7701-wrong-command-or-parameter",
    "vendor-d0-before-254ms-settle",
    "vendor-e8-before-254ms-settle",
    "vendor-power-order",
    "vendor-wake-order",
    "wrong-panel-pixel-format",
};

static bool panel_reason_save(QEMUFile *f, void *pv, size_t size,
                              const VMStateField *field, JSONWriter *vmdesc,
                              Error **errp)
{
    const char *reason = *(const char **)pv;
    for (unsigned i = 0; i < ARRAY_SIZE(panel_migration_reasons); i++) {
        if ((!reason && !i) || (reason && i &&
            !strcmp(reason, panel_migration_reasons[i]))) {
            qemu_put_be16(f, i);
            return true;
        }
    }
    error_setg(errp, "unrecognised panel migration reason");
    return false;
}

static bool panel_reason_load(QEMUFile *f, void *pv, size_t size,
                              const VMStateField *field, Error **errp)
{
    unsigned i = qemu_get_be16(f);
    if (i >= ARRAY_SIZE(panel_migration_reasons)) {
        error_setg(errp, "invalid panel migration reason ID %u", i);
        return false;
    }
    *(const char **)pv = panel_migration_reasons[i];
    return true;
}

static const VMStateInfo vmstate_info_panel_reason = {
    .name = "panel-reason-id",
    .load = panel_reason_load,
    .save = panel_reason_save,
};
#define VMSTATE_PANEL_REASON(f, s) \
    VMSTATE_SINGLE(f, s, 0, vmstate_info_panel_reason, const char *)

static const VMStateDescription vmstate_panel_reset = {
    .name = "panel_reset",
    .version_id = 1,
    .minimum_version_id = 1,
    .fields = (const VMStateField[]) {
        VMSTATE_UINT32(phase, T113PanelReset),
        VMSTATE_BOOL(driven, T113PanelReset),
        VMSTATE_BOOL(high, T113PanelReset),
        VMSTATE_INT64(at, T113PanelReset),
        VMSTATE_END_OF_LIST()
    },
};

static const VMStateDescription vmstate_panel_protocol = {
    .name = "panel_protocol",
    .version_id = 1,
    .minimum_version_id = 1,
    .fields = (const VMStateField[]) {
        VMSTATE_STRUCT(primary, T113PanelState, 0, vmstate_panel_reset, T113PanelReset),
        VMSTATE_STRUCT(secondary, T113PanelState, 0, vmstate_panel_reset, T113PanelReset),
        VMSTATE_UINT8(page, T113PanelState),
        VMSTATE_UINT8(format, T113PanelState),
        VMSTATE_UINT32(wake_stage, T113PanelState),
        VMSTATE_UINT32(software_resets, T113PanelState),
        VMSTATE_UINT32(nv_count, T113PanelState),
        VMSTATE_UINT32(nv_digest, T113PanelState),
        VMSTATE_BOOL(power_programmed, T113PanelState),
        VMSTATE_BOOL(display_on, T113PanelState),
        VMSTATE_INT64(next_command_at, T113PanelState),
        VMSTATE_INT64(scanout_at, T113PanelState),
        VMSTATE_PANEL_REASON(fault, T113PanelState),
        VMSTATE_PANEL_REASON(wait_reason, T113PanelState),
        VMSTATE_END_OF_LIST()
    },
};

static const VMStateDescription vmstate_panel_rgb_bus = {
    .name = "panel_rgb_bus",
    .version_id = 1,
    .minimum_version_id = 1,
    .fields = (const VMStateField[]) {
        VMSTATE_BOOL(observed, T113PlusRGBBus),
        VMSTATE_BOOL(selected, T113PlusRGBBus),
        VMSTATE_BOOL(clock, T113PlusRGBBus),
        VMSTATE_UINT32(bits, T113PlusRGBBus),
        VMSTATE_UINT32(word, T113PlusRGBBus),
        VMSTATE_END_OF_LIST()
    },
};

static const VMStateDescription vmstate_panel_gc9503 = {
    .name = "panel_gc9503",
    .version_id = 1,
    .minimum_version_id = 1,
    .fields = (const VMStateField[]) {
        VMSTATE_STRUCT(reset, T113GC9503, 0, vmstate_panel_protocol, T113PanelState),
        VMSTATE_STRUCT(bus, T113GC9503, 0, vmstate_panel_rgb_bus, T113PlusRGBBus),
        VMSTATE_BOOL(command_valid, T113GC9503),
        VMSTATE_UINT32(count, T113GC9503),
        VMSTATE_UINT32(gamma, T113GC9503),
        VMSTATE_UINT8(cmd, T113GC9503),
        VMSTATE_UINT8_ARRAY(params, T113GC9503, 65),
        VMSTATE_BOOL(format, T113GC9503),
        VMSTATE_BOOL(unlocked, T113GC9503),
        VMSTATE_BOOL(power, T113GC9503),
        VMSTATE_BOOL(awake, T113GC9503),
        VMSTATE_BOOL(display, T113GC9503),
        VMSTATE_INT64(wake_at, T113GC9503),
        VMSTATE_PANEL_REASON(fault, T113GC9503),
        VMSTATE_END_OF_LIST()
    },
};

static const VMStateDescription vmstate_panel_st7701_protocol = {
    .name = "panel_st7701_protocol",
    .version_id = 1,
    .minimum_version_id = 1,
    .fields = (const VMStateField[]) {
        VMSTATE_UINT32(record, T113ST7701Protocol),
        VMSTATE_UINT32(byte, T113ST7701Protocol),
        VMSTATE_INT64(settled_at, T113ST7701Protocol),
        VMSTATE_BOOL(display, T113ST7701Protocol),
        VMSTATE_BOOL(awake, T113ST7701Protocol),
        VMSTATE_UINT8(page, T113ST7701Protocol),
        VMSTATE_UINT8(format, T113ST7701Protocol),
        VMSTATE_PANEL_REASON(fault, T113ST7701Protocol),
        VMSTATE_END_OF_LIST()
    },
};

static const VMStateDescription vmstate_panel_rgb_start = {
    .name = "panel_rgb_start",
    .version_id = 1,
    .minimum_version_id = 1,
    .fields = (const VMStateField[]) {
        VMSTATE_BOOL(video, T113PlusRGBStart),
        VMSTATE_BOOL(light, T113PlusRGBStart),
        VMSTATE_INT64(video_at, T113PlusRGBStart),
        VMSTATE_PANEL_REASON(fault, T113PlusRGBStart),
        VMSTATE_END_OF_LIST()
    },
};

static const VMStateDescription vmstate_panel_st7701 = {
    .name = "panel_st7701",
    .version_id = 1,
    .minimum_version_id = 1,
    .fields = (const VMStateField[]) {
        VMSTATE_STRUCT(reset, T113ST7701RGB, 0, vmstate_panel_protocol, T113PanelState),
        VMSTATE_STRUCT(bus, T113ST7701RGB, 0, vmstate_panel_rgb_bus, T113PlusRGBBus),
        VMSTATE_STRUCT(protocol, T113ST7701RGB, 0, vmstate_panel_st7701_protocol, T113ST7701Protocol),
        VMSTATE_STRUCT(start, T113ST7701RGB, 0, vmstate_panel_rgb_start, T113PlusRGBStart),
        VMSTATE_END_OF_LIST()
    },
};

static const VMStateDescription vmstate_panel_goodix_reset = {
    .name = "panel_goodix_reset",
    .version_id = 1,
    .minimum_version_id = 1,
    .fields = (const VMStateField[]) {
        VMSTATE_BOOL(reset_low, T113GoodixState),
        VMSTATE_BOOL(address_high, T113GoodixState),
        VMSTATE_BOOL(reset_done, T113GoodixState),
        VMSTATE_BOOL(sync_low, T113GoodixState),
        VMSTATE_BOOL(irq_ready, T113GoodixState),
        VMSTATE_INT64(reset_at, T113GoodixState),
        VMSTATE_INT64(address_at, T113GoodixState),
        VMSTATE_INT64(sync_at, T113GoodixState),
        VMSTATE_END_OF_LIST()
    },
};

static const VMStateDescription vmstate_panel_goodix_chip = {
    .name = "panel_goodix_chip",
    .version_id = 1,
    .minimum_version_id = 1,
    .fields = (const VMStateField[]) {
        VMSTATE_UINT16(reg, T113TouchState),
        VMSTATE_UINT32(byte, T113TouchState),
        VMSTATE_UINT8_ARRAY(mem, T113TouchState, 0x200),
        VMSTATE_INT32(ax, T113TouchState),
        VMSTATE_INT32(ay, T113TouchState),
        VMSTATE_BOOL(down, T113TouchState),
        VMSTATE_BOOL(was_down, T113TouchState),
        VMSTATE_UINT32(posted, T113TouchState),
        VMSTATE_UINT32(taken, T113TouchState),
        VMSTATE_TIMER_PTR(report, T113TouchState),
        VMSTATE_TIMER_PTR(pulse, T113TouchState),
        VMSTATE_END_OF_LIST()
    },
};

/* Profile identity is part of machine configuration, not carried as a
 * process-local pointer. Reject a snapshot opened under a different profile. */
static uint8_t t113_panel_profile_id(T113State *s)
{
    if (!s->panel_contract) {
        return 0;
    }
    if (s->panel_gc9503) {
        return 1;
    }
    if (s->nv3049_contract) {
        return 2;
    }
    if (s->panel_st7701) {
        const char *id = s->panel_st7701->id;
        if (!strcmp(id, "f008-st7701-spi-dc")) {
            return 4;
        }
        if (!strcmp(id, "f008-st7701-spi-tjc")) {
            return 5;
        }
        if (!strcmp(id, "f008-st7701-spi-lc")) {
            return 6;
        }
        if (!strcmp(id, "f008-st7701-spi-lc6")) {
            return 7;
        }
        g_assert_not_reached();
    }
    return 3; /* confirmed F012 TJC */
}

static bool t113_panel_vmstate_needed(void *opaque)
{
    return ((T113State *)opaque)->panel_contract;
}

static bool t113_panel_vmstate_prepare(void *opaque, Error **errp)
{
    T113State *s = opaque;
    s->panel_migration_profile = t113_panel_profile_id(s);
    return true;
}

static bool t113_panel_vmstate_pre_load(void *opaque, Error **errp)
{
    T113State *s = opaque;
    s->panel_migration_seen = false;
    return t113_panel_vmstate_prepare(opaque, errp);
}

static bool t113_panel_vmstate_loaded(void *opaque, int version, Error **errp)
{
    T113State *s = opaque;
    const T113ST7701Profile *p = s->panel_st7701;
    T113ST7701Protocol *proto = &s->st7701.protocol;
    /* Validate indices before accepting data that the next GPIO command
     * will use to access fixed-size protocol tables. */
    if (s->gc9503.count > sizeof(s->gc9503.params) ||
        s->gc9503.bus.bits > 8 || s->st7701.bus.bits > 8 ||
        (p && (proto->record > p->count ||
            (proto->record < p->count &&
             proto->byte >= p->records[proto->record].len) ||
            (proto->record == p->count && proto->byte)))) {
        error_setg(errp, "invalid restored panel protocol indices");
        return false;
    }
    s->panel_migration_seen = true;
    return true;
}

static bool t113_panel_vmstate_post_load(void *opaque, int version, Error **errp)
{
    T113State *s = opaque;
    if (s->panel_contract && !s->panel_migration_seen) {
        error_setg(errp, "snapshot lacks opt-in panel contract state; cold boot required");
        return false;
    }
    return true;
}

static const VMStateDescription vmstate_t113_panel_contract = {
    .name = "creality-t113/panel-contract",
    .version_id = 1,
    .minimum_version_id = 1,
    .needed = t113_panel_vmstate_needed,
    .pre_save_errp = t113_panel_vmstate_prepare,
    .post_load_errp = t113_panel_vmstate_loaded,
    .fields = (const VMStateField[]) {
        VMSTATE_UINT8_EQUAL(panel_migration_profile, T113State),
        VMSTATE_UINT32_ARRAY(dsi_regs, T113State, 0x2000 / 4),
        VMSTATE_STRUCT(panel_state, T113State, 0, vmstate_panel_protocol, T113PanelState),
        VMSTATE_STRUCT(gc9503, T113State, 0, vmstate_panel_gc9503, T113GC9503),
        VMSTATE_STRUCT(st7701, T113State, 0, vmstate_panel_st7701, T113ST7701RGB),
        VMSTATE_STRUCT(goodix_state, T113State, 0, vmstate_panel_goodix_reset, T113GoodixState),
        VMSTATE_STRUCT_POINTER(contract_touch, T113State, vmstate_panel_goodix_chip, T113TouchState),
        VMSTATE_END_OF_LIST()
    },
};

#undef VMSTATE_PANEL_REASON
#endif
