/* Isolated ARM guest: real V4L2/CDC drivers, no physical printer control. */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <glob.h>
#include <limits.h>
#include <linux/videodev2.h>
#include <poll.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <sys/mount.h>
#include <termios.h>
#include <time.h>
#include <unistd.h>

#define FRAMES 180
#define QUERIES 120
#define REQUIRE(expr) do { if (!(expr)) { perror(#expr); return 1; } } while (0)

struct serial_result {
    int fd;
    unsigned replies;
    unsigned errors;
    uint64_t max_us, first_reply, last_reply;
};

static uint64_t now_us(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000000 + ts.tv_nsec / 1000;
}

static uint16_t crc16(const uint8_t *p, size_t n)
{
    uint16_t crc = 0xffff;
    while (n--) {
        unsigned d = *p++ ^ (crc & 255);
        d ^= (d & 15) << 4;
        crc = (uint16_t)(((d << 8) | (crc >> 8)) ^ (d >> 4) ^ (d << 3));
    }
    return crc;
}

static void seal(uint8_t *p, size_t n)
{
    uint16_t crc = crc16(p, n - 3);
    p[n - 3] = crc >> 8;
    p[n - 2] = crc & 255;
    p[n - 1] = 0x7e;
}

/* Synthetic identify-format message exchange. The host responds with fixed
 * bytes, not a Cartographer device dictionary or its firmware. */
static void query(uint8_t *p, unsigned seq)
{
    uint8_t body[] = {8, 0x10 | (seq & 15), 1, 0, 40, 0, 0, 0};
    memcpy(p, body, sizeof(body));
    seal(p, sizeof(body));
}

static int valid_response(const uint8_t *p, unsigned seq)
{
    uint8_t expected[48] = {48, 0x10 | (seq & 15), 0, 0, 40};
    for (unsigned i = 0; i < 40; ++i)
        expected[5 + i] = i;
    seal(expected, sizeof(expected));
    return !memcmp(expected, p, sizeof(expected));
}

static void *serial_work(void *arg)
{
    struct serial_result *r = arg;
    for (unsigned i = 0; i < QUERIES; ++i) {
        uint8_t tx[8], rx[48];
        uint64_t start = now_us(), deadline = start + 600000;
        size_t sent = 0, have = 0;
        query(tx, i);
        while (sent < sizeof(tx) && now_us() < deadline) {
            struct pollfd p = {.fd = r->fd, .events = POLLOUT};
            int ready = poll(&p, 1, 30);
            if (ready < 0 && errno == EINTR) continue;
            if (ready < 0 || p.revents & (POLLERR | POLLHUP | POLLNVAL)) break;
            if (!ready) continue;
            ssize_t n = write(r->fd, tx + sent, sizeof(tx) - sent);
            if (n < 0 && (errno == EAGAIN || errno == EINTR)) continue;
            if (n <= 0) break;
            sent += n;
        }
        while (sent == sizeof(tx) && have < sizeof(rx) && now_us() < deadline) {
            struct pollfd p = {.fd = r->fd, .events = POLLIN};
            int ready = poll(&p, 1, 30);
            if (ready < 0 && errno == EINTR) continue;
            if (ready < 0 || p.revents & (POLLERR | POLLHUP | POLLNVAL)) break;
            if (!ready) continue;
            ssize_t n = read(r->fd, rx + have, sizeof(rx) - have);
            if (n < 0 && (errno == EAGAIN || errno == EINTR)) continue;
            if (n <= 0) break;
            have += n;
        }
        if (have != sizeof(rx) || !valid_response(rx, i + 1)) {
            ++r->errors;
            break;
        }
        ++r->replies;
        r->last_reply = now_us();
        if (!r->first_reply) r->first_reply = r->last_reply;
        uint64_t elapsed = r->last_reply - start;
        if (elapsed > r->max_us) r->max_us = elapsed;
        usleep(95000);
    }
    printf("CDC replies=%u errors=%u max_us=%llu\n", r->replies, r->errors,
           (unsigned long long)r->max_us);
    return NULL;
}

