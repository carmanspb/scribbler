/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef T113_AIC_D80_H
#define T113_AIC_D80_H
/* The D80's V3 transport uses function 1 for BSP and fdrv. Function 2
 * is the BSP binding identity, not the old DC boot FIFO. */
#define D80_IRQ_ENABLE  0x00
#define D80_IRQ_PENDING 0x01
#define D80_WAKE        0x02
#define D80_FLOW        0x03
#define D80_RX_STATUS   0x04
#define D80_BYTE_MODE   0x07
#define D80_RX_FIFO     0x0f
#define D80_TX_FIFO     0x10
#define D80_FW_ADDR     0x00120000
#define D80_FW_SIZE     328720
#define D80_FW_VERSION  0x06090101
#define D80_FW_SHA256 "2ce84b41de107c43656f98899e86bc65c13afda15ca780c629aead20f3bc56ad"
static inline uint8_t d80_crc8(const uint8_t *data)
{
    uint8_t crc = 0;
    for (unsigned i = 0; i < 3; i++) {
        crc ^= data[i];
        for (unsigned bit = 0; bit < 8; bit++) {
            crc = (crc << 1) ^ ((crc & 0x80) ? 0x07 : 0);
        }
    }
    return crc;
}

#endif
