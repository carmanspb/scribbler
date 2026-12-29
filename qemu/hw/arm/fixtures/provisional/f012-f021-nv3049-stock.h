/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef F012_F021_NV3049_STOCK_H
#define F012_F021_NV3049_STOCK_H
/* Observed stock 1.1.8.9 callback sequence and waits; not silicon minima.
 * Explicit NV3049 settings from the independent stock U-Boot DTB.
 * Shared routing and physical response remain provisional hypotheses. */
#define NV3049_PROFILE "provisional-f012-f021-nv3049-stock1189"
#define NV3049_SECONDARY_HIGH_MS 10
#define NV3049_SECONDARY_LOW_MS 10
#define NV3049_SECONDARY_FINAL_MS 70 /* 20 reset + 40 open + 10 DSI enable */
#define NV3049_SW_FIRST_MS 10
#define NV3049_SW_SECOND_MS 120
#define NV3049_WAKE_MS 220
#define NV3049_DISPLAY_MS 150 /* 100 command + 50 open before video */
#define NV3049_FORMAT 0x77
/* Translation of stock 480x800, HT510/VT844, 25MHz, RGB888,
 * DSI nonburst two lanes into the mainline sun6i host registers. */
#define NV3049_DSI_LOOP_N1 49
#define NV3049_DSI_LANE_MASK 3
#define NV3049_DPHY_LANE_NUM 1
#define NV3049_DSI_VTOTAL 844
#define NV3049_DSI_VSA 4
#define NV3049_DSI_VBP 20
#define NV3049_DSI_HSA_WC 20
#define NV3049_DSI_HBP_WC 24
#define NV3049_DSI_HFP_WC 16
#define NV3049_DSI_HBLK_WC 1490
#define NV3049_DCS_COUNT 160
#define NV3049_DCS_FNV 0x4c9147e2u
#endif
