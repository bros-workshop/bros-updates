// media.c - everything FFmpeg reads: film, music, moving pictures, and the still kinds pic.c doesn't (WebP, HEIC, AVIF, JPEG XL...).
// The box keeps time itself: a picture is sent when it's due, and sound goes down a pipe a moment before.
// SPDX-License-Identifier: MIT
#define _GNU_SOURCE
#include "box.h"

#include <errno.h>
#include <fcntl.h>
#include <libavcodec/avcodec.h>
#include <libavformat/avformat.h>
#include <libavutil/display.h>
#include <libavutil/opt.h>
#include <libavutil/pixdesc.h>
#include <libswresample/swresample.h>
#include <libswscale/swscale.h>
#include <math.h>
#include <pango/pangocairo.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

static struct box *B;
static AVFormatContext *in;

// ------------------------------------------------------------------------------------------ the file, by number
static int64_t where;
static int f_read(void *o, uint8_t *p, int n) {
    ssize_t r = pread(B->file, p, (size_t)n, where);
    if (r <= 0) return r ? AVERROR(EIO) : AVERROR_EOF;
    where += r;
    return (int)r;
}
static int64_t f_seek(void *o, int64_t to, int how) {
    if (how & AVSEEK_SIZE) return B->size;
    how &= ~AVSEEK_FORCE;
    int64_t t = how == SEEK_SET ? to : how == SEEK_CUR ? where + to : B->size + to;
    if (t < 0) return AVERROR(EINVAL);
    return where = t;
}
static int f_no(AVFormatContext *s, AVIOContext **pb, const char *url, int flags, AVDictionary **o) { return AVERROR(EPERM); }   // a file that names others

// ------------------------------------------------------------------------------------------ decoding
struct track { int i; AVStream *st; AVCodecContext *c; };
static bool track_open(struct track *t, int i, int threads) {
    t->i = -1;
    if (i < 0) return false;
    t->st = in->streams[i];
    const AVCodec *d = avcodec_find_decoder(t->st->codecpar->codec_id);
    if (!d || !(t->c = avcodec_alloc_context3(d))) return false;
    if (avcodec_parameters_to_context(t->c, t->st->codecpar) < 0) return false;
    t->c->pkt_timebase = t->st->time_base;
    t->c->thread_count = threads;
    t->c->max_pixels = 400000000;
    if (avcodec_open2(t->c, d, NULL) < 0) return false;
    t->i = i;
    return true;
}
static int turn_of(const AVCodecParameters *p) {      // quarter turns clockwise
    const AVPacketSideData *s = av_packet_side_data_get(p->coded_side_data, p->nb_coded_side_data, AV_PKT_DATA_DISPLAYMATRIX);
    if (!s || s->size < 36) return 0;
    double a = -av_display_rotation_get((const int32_t *)(const void *)s->data);
    return isnan(a) ? 0 : ((int)lround(a / 90) % 4 + 4) % 4;
}

static struct SwsContext *sws;
static uint8_t *turned_buf;
// one decoded picture into px, fw x fh, the right way up
static void put(const AVFrame *f, int turn, uint8_t *px, int fw, int fh, bool fine) {
    int w = turn & 1 ? fh : fw, h = turn & 1 ? fw : fh;
    const AVPixFmtDescriptor *d = av_pix_fmt_desc_get(f->format);
    bool see = d && (d->flags & AV_PIX_FMT_FLAG_ALPHA || f->format == AV_PIX_FMT_PAL8);
    sws = sws_getCachedContext(sws, f->width, f->height, f->format, w, h, AV_PIX_FMT_BGRA, fine ? SWS_AREA | SWS_ACCURATE_RND : SWS_FAST_BILINEAR, NULL, NULL, NULL);
    if (!sws) return;
    int cs = f->colorspace == AVCOL_SPC_UNSPECIFIED ? (f->height > 576 ? SWS_CS_ITU709 : SWS_CS_ITU601) : (int)f->colorspace;
    const int *coef = sws_getCoefficients(cs);
    sws_setColorspaceDetails(sws, coef, f->color_range == AVCOL_RANGE_JPEG, sws_getCoefficients(SWS_CS_DEFAULT), 1, 0, 1 << 16, 1 << 16);
    uint8_t *to = px;
    if (turn) {
        if (!turned_buf && !(turned_buf = malloc((size_t)MAX_W * MAX_W * 4))) return;
        to = turned_buf;
    }
    uint8_t *dst[4] = {to};
    int line[4] = {w * 4};
    sws_scale(sws, (const uint8_t *const *)f->data, f->linesize, 0, f->height, dst, line);
    if (turn) {
        const uint32_t *s = (uint32_t *)(void *)turned_buf;
        uint32_t *o = (uint32_t *)(void *)px;
        for (int y = 0; y < h; y++)
            for (int x = 0; x < w; x++) {
                int X = turn == 1 ? h - 1 - y : turn == 2 ? w - 1 - x : y, Y = turn == 1 ? x : turn == 2 ? h - 1 - y : w - 1 - x;
                o[(size_t)Y * fw + X] = s[(size_t)y * w + x];
            }
    }
    if (see) {
        for (size_t i = 0, n = (size_t)fw * fh; i < n; i++) {
            uint8_t *q = px + i * 4;
            if (q[3] < 255)
                for (int c = 0; c < 3; c++) q[c] = (uint8_t)((q[c] * q[3] + 127) / 255);
        }
        backing(px, fw, fh);
    }
}