static int read_text(const char *path, char *out, size_t size)
{
    FILE *f = fopen(path, "r");
    if (!f) return 0;
    int ok = fgets(out, (int)size, f) != NULL;
    fclose(f);
    if (ok) out[strcspn(out, "\r\n")] = 0;
    return ok;
}

/* Match physical controller paths and port numbers, not variable USB bus IDs.
 * VID/PID below are the actual synthetic Scribbler devices, not physical
 * Creality/Cartographer identities. */
static int usb_route(const char *link, const char *controller, const char *port,
                     const char *vid, const char *pid)
{
    char path[PATH_MAX], file[PATH_MAX], vendor[32], product[32], devpath[32];
    if (!realpath(link, path) || !strstr(path, controller)) return 0;
    for (;;) {
        if (snprintf(file, sizeof(file), "%s/idVendor", path) >= (int)sizeof(file)) return 0;
        if (read_text(file, vendor, sizeof(vendor))) {
            if (snprintf(file, sizeof(file), "%s/idProduct", path) >= (int)sizeof(file) ||
                !read_text(file, product, sizeof(product)) ||
                strcmp(vendor, vid) || strcmp(product, pid)) return 0;
            if (snprintf(file, sizeof(file), "%s/devpath", path) >= (int)sizeof(file)) return 0;
            return read_text(file, devpath, sizeof(devpath)) && !strcmp(devpath, port);
        }
        char *slash = strrchr(path, '/');
        if (!slash || slash == path) return 0;
        *slash = 0;
    }
}

static int open_camera(void)
{
    glob_t paths = {0};
    if (glob("/sys/class/video4linux/video*", 0, NULL, &paths)) return -1;
    int fd = -1;
    for (size_t i = 0; i < paths.gl_pathc; ++i) {
        const char *path = paths.gl_pathv[i];
        if (!usb_route(path, "/4101000.usb/", "1", "1d6b", "0102")) continue;
        char dev[128];
        snprintf(dev, sizeof(dev), "/dev/%s", strrchr(path, '/') + 1);
        int x = open(dev, O_RDWR | O_NONBLOCK | O_CLOEXEC);
        if (x < 0) continue;
        struct v4l2_capability cap = {0};
        if (ioctl(x, VIDIOC_QUERYCAP, &cap) < 0 ||
            !(cap.device_caps & V4L2_CAP_VIDEO_CAPTURE) || !(cap.device_caps & V4L2_CAP_STREAMING)) {
            close(x);
            continue;
        }
        struct v4l2_fmtdesc fmt = {.type = V4L2_BUF_TYPE_VIDEO_CAPTURE};
        int h264 = 0;
        while (ioctl(x, VIDIOC_ENUM_FMT, &fmt) == 0) {
            if (fmt.pixelformat == V4L2_PIX_FMT_H264) h264 = 1;
            ++fmt.index;
        }
        if (!h264) { close(x); continue; }
        if (fd >= 0) { close(x); close(fd); fd = -1; break; }
        fd = x;
    }
    globfree(&paths);
    return fd;
}

static int open_serial(void)
{
    if (!usb_route("/sys/class/tty/ttyACM0", "/4200000.usb/", "1.1", "1a86", "55d3"))
        return -1;
    int fd = open("/dev/ttyACM0", O_RDWR | O_NOCTTY | O_NONBLOCK | O_CLOEXEC);
    if (fd < 0) return -1;
    struct termios term;
    if (tcgetattr(fd, &term) < 0) goto fail;
    cfmakeraw(&term);
    term.c_cflag |= CLOCAL | CREAD;
    term.c_cflag &= ~HUPCL;
    cfsetispeed(&term, B230400);
    cfsetospeed(&term, B230400);
    if (tcsetattr(fd, TCSANOW, &term) < 0) goto fail;
    return fd;
fail:
    close(fd);
    return -1;
}

static int h264_slice(const uint8_t *p, size_t n)
{
    for (size_t i = 0; i + 4 < n; ++i)
        if (!p[i] && !p[i+1] && (p[i+2] == 1 || (!p[i+2] && p[i+3] == 1))) {
            unsigned nal = p[i + (p[i+2] == 1 ? 3 : 4)] & 31;
            if (nal == 1 || nal == 5) return 1;
        }
    return 0;
}

