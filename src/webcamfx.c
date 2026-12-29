// GStreamer element "webcamfx": draws camera reactions into the picture (YUY2, in place).
// Idle, it only looks for a trigger file, so the picture passes through untouched.
//
//   $XDG_RUNTIME_DIR/webcam-gain/fx         in:  "<name> <x> <y>", x and y from 0 to 1000
//                                              (whole numbers: "0.5" fails in some languages)
//   $XDG_RUNTIME_DIR/webcam-gain/hand.rgb   out: 480x270 RGB, 5 per second, only while
//   ~/.config/webcam-gain-reactions         exists (the switch)
//
// Every effect is a pure function of time, so there is no state to go wrong.
#include <cairo.h>
#include <gst/gst.h>
#include <gst/video/gstvideofilter.h>
#include <gst/video/video.h>
#include <math.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

#define PACKAGE "webcamfx"
enum { HAND_W = 480, HAND_H = 270 };

typedef struct {
    GstVideoFilter parent;
    char dir[400], flag[400];
    int effect; // index in EFFECTS, -1 when idle
    double x, y;
    gint64 start, next_hand;
    cairo_surface_t *layer; // half size: one layer pixel is one YUY2 pair on two lines
    guint8 *hand;
} WebcamFx;
typedef struct { GstVideoFilterClass parent; } WebcamFxClass;
G_DEFINE_TYPE(WebcamFx, webcam_fx, GST_TYPE_VIDEO_FILTER)

// ---- drawing helpers. Units: the picture is 960 wide, whatever its real size.

static const double COLORS[4][3] = {
    {1, .761, .278}, {1, .353, .373}, {.180, .769, .714}, {1, 1, 1}};

static void color(cairo_t *c, int i, double alpha) {
    const double *p = COLORS[i & 3];
    cairo_set_source_rgba(c, p[0], p[1], p[2], CLAMP(alpha, 0, 1));
}

// Same "random" number from 0 to 1 for the same i and k, every time.
static double rnd(int i, int k) {
    double v = sin(i * 127.1 + k * 311.7 + 7.3) * 43758.5453;
    return v - floor(v);
}

static double ease_out(double t) { t = CLAMP(t, 0, 1); return 1 - pow(1 - t, 3); }

static void pill(cairo_t *c, double x, double y, double w, double h, double r) {
    cairo_new_sub_path(c);
    cairo_arc(c, x + w - r, y + r, r, -G_PI_2, 0);
    cairo_arc(c, x + w - r, y + h - r, r, 0, G_PI_2);
    cairo_arc(c, x + r, y + h - r, r, G_PI_2, G_PI);
    cairo_arc(c, x + r, y + r, r, G_PI, 3 * G_PI_2);
    cairo_close_path(c);
}

// ---- effects: t in seconds, (hx, hy) the hand, h the height of the picture

static void thumb(cairo_t *c, double t, double hx, double hy, double h) {
    double size, squash = 1;
    if (t < .12) { size = .16 * ease_out(t / .12); squash = .6; }
    else if (t < .25) size = .16 + .94 * ease_out((t - .12) / .13);
    else if (t < .45) size = 1.10 - .10 * ease_out((t - .25) / .2);
    else size = 1;
    if (t > 2.15) size *= 1 - ease_out((t - 2.15) / .25);
    if (size <= .01) return;

    double r = 62, up = 46 * ease_out(t / 2.4);
    double x = CLAMP(hx, r + 10, 960 - r - 10) + 6 * sin(t * 2.6);
    double y = CLAMP(hy - 110, r + 60, h - r - 10) - up;
    cairo_translate(c, x, y);
    cairo_scale(c, size * (2 - squash), size * squash);
    cairo_arc(c, 0, 0, r, 0, 2 * G_PI);
    color(c, 2, 1);
    cairo_fill(c);

    // the hand tilts once, after the pop
    double tilt = t > .25 ? -.22 * exp(-(t - .25) * 3) * cos((t - .25) * 11) : -.22;
    cairo_rotate(c, tilt);
    cairo_scale(c, 40, 40);
    cairo_translate(c, .02, .02);
    color(c, 3, 1);
    pill(c, -.80, -.12, .30, .84, .08); // cuff
    cairo_fill(c);
    pill(c, -.40, -.12, .75, .84, .12); // palm
    cairo_fill(c);
    for (int i = 0; i < 4; i++) { // fingers
        pill(c, .0, -.14 + i * .22, .74 - .06 * (i == 0 || i == 3) - .04 * (i == 3), .19, .095);
        cairo_fill(c);
    }
    cairo_set_line_cap(c, CAIRO_LINE_CAP_ROUND); // thumb
    cairo_set_line_join(c, CAIRO_LINE_JOIN_ROUND);
    cairo_set_line_width(c, .30);
    cairo_move_to(c, -.22, .08);
    cairo_line_to(c, .02, -.28);
    cairo_line_to(c, .06, -.68);
    cairo_stroke(c);
}