// the first picture of a stream; NULL when there is none
static AVFrame *first(struct track *t, AVPacket *only) {
    AVPacket *p = av_packet_alloc();
    AVFrame *f = av_frame_alloc();
    bool end = false;
    for (int tries = 0; tries < 4000; tries++) {
        int r = avcodec_receive_frame(t->c, f);
        if (!r) {
            av_packet_free(&p);
            return f;
        }
        if (r != AVERROR(EAGAIN) || end) break;
        if (only) {
            avcodec_send_packet(t->c, only);
            avcodec_send_packet(t->c, NULL);
            end = true;
            continue;
        }
        r = av_read_frame(in, p);
        if (r < 0) end = true, avcodec_send_packet(t->c, NULL);
        else {
            if (p->stream_index == t->i) avcodec_send_packet(t->c, p);
            av_packet_unref(p);
        }
    }
    av_packet_free(&p);
    av_frame_free(&f);
    return NULL;
}

// ------------------------------------------------------------------------------------------ stills
_Noreturn static void still(AVFrame *f, int turn, int w, int h) {
    int uw = turn & 1 ? h : w, uh = turn & 1 ? w : h, fw, fh;
    fit(B, uw, uh, uw <= 64 && uh <= 64 ? 4 : 1, &fw, &fh);
    say(B_SIZE, fw, fh, 0, 0, NULL);
    facts("%d × %d", uw, uh);
    int k = slot_get(B);
    put(f, turn, slot_px(B, k), fw, fh, true);
    frame(B, k, fw, fh, 1);
    rest(B);
}
// A phone's photo (HEIC, large AVIF) is a sheet of tiles, each a picture of its own. Each goes to its place as it's decoded, already small.
static void tiles(const AVStreamGroup *g) {
    const AVStreamGroupTileGrid *t = g->params.tile_grid;
    int w = t->width, h = t->height, turn = 0;
    if (w < 1 || h < 1 || w > 100000 || h > 100000 || !t->nb_tiles || t->nb_tiles > 4096) return;
    for (int i = 0; i < g->nb_coded_side_data; i++)
        if (g->coded_side_data[i].type == AV_PKT_DATA_DISPLAYMATRIX && g->coded_side_data[i].size >= 36) {
            double a = -av_display_rotation_get((const int32_t *)(const void *)g->coded_side_data[i].data);
            if (!isnan(a)) turn = ((int)lround(a / 90) % 4 + 4) % 4;
        }
    int uw = turn & 1 ? h : w, uh = turn & 1 ? w : h, fw, fh;
    fit(B, uw, uh, 1, &fw, &fh);
    say(B_SIZE, fw, fh, 0, 0, NULL);
    facts("%d × %d", uw, uh);
    int lw = turn & 1 ? fh : fw, lh = turn & 1 ? fw : fh;       // the sheet lying down, small
    uint8_t *lie = calloc((size_t)lw * lh, 4);
    AVPacket *p = av_packet_alloc();
    if (!lie || !p) return;
    int done = 0;
    while (av_read_frame(in, p) >= 0) {
        for (unsigned i = 0; i < t->nb_tiles; i++) {
            unsigned at = t->offsets[i].idx;
            if (at >= g->nb_entries || g->entries[at]->type != AV_STREAM_GROUP_ENTRY_STREAM || g->entries[at]->stream->index != p->stream_index) continue;
            struct track k;
            if (!track_open(&k, p->stream_index, 0)) continue;
            AVFrame *f = first(&k, p);
            if (f) {
                double sx = (double)lw / w, sy = (double)lh / h;
                int ox = t->offsets[i].horizontal - t->horizontal_offset, oy = t->offsets[i].vertical - t->vertical_offset;
                int x0 = (int)floor(ox * sx + .5), y0 = (int)floor(oy * sy + .5), x1 = (int)floor((ox + f->width) * sx + .5), y1 = (int)floor((oy + f->height) * sy + .5);
                int tw = x1 - x0, th = y1 - y0;
                uint8_t *one = tw > 0 && th > 0 && tw <= MAX_W * 2 && th <= MAX_W * 2 ? malloc((size_t)tw * th * 4) : NULL;
                if (one) {
                    put(f, 0, one, tw, th, true);
                    for (int y = 0; y < th; y++) {
                        int Y = y0 + y, a = MAX(0, -x0), z = MIN(tw, lw - x0);
                        if (Y >= 0 && Y < lh && z > a) memcpy(lie + ((size_t)Y * lw + x0 + a) * 4, one + ((size_t)y * tw + a) * 4, (size_t)(z - a) * 4);
                    }
                    done++;
                }
                free(one);
                av_frame_free(&f);
            }
            avcodec_free_context(&k.c);
        }
        av_packet_unref(p);
    }
    if (!done) fail("It looks damaged");
    int k = slot_get(B);
    uint32_t *o = (uint32_t *)(void *)slot_px(B, k);
    const uint32_t *s = (uint32_t *)(void *)lie;
    for (int y = 0; y < lh; y++)
        for (int x = 0; x < lw; x++) {
            int X = turn == 0 ? x : turn == 1 ? lh - 1 - y : turn == 2 ? lw - 1 - x : y, Y = turn == 0 ? y : turn == 1 ? x : turn == 2 ? lh - 1 - y : lw - 1 - x;
            o[(size_t)Y * fw + X] = s[(size_t)y * lw + x] | 0xff000000;
        }
    frame(B, k, fw, fh, 1);
    rest(B);
}

