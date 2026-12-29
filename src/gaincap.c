// Preloaded into camera-relay: caps the analogue gain that auto-exposure asks for,
// so the webcam can go darker than 1x. Reads ~/.config/webcam-gain (1024 = 1x).
// Build: gcc -O2 -shared -fPIC -o gaincap.so gaincap.c
#define _GNU_SOURCE
#include <dlfcn.h>
#include <linux/videodev2.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>

enum { UNIT = 1024, GAIN_MIN = 16, GAIN_MAX = 248 }; // ov02c10 analogue gain range

static int cap(void) {
    char path[512];
    int v = UNIT;
    const char *home = getenv("HOME");
    if (!home) return GAIN_MAX;
    snprintf(path, sizeof path, "%s/.config/webcam-gain", home);
    FILE *f = fopen(path, "re");
    if (f) {
        if (fscanf(f, "%d", &v) != 1) v = UNIT;
        fclose(f);
    }
    if (v >= UNIT) return GAIN_MAX;
    int c = GAIN_MAX * v / UNIT;
    return c < GAIN_MIN ? GAIN_MIN : c;
}

int ioctl(int fd, unsigned long req, ...) {
    static int (*real)(int, unsigned long, ...);
    if (!real) real = dlsym(RTLD_NEXT, "ioctl");
    va_list ap;
    va_start(ap, req);
    void *arg = va_arg(ap, void *);
    va_end(ap);

    if (req == VIDIOC_S_EXT_CTRLS && arg) {
        struct v4l2_ext_controls *c = arg;
        for (unsigned i = 0; i < c->count; i++) {
            struct v4l2_ext_control *e = &c->controls[i];
            if (e->id != V4L2_CID_ANALOGUE_GAIN) continue;
            int asked = e->value, max = cap();
            if (asked <= max) break;
            e->value = max;
            int r = real(fd, req, arg);
            e->value = asked; // auto-exposure keeps seeing what it asked for
            return r;
        }
    }
    return real(fd, req, arg);
}