static void confetti(cairo_t *c, double t, double hx, double hy, double h) {
    (void)hx, (void)hy;
    for (int i = 0; i < 220; i++) {
        double age = t - .15 - .22 * rnd(i, 1) * (i > 12);
        if (age <= 0) continue;
        int left = i & 1;
        double angle = (left ? -1 : 1) * (.18 + .62 * rnd(i, 2)); // from straight up
        double speed = 800 + 850 * rnd(i, 3), drag = 1.7 + .8 * rnd(i, 4);
        double way = speed * (1 - exp(-drag * age)) / drag; // slows down in the air
        double fall = 95 * rnd(i, 5) + 120;
        double x = (left ? -10 : 970) - way * sin(angle) + 14 * sin(age * (2 + 3 * rnd(i, 6)) + i);
        double y = h + 10 - way * cos(angle) * 1.25 + fall * age * age / (1 + .35 * age);
        if (y > h + 20) continue;
        double s = 6 + 6 * rnd(i, 7);
        cairo_save(c);
        cairo_translate(c, x, y);
        cairo_rotate(c, i + age * (rnd(i, 8) - .5) * 9);
        cairo_scale(c, 1, .15 + .85 * fabs(cos(age * (4 + 5 * rnd(i, 9)) + i))); // turns over
        color(c, i % 7 ? i % 3 : 3, (4.0 - t) / .5);
        if (i % 4) cairo_rectangle(c, -s, -s * .55, 2 * s, 1.1 * s);
        else cairo_arc(c, 0, 0, s * .7, 0, 2 * G_PI);
        cairo_fill(c);
        cairo_restore(c);
    }
}

static void fireworks(cairo_t *c, double t, double hx, double hy, double h) {
    (void)hx, (void)hy;
    static const struct { double at, x, y, size; int sparks, color; } B[] = {
        {.65, .20, .27, 1.0, 90, 0}, {1.15, .80, .24, 1.1, 90, 1}, {1.65, .34, .20, .9, 80, 2},
        {2.10, .70, .28, .9, 80, 0}, {2.90, .50, .26, 1.8, 190, 1}};
    double dark = .34 * MIN(ease_out(t / .5), ease_out((4.6 - t) / .7));
    cairo_set_source_rgba(c, .02, .03, .09, dark);
    cairo_paint(c);
    cairo_set_line_cap(c, CAIRO_LINE_CAP_ROUND);
    for (unsigned b = 0; b < G_N_ELEMENTS(B); b++) {
        double bx = B[b].x * 960, by = B[b].y * h, age = t - B[b].at;
        if (age < 0 && age > -.6) { // rocket: slows down near the top
            double p = ease_out((age + .6) / .6), q = ease_out((age + .53) / .6);
            double from = h + 20, bend = 26 * ((b & 1) ? 1 : -1);
            cairo_move_to(c, bx + bend * (1 - q), from + (by - from) * q);
            cairo_line_to(c, bx + bend * (1 - p), from + (by - from) * p);
            cairo_set_line_width(c, 4);
            color(c, 3, .95);
            cairo_stroke(c);
        }
        if (age < 0 || age > 1.5) continue;
        for (int i = 0; i < B[b].sparks; i++) {
            double a = 2 * G_PI * (i + rnd(i, b)) / B[b].sparks;
            double v = (.18 + .82 * sqrt(rnd(i, b + 9))) * 460 * B[b].size; // fills the ball
            double pos[2][2];
            for (int k = 0; k < 2; k++) {
                double u = MAX(0, age - k * (.05 + .13 * MIN(age, 1))), way = v * (1 - exp(-3.2 * u)) / 3.2;
                pos[k][0] = bx + way * cos(a);
                pos[k][1] = by + way * sin(a) + 85 * u * u;
            }
            cairo_move_to(c, pos[1][0], pos[1][1]);
            cairo_line_to(c, pos[0][0] + .1, pos[0][1]);
            cairo_set_line_width(c, 4.6 * (1 - .55 * age / 1.5) * (B[b].size > 1 ? 1.25 : 1));
            double blink = age > .8 ? .6 + .4 * sin(age * 40 + i * 2) : 1;
            color(c, i % 4 ? B[b].color : 3, blink * (1.5 - age) / .7);
            cairo_stroke(c);
        }
    }
}