// ------------------------------------------------------------------------------------------ sound
static struct track au;
static SwrContext *swr;
static uint8_t *pcm;               // decoded and not yet sent, s16 stereo
static size_t npcm, room_pcm;
static double pcm_at;              // when its first sample is due, in the file's time
static bool heard;                 // the sound is on

static void pcm_add(AVFrame *f, double at) {
    if (!swr) {
        AVChannelLayout two = AV_CHANNEL_LAYOUT_STEREO;
        if (swr_alloc_set_opts2(&swr, &two, AV_SAMPLE_FMT_S16, RATE, &f->ch_layout, f->format, f->sample_rate, 0, NULL) < 0 || swr_init(swr) < 0) {
            swr_free(&swr);
            return;
        }
    }
    int max = swr_get_out_samples(swr, f->nb_samples);
    if (max <= 0 || max > RATE * 10) return;
    if (npcm + (size_t)max * 4 > room_pcm && !(pcm = realloc(pcm, room_pcm = (npcm + (size_t)max * 4) * 2))) _exit(1);
    uint8_t *o[1] = {pcm + npcm};
    int n = swr_convert(swr, o, max, (const uint8_t **)f->extended_data, f->nb_samples);
    if (n <= 0) return;
    if (!npcm) pcm_at = at;
    npcm += (size_t)n * 4;
}
static void pcm_drop(size_t n) {
    memmove(pcm, pcm + n, npcm - n);
    npcm -= n;
    pcm_at += (double)n / 4 / RATE;
}
// give the pipe what is due by `to`; what nobody listens to is let go
static void pcm_send(double pos, double to) {
    if (npcm && pcm_at < pos - .04) {
        size_t late = (size_t)((pos - pcm_at) * RATE) * 4;
        pcm_drop(MIN(late, npcm));
    }
    if (!heard || !npcm || pcm_at >= to) return;
    size_t n = MIN(npcm, (size_t)((to - pcm_at) * RATE) * 4);
    ssize_t w = write(FD_SOUND, pcm, n & ~(size_t)3);
    if (w > 0) pcm_drop((size_t)w & ~(size_t)3);
}

