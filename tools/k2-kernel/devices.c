// PID 1 in a disposable Scribbler initramfs. Never run on a printer.
#include <fcntl.h>
#include <glob.h>
#include <poll.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/mount.h>
#include <termios.h>
#include <unistd.h>

static uint8_t checksum(const uint8_t *p, int size)
{
    uint8_t crc = 0;
    while (size--) {
        crc ^= *p++;
        for (int i = 0; i < 8; ++i)
            crc = (crc << 1) ^ ((crc & 128) ? 7 : 0);
    }
    return crc;
}

static int query(int fd, uint8_t addr, uint8_t cmd, const uint8_t *data,
                 int size, uint8_t expected, uint8_t *reply)
{
    uint8_t frame[258] = {0xf7, addr, size + 3, 0, cmd};
    memcpy(frame + 5, data, size);
    frame[size + 5] = checksum(frame + 2, size + 3);
    tcflush(fd, TCIFLUSH);
    if (write(fd, frame, size + 6) != size + 6)
        return -1;
    int end = 3;
    for (int i = 0; i < end; ++i) {
        struct pollfd pollfd = {fd, POLLIN, 0};
        if (poll(&pollfd, 1, 400) != 1 || read(fd, frame + i, 1) != 1)
            return -1;
        if (i == 2)
            end = frame[2] + 3;
    }
    if (end < 6 || frame[0] != 0xf7 || frame[1] != expected ||
        frame[3] || frame[4] != cmd || checksum(frame + 2, end - 3) != frame[end - 1])
        return -1;
    memcpy(reply, frame + 5, end - 6);
    return end - 6;
}

static void discover(int fd, uint8_t group, uint8_t address)
{
    uint8_t data[256] = {group, group}, reply[256];
    if (query(fd, group, 0xa1, data, 2, group, reply) != 14)
        return;
    data[0] = address;
    memcpy(data + 1, reply + 2, 12);
    if (query(fd, group, 0xa0, data, 13, address, reply) != 14 ||
        memcmp(data + 1, reply + 2, 12))
        return;
    data[0] = 0;
    int n = query(fd, address, 0xf0, data, 1, address, reply);
    if (n > 0)
        printf("K2BUS %02x %.*s\n", group, n, (char *)reply);
}

static void inspect(const char *pattern)
{
    glob_t paths = {0};
    if (!glob(pattern, 0, NULL, &paths)) {
        for (size_t i = 0; i < paths.gl_pathc; ++i) {
            FILE *f = fopen(paths.gl_pathv[i], "r");
            char line[128];
            if (!f)
                continue;
            if (fgets(line, sizeof(line), f))
                printf("K2SYS %s %s\n", paths.gl_pathv[i], strtok(line, "\n"));
            fclose(f);
        }
    }
    globfree(&paths);
}

int main(void)
{
    if (getpid() != 1 || mount("devtmpfs", "/dev", "devtmpfs", 0, NULL) ||
        mount("sysfs", "/sys", "sysfs", 0, NULL))
        return 1;
    int console = open("/dev/console", O_RDWR);
    if (console < 0 || dup2(console, 1) < 0)
        return 1;
    setbuf(stdout, NULL);
    sleep(2);
    inspect("/sys/firmware/devicetree/base/compatible");
    inspect("/sys/bus/sdio/devices/*/modalias");
    inspect("/sys/block/mmcblk*/size");
    inspect("/sys/class/net/eth*/ifindex");
    inspect("/sys/class/tty/ttyACM*/dev");
    char marker[12] = {0};
    int disk = open("/dev/mmcblk0", O_RDONLY);
    if (disk >= 0 && pread(disk, marker, 10, 1048576) == 10 &&
        !memcmp(marker, "K2EMMCTEST", 10))
        puts("K2DEV eMMC read");
    for (int i = 2; i <= 3; i++) {
        char path[] = "/dev/ttyS0";
        path[9] = '0' + i;
        int uart = open(path, O_RDWR | O_NOCTTY);
        if (uart >= 0) {
            dprintf(uart, "K2UART%d", i);
            tcdrain(uart);
            close(uart);
        }
    }
    int fd = open("/dev/ttyS5", O_RDWR | O_NOCTTY);
    struct termios t;
    if (fd >= 0 && !tcgetattr(fd, &t)) {
        cfmakeraw(&t);
        t.c_cflag |= CLOCAL | CREAD;
        cfsetspeed(&t, B230400);
        if (tcsetattr(fd, TCSANOW, &t) == 0) {
            discover(fd, 0xfb, 0x0b);
            discover(fd, 0xfc, 0x21);
            discover(fd, 0xfd, 0x55);
            discover(fd, 0xfe, 0x01);
        }
    }
    puts("K2DEV complete");
    for (;;) pause();
}
