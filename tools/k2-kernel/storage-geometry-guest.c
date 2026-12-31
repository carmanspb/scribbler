/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Read the real guest kernel's block sysfs. Never open or write disk nodes. */
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mount.h>
#include <unistd.h>

#ifndef K2_STORAGE_PARTITIONS
#define K2_STORAGE_PARTITIONS 14
#endif
#ifndef K2_STORAGE_REPORT_DEVICES
#define K2_STORAGE_REPORT_DEVICES 0
#endif

static int line(const char *path, char *buf, size_t len)
{
    FILE *f = fopen(path, "r");
    if (!f) {
        return -1;
    }
    int ok = fgets(buf, len, f) != NULL;
    fclose(f);
    if (!ok) {
        return -1;
    }
    buf[strcspn(buf, "\r\n")] = 0;
    return 0;
}

static int partition(unsigned i)
{
    char base[128], path[160], start[32], size[32], label[128];
    snprintf(base, sizeof(base), "/sys/class/block/mmcblk0p%u/", i);
    snprintf(path, sizeof(path), "%sstart", base);
    if (line(path, start, sizeof(start))) {
        return -1;
    }
    snprintf(path, sizeof(path), "%ssize", base);
    if (line(path, size, sizeof(size))) {
        return -1;
    }
    snprintf(path, sizeof(path), "%suevent", base);
    FILE *f = fopen(path, "r");
    if (!f) {
        return -1;
    }
    label[0] = 0;
    char row[256];
    while (fgets(row, sizeof(row), f)) {
        if (!strncmp(row, "PARTNAME=", 9)) {
            row[strcspn(row, "\r\n")] = 0;
            snprintf(label, sizeof(label), "%.127s", row + 9);
        }
    }
    fclose(f);
    if (!label[0]) {
        return -1;
    }
    printf("K2_STORAGE partition=%u start=%s sectors=%s label=%s\n",
           i, start, size, label);
#if K2_STORAGE_REPORT_DEVICES
    char dev[32];
    snprintf(path, sizeof(path), "%sdev", base);
    if (line(path, dev, sizeof(dev))) {
        return -1;
    }
    printf("K2_STORAGE dev partition=%u value=%s\n", i, dev);
#endif
    return 0;
}

int main(void)
{
    setvbuf(stdout, NULL, _IONBF, 0);
    if (mount("sysfs", "/sys", "sysfs", 0, NULL)) {
        perror("mount sysfs");
        goto failure;
    }
    char sectors[32], last_partition[96];
    snprintf(last_partition, sizeof(last_partition),
             "/sys/class/block/mmcblk0p%u/uevent", K2_STORAGE_PARTITIONS);
    for (unsigned attempt = 0; attempt < 100; attempt++) {
        if (!line("/sys/class/block/mmcblk0/size", sectors, sizeof(sectors))
            && !access(last_partition, R_OK)) {
            printf("K2_STORAGE capacity=%s\n", sectors);
#if K2_STORAGE_REPORT_DEVICES
            char dev[32], logical[32];
            if (line("/sys/class/block/mmcblk0/dev", dev, sizeof(dev)) ||
                line("/sys/class/block/mmcblk0/queue/logical_block_size", logical, sizeof(logical))) {
                goto failure;
            }
            printf("K2_STORAGE disk-dev=%s logical=%s\n", dev, logical);
#endif
            for (unsigned i = 1; i <= K2_STORAGE_PARTITIONS; i++) {
                if (partition(i)) {
                    goto failure;
                }
            }
            puts("K2_STORAGE complete");
            goto wait;
        }
        usleep(100000);
    }
failure:
    puts("K2_STORAGE failure");
wait:
    while (1) {
        sleep(10);
    }
}