// ------------------------------------------------------------------------------------------ playing
static double t0, pos;             // while playing, position = now - t0; else pos
static bool playing;
static double len;
static double place(void) { return playing ? now_s() - t0 : pos; }
static double seek_to = -1;
static void tell_time(void) { say(B_TIME, (int)(place() * 1000), (int)(len * 1000), playing, 0, NULL); }
static void take(const struct msg *m) {
    double at = place();
    if (m->type == P_PLAY && playing != (m->a != 0)) {
        pos = at, playing = m->a != 0, t0 = now_s() - pos;
        tell_time();
    } else if (m->type == P_SOUND) heard = m->a != 0;
    else if (m->type == P_SEEK && len > 0) seek_to = MIN(MAX(m->a, 0), 9990) / 10000.0 * len;
}
static void listen(double secs) {
    struct msg m;
    while (hear(B, &m, (int)(MAX(0, secs) * 1000))) take(&m), secs = 0;
}
static void jump(double to) {
    int64_t ts = (int64_t)(to * AV_TIME_BASE) + (in->start_time != AV_NOPTS_VALUE ? in->start_time : 0);
    if (av_seek_frame(in, -1, ts, AVSEEK_FLAG_BACKWARD) < 0) av_seek_frame(in, -1, 0, AVSEEK_FLAG_BYTE);
    npcm = 0;
    if (au.i >= 0) avcodec_flush_buffers(au.c);
    pos = to, t0 = now_s() - pos;
}
static double stamp(const AVStream *s, int64_t ts) {
    return ts == AV_NOPTS_VALUE ? NAN : (double)ts * av_q2d(s->time_base) - (in->start_time != AV_NOPTS_VALUE ? in->start_time / (double)AV_TIME_BASE : 0);
}

static void clock_words(double s, char *o, size_t n) {
    int t = (int)(s + .5);
    if (t >= 3600) snprintf(o, n, "%d:%02d:%02d", t / 3600, t / 60 % 60, t % 60);
    else snprintf(o, n, "%d:%02d", t / 60, t % 60);
}