static int dt_log2(const char *path)
{
    unsigned char value[4];
    FILE *f = fopen(path, "rb");
    if (!f) return -1;
    int ok = fread(value, 1, sizeof(value), f) == sizeof(value);
    fclose(f);
    if (!ok || value[0] || value[1] || value[2]) return -1;
    return value[3];
}

static void policy(void)
{
    const char *chamber = "/sys/bus/platform/devices/4101000.usb/of_node/";
    const char *regular = "/sys/bus/platform/devices/4200000.usb/of_node/";
    char camera_marker[128], regular_marker[128], camera_log2[128], regular_log2[128];
    snprintf(camera_marker, sizeof(camera_marker), "%sk2,chamber-camera", chamber);
    snprintf(regular_marker, sizeof(regular_marker), "%sk2,chamber-camera", regular);
    snprintf(camera_log2, sizeof(camera_log2), "%sk2,log2-irq-threshold", chamber);
    snprintf(regular_log2, sizeof(regular_log2), "%sk2,log2-irq-threshold", regular);
    printf("USB_POLICY chamber_marker=%d regular_marker=%d chamber_log2=%d regular_log2=%d\n",
           access(camera_marker, F_OK) == 0, access(regular_marker, F_OK) == 0,
           dt_log2(camera_log2), dt_log2(regular_log2));
}

static void interrupts(const char *tag)
{
    printf("IRQ_SAMPLE %s monotonic_us=%llu\n", tag, (unsigned long long)now_us());
    FILE *f = fopen("/proc/interrupts", "r");
    char line[1024];
    if (!f) return;
    while (fgets(line, sizeof(line), f))
        if (strstr(line, "ehci_hcd:usb")) fputs(line, stdout);
    fclose(f);
}

