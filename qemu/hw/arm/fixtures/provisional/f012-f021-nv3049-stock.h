/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef F012_F021_NV3049_STOCK_H
#define F012_F021_NV3049_STOCK_H
/* Observed stock 1.1.8.9 callback sequence and waits; not silicon minima.
 * The stock default DT identifies TJC, so the NV-specific video-mode timing
 * is not frozen here. Shared routing remains a provisional hypothesis. */
#define NV3049_PROFILE "provisional-f012-f021-nv3049-stock1189"
#define NV3049_SECONDARY_HIGH_MS 10
#define NV3049_SECONDARY_LOW_MS 10
#define NV3049_SECONDARY_FINAL_MS 70 /* 20 reset + 40 open + 10 DSI enable */
#define NV3049_SW_FIRST_MS 10
#define NV3049_SW_SECOND_MS 120
#define NV3049_WAKE_MS 220
#define NV3049_DISPLAY_MS 150 /* 100 command + 50 open before video */
#define NV3049_FORMAT 0x77
#define NV3049_DCS_COUNT 160
#define NV3049_DCS_FNV 0x4c9147e2u
#endif