_Noreturn static void film(struct track *v, bool loop_only) {
    int turn = turn_of(v->st->codecpar);
    AVFrame *f = first(v, NULL);
    if (!f) fail("It looks damaged");
    AVRational sar = av_guess_sample_aspect_ratio(in, v->st, f);
    double w = f->width * (sar.num > 0 && sar.den > 0 ? av_q2d(sar) : 1), h = f->height;
    if (turn & 1) { double x = w; w = h, h = x; }
    int fw, fh;
    fit(B, w, h, w < 640 && h < 480 ? 2 : 1, &fw, &fh);
    // a clip that doesn't move is a picture
    bool sound = au.i >= 0;
    say(B_SIZE, fw, fh, (loop_only ? 0 : F_PLAYS) | (sound ? F_SOUND : 0), 0, NULL);
    char t[32] = "";
    clock_words(len, t, sizeof t);
    if (loop_only) facts("%.0f × %.0f", w, h);
    else facts("%s · %.0f × %.0f", t, w, h);
    AVPacket *p = av_packet_alloc();
    bool end = false, have = true, fresh = true;
    double due = 0, shift = stamp(v->st, f->best_effort_timestamp);
    if (isnan(shift)) shift = 0;
    int behind = 0;
    playing = false;
    tell_time();
    double told = 0;
    // a moving picture has no play message of its own: it moves once it's seen
    for (;;) {
        if (have) {
            double at = stamp(v->st, f->best_effort_timestamp);
            due = isnan(at) ? due + .04 : at;
            if (fresh) due = MAX(0, due - shift), shift = 0;
            // wait until it's due, feeding the sound meanwhile
            while (seek_to < 0 && !fresh) {
                if (!playing) {
                    if (loop_only && B->shown) playing = true, t0 = now_s() - pos;
                    else {
                        listen(3600);
                        continue;
                    }
                }
                double left = due - place();
                pcm_send(place(), place() + .12);
                if (now_s() - told > .5) told = now_s(), tell_time();
                if (left <= .002) break;
                listen(MIN(left, .03));
            }
            if (seek_to < 0) {
                double late = fresh ? 0 : place() - due;
                // when this PC can't keep up, some pictures are left out, then the decoder leaves out the ones nothing depends on
                bool skip = late > .05 && behind < 5;
                behind = skip ? behind + 1 : 0;
                v->c->skip_frame = late > .25 ? AVDISCARD_NONREF : late < .02 ? AVDISCARD_DEFAULT : v->c->skip_frame;
                if (!skip) {
                    int k = slot_get(B);
                    put(f, turn, slot_px(B, k), fw, fh, fresh);
                    frame(B, k, fw, fh, 1);
                }
                fresh = false;
            }
            av_frame_unref(f);
            have = false;
        }
        listen(0);
        if (seek_to >= 0) {
            jump(seek_to);
            avcodec_flush_buffers(v->c);
            v->c->skip_frame = AVDISCARD_DEFAULT;
            // show where it landed, also when it's paused
            double to = seek_to;
            seek_to = -1, end = false;
            for (int i = 0; i < 2000 && !have; i++) {
                int r = av_read_frame(in, p);
                if (r < 0) break;
                if (p->stream_index == v->i) avcodec_send_packet(v->c, p);
                av_packet_unref(p);
                while (!avcodec_receive_frame(v->c, f)) {
                    double at = stamp(v->st, f->best_effort_timestamp);
                    if (isnan(at) || at >= to - .02) { have = true; break; }
                    av_frame_unref(f);
                }
            }
            pos = to, t0 = now_s() - pos, fresh = have, behind = 0;
            tell_time();
            continue;
        }
        int r = avcodec_receive_frame(v->c, f);
        if (!r) { have = true; continue; }
        if (r == AVERROR_EOF || (r < 0 && r != AVERROR(EAGAIN)) || end) {
            // around again. One picture only: nothing to play.
            if (!playing && !loop_only) { listen(3600); continue; }
            if (due <= 0 && loop_only) rest(B);
            double wait = MAX(due + .03, loop_only ? 0 : len) - place();
            while (wait > 0 && seek_to < 0) listen(MIN(wait, .05)), wait -= .05;
            if (seek_to < 0) seek_to = 0;
            continue;
        }
        r = av_read_frame(in, p);
        if (r < 0) {
            end = true;
            avcodec_send_packet(v->c, NULL);
            continue;
        }
        if (p->stream_index == v->i) avcodec_send_packet(v->c, p);
        else if (p->stream_index == au.i && heard && avcodec_send_packet(au.c, p) >= 0) {
            AVFrame *a = av_frame_alloc();
            while (!avcodec_receive_frame(au.c, a)) pcm_add(a, stamp(au.st, a->best_effort_timestamp));
            av_frame_free(&a);
        }
        av_packet_unref(p);
    }
}