static const struct {
    const char *name;
    double length;
    void (*draw)(cairo_t *, double, double, double, double);
} EFFECTS[] = {{"thumb", 2.4, thumb}, {"confetti", 4.0, confetti}, {"fireworks", 4.6, fireworks}};

// ---- picture

static void blend(cairo_surface_t *layer, GstVideoFrame *f) {
    int w = cairo_image_surface_get_width(layer), h = cairo_image_surface_get_height(layer);
    int ls = cairo_image_surface_get_stride(layer), fs = GST_VIDEO_FRAME_PLANE_STRIDE(f, 0);
    const guint8 *src = cairo_image_surface_get_data(layer);
    guint8 *dst = GST_VIDEO_FRAME_PLANE_DATA(f, 0);
    gboolean sd = f->info.colorimetry.matrix == GST_VIDEO_COLOR_MATRIX_BT601;
    // limited-range RGB to YUV, times 256
    const int *m = sd ? (const int[]){66, 129, 25, -38, -74, 112, 112, -94, -18}
                      : (const int[]){47, 157, 16, -26, -87, 112, 112, -102, -10};
    for (int y = 0; y < h; y++) {
        const guint32 *s = (const guint32 *)(src + y * ls);
        guint8 *p = dst + 2 * y * fs, *q = p + fs;
        for (int x = 0; x < w; x++, p += 4, q += 4) {
            guint32 v = s[x];
            int a = v >> 24;
            if (!a) continue;
            int r = v >> 16 & 255, g = v >> 8 & 255, b = v & 255, k = 255 - a; // premultiplied
            int Y = ((m[0] * r + m[1] * g + m[2] * b) >> 8) + 16 * a / 255;
            int U = ((m[3] * r + m[4] * g + m[5] * b) >> 8) + 128 * a / 255;
            int V = ((m[6] * r + m[7] * g + m[8] * b) >> 8) + 128 * a / 255;
#define MIX(d, c) d = CLAMP((d * k + 127) / 255 + (c), 0, 255)
            MIX(p[0], Y); MIX(p[2], Y); MIX(q[0], Y); MIX(q[2], Y);
            MIX(p[1], U); MIX(q[1], U); MIX(p[3], V); MIX(q[3], V);
        }
    }
}

// Small RGB picture for the hand detector. Written aside, then renamed: never half a file.
static void write_hand(WebcamFx *fx, GstVideoFrame *f) {
    int w = GST_VIDEO_FRAME_WIDTH(f), h = GST_VIDEO_FRAME_HEIGHT(f);
    int stride = GST_VIDEO_FRAME_PLANE_STRIDE(f, 0);
    const guint8 *data = GST_VIDEO_FRAME_PLANE_DATA(f, 0);
    guint8 *o = fx->hand;
    for (int y = 0; y < HAND_H; y++) {
        const guint8 *r0 = data + (y * h / HAND_H) * stride;
        const guint8 *r1 = data + MIN(y * h / HAND_H + 2, h - 1) * stride;
        for (int x = 0; x < HAND_W; x++, o += 3) {
            const guint8 *a = r0 + (x * w / HAND_W / 2) * 4, *b = r1 + (x * w / HAND_W / 2) * 4;
            int Y = 298 * ((a[0] + a[2] + b[0] + b[2]) / 4 - 16);
            int U = (a[1] + b[1]) / 2 - 128, V = (a[3] + b[3]) / 2 - 128;
            o[0] = CLAMP((Y + 459 * V) >> 8, 0, 255);
            o[1] = CLAMP((Y - 55 * U - 136 * V) >> 8, 0, 255);
            o[2] = CLAMP((Y + 541 * U) >> 8, 0, 255);
        }
    }
    char tmp[440], path[440];
    snprintf(tmp, sizeof tmp, "%s/hand.tmp", fx->dir);
    snprintf(path, sizeof path, "%s/hand.rgb", fx->dir);
    FILE *out = fopen(tmp, "wbe");
    if (!out) return;
    size_t n = fwrite(fx->hand, 3, HAND_W * HAND_H, out);
    if (fclose(out) == 0 && n == HAND_W * HAND_H) rename(tmp, path);
}

