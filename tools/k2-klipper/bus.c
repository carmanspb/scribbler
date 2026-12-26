/* Standalone PTY adapter for Scribbler's existing RS-485 and CFS models. */
#define main scribbler_unit_main
#include "t113_rs485.c"
#undef main
#include <poll.h>
#include <time.h>
#include <unistd.h>

static void send_frames(int fd, Rs485Frame *frames, int count)
{
    for (int i = 0; i < count; i++) {
        usleep(frames[i].delay / 1000);
        if (write(fd, frames[i].data, frames[i].len) != frames[i].len) {
            perror("RS485 reply");
            exit(1);
        }
    }
}

static void step_cfs(int fd, int64_t now, Rs485Frame *out)
{
    static int previous = -1;
    CfsReply replies[CFS_REPLIES_MAX];
    FILE *machine = fopen("machine", "r");
    double extrusion;
    unsigned cuts;

    if (machine) {
        if (fscanf(machine, "%lf %u", &extrusion, &cuts) != 2) {
            exit(1);
        }
        fclose(machine);
        cfs_machine(boards.cfs, extrusion, cuts);
    }
    int sensor = cfs_at_toolhead(boards.cfs);
    if (sensor != previous) {
        FILE *f = fopen("sensor.tmp", "w");
        if (!f || fprintf(f, "%d", sensor) < 0 || fclose(f) ||
            rename("sensor.tmp", "sensor")) {
            perror("sensor");
            exit(1);
        }
        previous = sensor;
    }
    int n = cfs_step(boards.cfs, now, replies);
    send_frames(fd, out, rs485_from_boxes(replies, n, 0, out));
}

int main(int argc, char **argv)
{
    char line[512];
    unsigned char buf[512];
    int have = 0;
    if (argc != 2) {
        return 2;
    }
    int fd = atoi(argv[1]);
    struct pollfd event = {fd, POLLIN, 0};

    while (fgets(line, sizeof(line), stdin)) {
        line[strcspn(line, "\r\n")] = 0;
        if (!rs485_describe(&boards, line)) {
            fprintf(stderr, "Invalid board description: %s\n", line);
            return 2;
        }
    }
    if (!boards.cfs) {
        return 2;
    }
    for (;;) {
        struct timespec ts;
        Rs485Frame out[RS485_REPLIES_MAX];
        int ready = poll(&event, 1, 10);

        clock_gettime(CLOCK_MONOTONIC, &ts);
        int64_t now = ts.tv_sec * 1000000000LL + ts.tv_nsec;
        step_cfs(fd, now, out);
        if (!ready) {
            continue;
        }
        int n = read(fd, buf + have, sizeof(buf) - have);
        if (n <= 0) {
            return 1;
        }
        have += n;
        while (have) {
            int skip = 0;
            int len = rs485_next_frame(buf, have, &skip);
            if (len) {
                int count = rs485_frame_answer(&boards, now, buf + skip, len, out);
                send_frames(fd, out, count);
            }
            have -= skip + len;
            memmove(buf, buf + skip + len, have);
            if (!len) {
                break;
            }
        }
    }
}
