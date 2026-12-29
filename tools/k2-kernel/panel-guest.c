/* SPDX-License-Identifier: GPL-2.0-or-later */
/* PID 1 in a disposable ARM guest, never install on physical hardware. */
#include <fcntl.h>
#include <glob.h>
#include <linux/fb.h>
#include <linux/input.h>
#include <poll.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <sys/mount.h>
#include <unistd.h>

static const int targets[][2] = {{60,60},{419,60},{240,400},{60,739},{419,739}};

static int touch_open(void)
{
    glob_t paths = {0};
    int fd = -1;
    if (!glob("/dev/input/event*", 0, NULL, &paths)) {
        for (size_t i = 0; i < paths.gl_pathc; i++) {
            char name[128] = {0};
            fd = open(paths.gl_pathv[i], O_RDONLY | O_NONBLOCK);
            if (fd < 0) continue;
            if (ioctl(fd, EVIOCGNAME(sizeof(name)), name) >= 0 &&
                strstr(name, "Goodix")) break;
            close(fd);
            fd = -1;
        }
    }
    globfree(&paths);
    return fd;
}

static int tap(int fd, int x, int y)
{
    static int px = -1000, py = -1000;
    int seen = 0;
    for (;;) {
        struct pollfd p = {fd, POLLIN, 0};
        struct input_event e;
        if (poll(&p, 1, 15000) != 1) return 0;
        if (read(fd, &e, sizeof(e)) != sizeof(e)) continue;
        if (e.type == EV_ABS && e.code == ABS_MT_POSITION_X) px = e.value;
        if (e.type == EV_ABS && e.code == ABS_MT_POSITION_Y) py = e.value;
        if (e.type == EV_ABS && e.code == ABS_MT_TRACKING_ID) {
            if (e.value >= 0) seen = 1;
            else if (seen) return abs(px - x) < 12 && abs(py - y) < 12;
        }
    }
}

static void paint(uint8_t *mem, struct fb_fix_screeninfo *f,
                  struct fb_var_screeninfo *v, int x, int y)
{
    unsigned bytes = v->bits_per_pixel / 8;
    uint32_t pixel = ((1u << v->green.length) - 1) << v->green.offset;
    memset(mem, 0, f->smem_len);
    for (int dy = -15; dy <= 15; dy++) {
        for (int dx = -15; dx <= 15; dx++) {
            uint8_t *p = mem + (y+dy+v->yoffset)*f->line_length +
                         (x+dx+v->xoffset)*bytes;
            memcpy(p, &pixel, bytes);
        }
    }
}

int main(void)
{
    if (getpid() != 1 || mount("devtmpfs", "/dev", "devtmpfs", 0, NULL) ||
        mount("sysfs", "/sys", "sysfs", 0, NULL)) return 1;
    int console = open("/dev/console", O_RDWR);
    if (console < 0 || dup2(console, 1) < 0) return 1;
    setbuf(stdout, NULL);
    int fb = -1, input = -1;
    for (int i = 0; i < 20; i++) {
        if (fb < 0) fb = open("/dev/fb0", O_RDWR);
        if (input < 0) input = touch_open();
        if (fb >= 0 && input >= 0) break;
        usleep(200000);
    }
    struct fb_var_screeninfo v;
    struct fb_fix_screeninfo f;
    if (fb < 0 || input < 0 || ioctl(fb, FBIOGET_VSCREENINFO, &v) ||
        ioctl(fb, FBIOGET_FSCREENINFO, &f) || v.xres != 480 || v.yres != 800 ||
        (v.bits_per_pixel != 16 && v.bits_per_pixel != 32)) {
        printf("PANEL_GUEST hardware unavailable fb=%d input=%d\n", fb, input);
        goto done;
    }
    uint8_t *mem = mmap(NULL, f.smem_len, PROT_READ|PROT_WRITE, MAP_SHARED, fb, 0);
    if (mem == MAP_FAILED) goto done;
    int unblank = FB_BLANK_UNBLANK;
    ioctl(fb, FBIOBLANK, unblank);
    for (unsigned i = 0; i < sizeof(targets)/sizeof(targets[0]); i++) {
        int x = targets[i][0], y = targets[i][1];
        paint(mem, &f, &v, x, y);
        printf("PANEL_GUEST target %u %d %d\n", i+1, x, y);
        if (!tap(input, x, y)) {
            printf("PANEL_GUEST touch-failed %u\n", i+1);
            goto done;
        }
        printf("PANEL_GUEST touch %u\n", i+1);
    }
    puts("PANEL_GUEST complete");
done:
    for (;;) sleep(1);
}
