/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef F012_TJC_STOCK_H
#define F012_TJC_STOCK_H
/* Frozen stock behavior; see evidence.md. Times are executed stock waits,
 * not independently measured silicon minima. Allow one millisecond of
 * time quantization, not shorter stock initialization sequences. */
#define F012_TJC_PROFILE "f012-c10-tjc-goodix-stock1183"
#define F012_TJC_X 480
#define F012_TJC_Y 800
#define F012_TJC_PRIMARY_PIN (4 * 32 + 13)
#define F012_TJC_SECONDARY_PIN (3 * 32 + 19)
#define F012_TJC_PRIMARY_HIGH_MS 50
#define F012_TJC_PRIMARY_LOW_MS 50
#define F012_TJC_PRIMARY_FINAL_MS 20
#define F012_TJC_SECONDARY_HIGH_MS 30
#define F012_TJC_SECONDARY_LOW_MS 30
#define F012_TJC_SECONDARY_FINAL_MS 150
#define F012_TJC_SW_RESET_FIRST_MS 10
#define F012_TJC_SW_RESET_SECOND_MS 120
#define F012_TJC_D0_WAIT_MS 254
#define F012_TJC_WAKE_WAIT_MS 254
#define F012_TJC_E8_WAIT_MS 254
#define F012_TJC_FINAL_WAKE_WAIT_MS 120
#define F012_TJC_DISPLAY_ON_WAIT_MS 314 /* 254 + 60 before scanout */
#define F012_TJC_FORMAT 0x66
#define F012_TJC_DSI_PINMUX 4
#define F012_TJC_DSI_PIXEL_DT 0x3e /* packed 24-bit RGB888 host */
#define F012_TJC_DSI_PIXEL_WC (480 * 3)
#define F012_TJC_DSI_VTOTAL 844
#define F012_TJC_DSI_LOOP_N1 49
#define F012_GOODIX_RESET_PIN (4 * 32 + 14)
#define F012_GOODIX_IRQ_PIN (4 * 32 + 15)
#define F012_GOODIX_I2C_BUS 3
#define F012_GOODIX_ADDRESS 0x14
#define F012_GOODIX_RESET_LOW_NS 10000000
#define F012_GOODIX_ADDR_SETUP_NS 100000
#define F012_GOODIX_RELEASE_WAIT_NS 5000000
#define F012_GOODIX_SYNC_LOW_NS 49000000 /* 50 ms, 1 ms clock tolerance */
#endif