// ------------------------------------------------------------------------------------------ a song: its cover, its name, its shape
#define SONG_W 760
#define SONG_H 330
#define BARS 96
static float shape[BARS];
static cairo_surface_t *cover;
static const char *tag(const char *k) {
    AVDictionaryEntry *e = av_dict_get(in->metadata, k, NULL, 0);
    if (!e && au.st) e = av_dict_get(au.st->metadata, k, NULL, 0);
    return e && *e->value && g_utf8_validate(e->value, -1, NULL) ? e->value : NULL;
}
static void words(cairo_t *cr, const char *s, double x, double y, double max, double px, int weight, struct rgb c, double a) {
    if (!s) return;
    PangoLayout *l = pango_cairo_create_layout(cr);
    PangoFontDescription *f = pango_font_description_from_string(B->font);
    pango_font_description_set_absolute_size(f, px * PANGO_SCALE);
    pango_font_description_set_weight(f, (PangoWeight)weight);
    pango_layout_set_font_description(l, f);
    pango_layout_set_single_paragraph_mode(l, TRUE);
    pango_layout_set_text(l, s, -1);
    pango_layout_set_width(l, (int)(max * PANGO_SCALE));
    pango_layout_set_ellipsize(l, PANGO_ELLIPSIZE_END);
    cairo_set_source_rgba(cr, c.r, c.g, c.b, a);
    cairo_move_to(cr, x, y - pango_layout_get_baseline(l) / (double)PANGO_SCALE);
    pango_cairo_show_layout(cr, l);
    pango_font_description_free(f);
    g_object_unref(l);
}
static struct rgb blend(struct rgb a, struct rgb b, float k) { return (struct rgb){a.r + (b.r - a.r) * k, a.g + (b.g - a.g) * k, a.b + (b.b - a.b) * k}; }
static struct rgb hue(double t) {
    double p = MIN(MAX(t, 0), 1) * (B->nrainbow - 1);
    int i = (int)p;
    return i + 1 < B->nrainbow ? blend(B->rainbow[i], B->rainbow[i + 1], (float)(p - i)) : B->rainbow[B->nrainbow - 1];
}
static void corner(cairo_t *cr, double x, double y, double w, double h, double c) {
    cairo_new_path(cr);
    cairo_move_to(cr, x + c, y), cairo_line_to(cr, x + w, y), cairo_line_to(cr, x + w, y + h - c);
    cairo_line_to(cr, x + w - c, y + h), cairo_line_to(cr, x, y + h), cairo_line_to(cr, x, y + c);
    cairo_close_path(cr);
}
static void song_frame(int w, int h) {
    int k = slot_get(B);
    cairo_surface_t *s = cairo_image_surface_create_for_data(slot_px(B, k), CAIRO_FORMAT_RGB24, w, h, w * 4);
    cairo_t *cr = cairo_create(s);
    struct rgb ground = blend(B->bg, B->surface, .2f), white = {1, 1, 1};
    cairo_set_source_rgb(cr, ground.r, ground.g, ground.b);
    cairo_paint(cr);
    cairo_scale(cr, (double)w / SONG_W, (double)h / SONG_H);
    double cx = 28, cy = 28, cs = SONG_H - 56, x = cx + cs + 34, r = SONG_W - x - 30;
    if (cover) {
        // its own colors, far out of focus, behind everything
        double cw = cairo_image_surface_get_width(cover), ch = cairo_image_surface_get_height(cover), z = cs / MIN(cw, ch);
        cairo_save(cr);
        corner(cr, cx, cy, cs, cs, 18);
        cairo_clip(cr);
        cairo_translate(cr, cx + (cs - cw * z) / 2, cy + (cs - ch * z) / 2);
        cairo_scale(cr, z, z);
        cairo_set_source_surface(cr, cover, 0, 0);
        cairo_pattern_set_filter(cairo_get_source(cr), CAIRO_FILTER_GOOD);
        cairo_paint(cr);
        cairo_restore(cr);
    } else {
        // no cover: a record of the house's own
        double mx = cx + cs / 2, my = cy + cs / 2;
        corner(cr, cx, cy, cs, cs, 18);
        cairo_pattern_t *p = cairo_pattern_create_linear(cx, cy, cx + cs, cy + cs);
        struct rgb a = blend(ground, B->accent2, .55f), z = blend(ground, B->accent, .5f);
        cairo_pattern_add_color_stop_rgb(p, 0, a.r, a.g, a.b);
        cairo_pattern_add_color_stop_rgb(p, 1, z.r, z.g, z.b);
        cairo_set_source(cr, p);
        cairo_fill(cr);
        cairo_pattern_destroy(p);
        cairo_set_source_rgb(cr, .04, .04, .06);
        cairo_arc(cr, mx, my, cs * .39, 0, 7);
        cairo_fill(cr);
        cairo_set_line_width(cr, 1);
        for (int i = 0; i < 9; i++) {
            struct rgb q = hue(i / 8.0);
            cairo_set_source_rgba(cr, q.r, q.g, q.b, .34);
            cairo_arc(cr, mx, my, cs * (.17 + .023 * i), 0, 7);
            cairo_stroke(cr);
        }
        cairo_set_source_rgb(cr, B->warn.r, B->warn.g, B->warn.b);
        cairo_arc(cr, mx, my, cs * .12, 0, 7);
        cairo_fill(cr);
        cairo_set_source_rgb(cr, .04, .04, .06);
        cairo_arc(cr, mx, my, cs * .022, 0, 7);
        cairo_fill(cr);
    }
    corner(cr, cx, cy, cs, cs, 18);
    cairo_pattern_t *e = cairo_pattern_create_linear(cx, cy, cx + cs, cy + cs);
    for (int i = 0; i < B->nrainbow; i++) {
        struct rgb q = B->rainbow[i];
        cairo_pattern_add_color_stop_rgba(e, B->nrainbow > 1 ? (double)i / (B->nrainbow - 1) : 0, q.r, q.g, q.b, .9);
    }
    cairo_set_source(cr, e);
    cairo_set_line_width(cr, 1.6);
    cairo_stroke(cr);
    cairo_pattern_destroy(e);
    const char *title = tag("title"), *artist = tag("artist"), *album = tag("album");
    words(cr, title ? title : B->name, x, cy + 42, r, 27, 750, B->fg, 1);
    words(cr, artist ? artist : tag("album_artist"), x, cy + 74, r, 17, 600, blend(B->accent, B->fg, .15f), 1);
    words(cr, album, x, cy + 100, r, 14.5, 450, blend(B->muted, B->fg, .3f), 1);
    // the song's loudness from start to end, lit as far as it has played
    double base = cy + cs - 34, tall = 74, step = r / BARS, at = len > 0 ? place() / len : 0;
    for (int i = 0; i < BARS; i++) {
        double t = (i + .5) / BARS, a = MAX(2, shape[i] * tall);
        bool lit = playing || pos > 0 ? t <= at : true;
        struct rgb q = hue(t);
        if (!lit) q = blend(B->surface, q, .28f);
        cairo_set_source_rgb(cr, q.r, q.g, q.b);
        cairo_rectangle(cr, x + i * step, base - a, step - 1.6, a);
        cairo_fill(cr);
        cairo_set_source_rgba(cr, q.r, q.g, q.b, .22);
        cairo_rectangle(cr, x + i * step, base + 2, step - 1.6, a * .2);
        cairo_fill(cr);
    }
    char now_[32], all[32];
    clock_words(place(), now_, sizeof now_), clock_words(len, all, sizeof all);
    struct rgb soft = blend(B->muted, B->fg, .3f);
    if (playing || pos > 0) words(cr, now_, x, cy + cs, 80, 13, 500, blend(soft, white, .2f), 1);
    else words(cr, "Click to play", x, cy + cs, r - 70, 13, 500, soft, 1);
    PangoLayout *l = pango_cairo_create_layout(cr);
    g_object_unref(l);
    words(cr, all, x + r - (len >= 3600 ? 52 : len >= 600 ? 36 : 28), cy + cs, 60, 13, 500, soft, 1);
    cairo_destroy(cr);
    cairo_surface_destroy(s);
    frame(B, k, w, h, 1);
}
_Noreturn static void song(const AVPacket *pic) {
    int fw, fh;
    fit(B, SONG_W * B->scale, SONG_H * B->scale, 1, &fw, &fh);
    say(B_SIZE, fw, fh, F_PLAYS | F_SOUND | F_MUSIC, 0, NULL);
    char t[32];
    clock_words(len, t, sizeof t);
    int kb = (int)((in->bit_rate > 0 ? in->bit_rate : au.st->codecpar->bit_rate) / 1000);
    if (kb > 0) facts("%s · %d kbit/s", t, kb);
    else facts("%s", t);
    if (pic) {
        struct track c;
        AVPacket *one = av_packet_clone(pic);
        AVFrame *f = one && track_open(&c, pic->stream_index, 1) ? first(&c, one) : NULL;
        if (f) {
            double z = MIN(1, 2.0 * SONG_H * B->scale / MIN(f->width, f->height));
            int cw = (int)MAX(1, f->width * z), ch = (int)MAX(1, f->height * z);
            if (cw <= MAX_W && ch <= MAX_H) {
                cover = cairo_image_surface_create(CAIRO_FORMAT_RGB24, cw, ch);
                put(f, 0, cairo_image_surface_get_data(cover), cw, ch, true);
                cairo_surface_mark_dirty(cover);
            }
        }
    }
    tell_time();
    song_frame(fw, fh);
    // its shape: read once from end to end, drawn as it comes in
    AVPacket *p = av_packet_alloc();
    AVFrame *a = av_frame_alloc();
    double top = 1e-6, drawn = now_s();
    float raw_[BARS] = {0};
    while (len > 0 && !playing && seek_to < 0 && av_read_frame(in, p) >= 0) {
        if (p->stream_index == au.i && avcodec_send_packet(au.c, p) >= 0)
            while (!avcodec_receive_frame(au.c, a)) {
                double at = stamp(au.st, a->best_effort_timestamp);
                int i = isnan(at) ? -1 : (int)(at / len * BARS);
                if (i < 0 || i >= BARS) continue;
                npcm = 0;
                pcm_add(a, 0);
                const int16_t *q = (const int16_t *)(const void *)pcm;
                double sum = 0;
                size_t n = npcm / 2;
                for (size_t j = 0; j < n; j += 2) sum += (double)q[j] * q[j];
                if (n) raw_[i] = MAX(raw_[i], (float)sqrt(sum / (double)((n + 1) / 2)));
                top = MAX(top, raw_[i]);
            }
        av_packet_unref(p);
        listen(0);
        if (now_s() - drawn > .12 && B->shown) {
            for (int i = 0; i < BARS; i++) shape[i] = powf((float)(raw_[i] / top), .8f);
            drawn = now_s();
            song_frame(fw, fh);
        }
    }
    av_packet_unref(p);
    for (int i = 0; i < BARS; i++) shape[i] = powf((float)(raw_[i] / top), .8f);
    song_frame(fw, fh);
    jump(seek_to >= 0 ? seek_to : 0);
    seek_to = -1;
    bool end = false;
    double told = 0;
    for (;;) {
        if (seek_to >= 0) {
            jump(seek_to);
            seek_to = -1, end = false, told = 0;
            if (!playing) song_frame(fw, fh), tell_time();
        }
        if (!playing) {
            listen(3600);
            continue;
        }
        if (now_s() - told > .12) {
            if ((int)(told * 2) != (int)(now_s() * 2)) tell_time();
            told = now_s();
            song_frame(fw, fh);
        }
        while (!end && npcm < RATE * 4 / 2) {
            if (av_read_frame(in, p) < 0) {
                end = true;
                break;
            }
            if (p->stream_index == au.i && avcodec_send_packet(au.c, p) >= 0)
                while (!avcodec_receive_frame(au.c, a)) pcm_add(a, stamp(au.st, a->best_effort_timestamp));
            av_packet_unref(p);
        }
        pcm_send(place(), place() + .12);
        if (end && !npcm) {
            playing = false, pos = 0, end = false;
            heard = false;
            jump(0);
            tell_time();
            song_frame(fw, fh);
            continue;
        }
        listen(.03);
    }
}