static void read_trigger(WebcamFx *fx, gint64 now) {
    char path[440], name[24];
    int x, y;
    snprintf(path, sizeof path, "%s/fx", fx->dir);
    FILE *in = fopen(path, "re");
    if (!in) return;
    int n = fscanf(in, "%23s %d %d", name, &x, &y);
    fclose(in);
    unlink(path);
    for (unsigned i = 0; n == 3 && i < G_N_ELEMENTS(EFFECTS); i++)
        if (!strcmp(name, EFFECTS[i].name)) {
            fx->effect = i, fx->start = now;
            fx->x = CLAMP(x, 0, 1000) / 1000., fx->y = CLAMP(y, 0, 1000) / 1000.;
        }
}

static GstFlowReturn transform(GstVideoFilter *filter, GstVideoFrame *f) {
    WebcamFx *fx = (WebcamFx *)filter;
    gint64 now = g_get_monotonic_time();
    if (fx->effect < 0) {
        read_trigger(fx, now);
        if (now >= fx->next_hand) {
            gboolean on = access(fx->flag, F_OK) == 0;
            fx->next_hand = now + (on ? 200000 : 1000000);
            if (on) write_hand(fx, f);
        }
    }
    if (fx->effect < 0) return GST_FLOW_OK;

    double t = (now - fx->start) / 1e6;
    if (t >= EFFECTS[fx->effect].length) {
        fx->effect = -1;
        return GST_FLOW_OK;
    }
    int w = GST_VIDEO_FRAME_WIDTH(f) / 2, h = GST_VIDEO_FRAME_HEIGHT(f) / 2;
    if (!fx->layer || cairo_image_surface_get_width(fx->layer) != w ||
        cairo_image_surface_get_height(fx->layer) != h) {
        g_clear_pointer(&fx->layer, cairo_surface_destroy);
        fx->layer = cairo_image_surface_create(CAIRO_FORMAT_ARGB32, w, h);
    }
    cairo_t *c = cairo_create(fx->layer);
    cairo_set_operator(c, CAIRO_OPERATOR_CLEAR);
    cairo_paint(c);
    cairo_set_operator(c, CAIRO_OPERATOR_OVER);
    cairo_scale(c, w / 960., w / 960.);
    double height = h * 960. / w;
    EFFECTS[fx->effect].draw(c, t, fx->x * 960, fx->y * height, height);
    gboolean ok = cairo_status(c) == CAIRO_STATUS_SUCCESS;
    cairo_destroy(c);
    cairo_surface_flush(fx->layer);
    if (ok) blend(fx->layer, f);
    return GST_FLOW_OK;
}

static void finalize(GObject *o) {
    WebcamFx *fx = (WebcamFx *)o;
    g_clear_pointer(&fx->layer, cairo_surface_destroy);
    g_free(fx->hand);
    G_OBJECT_CLASS(webcam_fx_parent_class)->finalize(o);
}

static void webcam_fx_init(WebcamFx *fx) {
    fx->effect = -1;
    fx->hand = g_malloc(HAND_W * HAND_H * 3);
    g_snprintf(fx->dir, sizeof fx->dir, "%s/webcam-gain", g_get_user_runtime_dir());
    g_snprintf(fx->flag, sizeof fx->flag, "%s/.config/webcam-gain-reactions", g_get_home_dir());
}

static void webcam_fx_class_init(WebcamFxClass *k) {
    GstElementClass *e = GST_ELEMENT_CLASS(k);
    GstCaps *caps = gst_caps_from_string(GST_VIDEO_CAPS_MAKE("YUY2"));
    gst_element_class_add_pad_template(e, gst_pad_template_new("sink", GST_PAD_SINK, GST_PAD_ALWAYS, caps));
    gst_element_class_add_pad_template(e, gst_pad_template_new("src", GST_PAD_SRC, GST_PAD_ALWAYS, caps));
    gst_caps_unref(caps);
    gst_element_class_set_static_metadata(e, "Webcam reactions", "Filter/Effect/Video",
        "Draws thumbs-up, confetti and fireworks on a trigger", "devsegur");
    G_OBJECT_CLASS(k)->finalize = finalize;
    GST_VIDEO_FILTER_CLASS(k)->transform_frame_ip = transform;
}

static gboolean plugin_init(GstPlugin *p) {
    return gst_element_register(p, "webcamfx", GST_RANK_NONE, webcam_fx_get_type());
}
GST_PLUGIN_DEFINE(GST_VERSION_MAJOR, GST_VERSION_MINOR, webcamfx, "Webcam reactions",
    plugin_init, "1.0", "MIT/X11", "webcamfx", "https://github.com/devsegur/galaxy-book-webcam-brightness")