static int exercise(int camera, int serial)
{
    struct v4l2_format fmt = {.type = V4L2_BUF_TYPE_VIDEO_CAPTURE};
    fmt.fmt.pix.width = 1920;
    fmt.fmt.pix.height = 1080;
    fmt.fmt.pix.pixelformat = V4L2_PIX_FMT_H264;
    REQUIRE(ioctl(camera, VIDIOC_S_FMT, &fmt) == 0);
    REQUIRE(fmt.fmt.pix.width == 1920 && fmt.fmt.pix.height == 1080 &&
            fmt.fmt.pix.pixelformat == V4L2_PIX_FMT_H264);
    struct v4l2_streamparm param = {.type = fmt.type};
    param.parm.capture.timeperframe = (struct v4l2_fract){1, 15};
    REQUIRE(ioctl(camera, VIDIOC_S_PARM, &param) == 0);
    REQUIRE(param.parm.capture.timeperframe.numerator == 1 &&
            param.parm.capture.timeperframe.denominator == 15);
    printf("H264 1920x1080 1/15\n");
    struct v4l2_requestbuffers req = {.count = 5, .type = fmt.type, .memory = V4L2_MEMORY_MMAP};
    REQUIRE(ioctl(camera, VIDIOC_REQBUFS, &req) == 0 && req.count >= 2 && req.count <= 16);
    void *maps[16] = {0};
    size_t sizes[16] = {0};
    for (unsigned i = 0; i < req.count; ++i) {
        struct v4l2_buffer b = {.index = i, .type = req.type, .memory = req.memory};
        REQUIRE(ioctl(camera, VIDIOC_QUERYBUF, &b) == 0);
        sizes[i] = b.length;
        maps[i] = mmap(NULL, b.length, PROT_READ | PROT_WRITE, MAP_SHARED, camera, b.m.offset);
        REQUIRE(maps[i] != MAP_FAILED && ioctl(camera, VIDIOC_QBUF, &b) == 0);
    }
    int type = req.type;
    REQUIRE(ioctl(camera, VIDIOC_STREAMON, &type) == 0);
    interrupts("before");
    pthread_t thread;
    struct serial_result cdc = {.fd = serial};
    uint64_t start = now_us();
    REQUIRE(pthread_create(&thread, NULL, serial_work, &cdc) == 0);
    printf("USB_CONCURRENT_START\n");
    unsigned total = 0, clean = 0, errors = 0, startup = 0, gaps = 0;
    uint32_t expected = 0;
    uint64_t last_frame = 0, end = start + 25000000;
    while (total < FRAMES + startup && now_us() < end) {
        struct pollfd p = {.fd = camera, .events = POLLIN};
        int ready = poll(&p, 1, 1000);
        if (ready < 0 && errno == EINTR) continue;
        if (ready <= 0 || p.revents & (POLLERR | POLLHUP | POLLNVAL)) { ++errors; break; }
        struct v4l2_buffer b = {.type = type, .memory = req.memory};
        if (ioctl(camera, VIDIOC_DQBUF, &b) < 0) {
            if (errno == EAGAIN || errno == EINTR) continue;
            ++errors;
            break;
        }
        last_frame = now_us();
        if (b.index >= req.count || b.bytesused > sizes[b.index]) { ++errors; break; }
        if (b.sequence != expected) {
            printf("CAMERA_GAP frame=%u expected=%u actual=%u\n", total, expected, b.sequence);
            ++gaps;
        }
        expected = b.sequence + 1;
        if (b.flags & V4L2_BUF_FLAG_ERROR || !b.bytesused || !h264_slice(maps[b.index], b.bytesused)) {
            printf("CAMERA_FLAG frame=%u sequence=%u bytes=%u flags=%x\n",
                   total, b.sequence, b.bytesused, b.flags);
            if (total == 0 && b.sequence == 0 && b.bytesused && b.flags & V4L2_BUF_FLAG_ERROR)
                ++startup;
            else
                ++errors;
        } else {
            ++clean;
        }
        ++total;
        if (ioctl(camera, VIDIOC_QBUF, &b) < 0) { ++errors; break; }
    }
    pthread_join(thread, NULL);
    int concurrent = cdc.first_reply >= start && cdc.last_reply <= last_frame;
    printf("USB_OVERLAP all_cdc_during_capture=%d\n", concurrent);
    interrupts("after");
    REQUIRE(ioctl(camera, VIDIOC_STREAMOFF, &type) == 0);
    for (unsigned i = 0; i < req.count; ++i) munmap(maps[i], sizes[i]);
    printf("CAMERA frames=%u clean=%u errors=%u startup_errors=%u sequence_gaps=%u\n",
           total, clean, errors, startup, gaps);
    return !(clean == FRAMES && total == FRAMES + startup && !errors && !gaps &&
             cdc.replies == QUERIES && !cdc.errors && concurrent);
}

int main(void)
{
    REQUIRE(mount("proc", "/proc", "proc", 0, NULL) == 0);
    REQUIRE(mount("sysfs", "/sys", "sysfs", 0, NULL) == 0);
    REQUIRE(mount("devtmpfs", "/dev", "devtmpfs", 0, NULL) == 0);
    int console = open("/dev/console", O_RDWR);
    REQUIRE(console >= 0);
    for (int i = 0; i < 3; ++i) REQUIRE(dup2(console, i) >= 0);
    setbuf(stdout, NULL);
    alarm(45);
    int camera = -1, serial = -1;
    for (unsigned i = 0; i < 100 && (camera < 0 || serial < 0); ++i) {
        if (camera < 0) camera = open_camera();
        if (serial < 0) serial = open_serial();
        if (camera < 0 || serial < 0) usleep(100000);
    }
    int rc = 1;
    if (camera >= 0 && serial >= 0) {
        printf("USB_ROUTES camera=4101000/1 cdc=4200000/1.1\n");
        policy();
        rc = exercise(camera, serial);
    } else {
        printf("USB_ROUTE_FAILURE\n");
    }
    printf("USB_GUEST_RESULT rc=%d\n", rc);
    if (camera >= 0) close(camera);
    if (serial >= 0) close(serial);
    alarm(0);
    for (;;) pause();
}