EXPORT void peek_run(struct box *b) {
    B = b;
    av_log_set_level(AV_LOG_QUIET);
    fcntl(FD_SOUND, F_SETFL, O_NONBLOCK);
    in = avformat_alloc_context();
    unsigned char *buf = av_malloc(1 << 16);
    if (!in || !buf) fail("");
    in->pb = avio_alloc_context(buf, 1 << 16, 0, NULL, f_read, NULL, f_seek);
    in->io_open = f_no;
    in->probesize = 4 << 20;
    in->max_analyze_duration = AV_TIME_BASE;
    if (avformat_open_input(&in, b->name, NULL, NULL) < 0 || avformat_find_stream_info(in, NULL) < 0) fail("It can't be shown");
    for (unsigned i = 0; i < in->nb_stream_groups; i++)
        if (in->stream_groups[i]->type == AV_STREAM_GROUP_PARAMS_TILE_GRID && !(in->stream_groups[i]->disposition & AV_DISPOSITION_DEPENDENT)) {
            tiles(in->stream_groups[i]);
            fail("It looks damaged");
        }
    int vi = av_find_best_stream(in, AVMEDIA_TYPE_VIDEO, -1, -1, NULL, 0), ai = av_find_best_stream(in, AVMEDIA_TYPE_AUDIO, -1, -1, NULL, 0);
    AVStream *vs = vi >= 0 ? in->streams[vi] : NULL;
    bool pic = vs && vs->disposition & AV_DISPOSITION_ATTACHED_PIC;
    au.i = -1;
    if (ai >= 0) track_open(&au, ai, 1);
    len = in->duration > 0 ? in->duration / (double)AV_TIME_BASE : 0;
    if (au.i >= 0 && (!vs || pic)) song(pic ? &vs->attached_pic : NULL);
    struct track v;
    if (!vs || !track_open(&v, vi, 0)) fail("It can't be shown");
    bool one = vs->nb_frames == 1 || (len <= 0 && strstr(in->iformat->name, "_pipe"));
    bool moves = !one && au.i < 0 && (strstr(in->iformat->name, "gif") || strstr(in->iformat->name, "apng") || strstr(in->iformat->name, "webp") ||
                                      strstr(in->iformat->name, "jpegxl_anim") || !strcmp(b->ext, "avif") || !strcmp(b->ext, "avifs"));
    if (one || strstr(in->iformat->name, "_pipe") || strstr(in->iformat->name, "image2")) {
        AVFrame *f = first(&v, NULL);
        if (!f) fail("It looks damaged");
        still(f, turn_of(vs->codecpar), f->width, f->height);
    }
    film(&v, moves);
}
