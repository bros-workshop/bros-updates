// image.c - PNG/JPEG/WebP decoding, run in `bouncer image-helper` (a separate process: album art comes
// from other programs or the web, and a decoder bug must not take the lock screen down with it).
// Wire format helper -> locker: "BIMG" u32 w u32 h, then w*h*4 bytes RGBA (straight alpha).
// SPDX-License-Identifier: MIT
#include "bouncer.h"
#include "image.h"

#include <errno.h>
#include <fcntl.h>
#include <png.h>
#include <poll.h>
#include <signal.h>
#include <spawn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <turbojpeg.h>
#include <unistd.h>
#include <webp/decode.h>

extern char **environ;

#define MAX_PIXELS (8192u * 8192u)
#define MAX_FILE (48u << 20)

void image_free(struct image *img) {
    if (!img) return;
    free(img->rgba);
    img->rgba = NULL;
    img->w = img->h = 0;
}

// Area-average downscale so the image fits maxw x maxh (aspect kept). Never upscales.
static bool fit(struct image *img, int maxw, int maxh) {
    if (maxw <= 0 || maxh <= 0 || (img->w <= maxw && img->h <= maxh)) return true;
    double s = img->w / (double)maxw > img->h / (double)maxh ? maxw / (double)img->w : maxh / (double)img->h;
    int nw = (int)(img->w * s + 0.5), nh = (int)(img->h * s + 0.5);
    if (nw < 1) nw = 1;
    if (nh < 1) nh = 1;
    uint8_t *out = malloc((size_t)nw * nh * 4);
    if (!out) return false;
    for (int y = 0; y < nh; y++) {
        int y0 = (int)((double)y * img->h / nh), y1 = (int)((double)(y + 1) * img->h / nh);
        if (y1 <= y0) y1 = y0 + 1;
        for (int x = 0; x < nw; x++) {
            int x0 = (int)((double)x * img->w / nw), x1 = (int)((double)(x + 1) * img->w / nw);
            if (x1 <= x0) x1 = x0 + 1;
            // premultiplied accumulation so transparent pixels don't bleed color
            double acc[4] = {0, 0, 0, 0};
            int cnt = 0;
            for (int yy = y0; yy < y1 && yy < img->h; yy++) {
                const uint8_t *row = img->rgba + ((size_t)yy * img->w) * 4;
                for (int xx = x0; xx < x1 && xx < img->w; xx++) {
                    const uint8_t *p = row + xx * 4;
                    double a = p[3] / 255.0;
                    acc[0] += p[0] * a;
                    acc[1] += p[1] * a;
                    acc[2] += p[2] * a;
                    acc[3] += p[3];
                    cnt++;
                }
            }
            uint8_t *q = out + ((size_t)y * nw + x) * 4;
            double a = acc[3] / cnt;
            for (int c = 0; c < 3; c++) q[c] = a > 0 ? (uint8_t)(acc[c] / cnt / (a / 255.0) + 0.5 > 255 ? 255 : acc[c] / cnt / (a / 255.0) + 0.5) : 0;
            q[3] = (uint8_t)(a + 0.5);
        }
    }
    free(img->rgba);
    img->rgba = out;
    img->w = nw;
    img->h = nh;
    return true;
}

static bool decode_png(const uint8_t *data, size_t len, struct image *out) {
    png_image pi;
    memset(&pi, 0, sizeof pi);
    pi.version = PNG_IMAGE_VERSION;
    if (!png_image_begin_read_from_memory(&pi, data, len)) return false;
    if ((size_t)pi.width * pi.height > MAX_PIXELS) {
        png_image_free(&pi);
        return false;
    }
    pi.format = PNG_FORMAT_RGBA;
    out->rgba = malloc(PNG_IMAGE_SIZE(pi));
    if (!out->rgba) {
        png_image_free(&pi);
        return false;
    }
    if (!png_image_finish_read(&pi, NULL, out->rgba, 0, NULL)) {
        free(out->rgba);
        out->rgba = NULL;
        png_image_free(&pi);
        return false;
    }
    out->w = (int)pi.width;
    out->h = (int)pi.height;
    return true;
}

static bool decode_jpeg(const uint8_t *data, size_t len, struct image *out) {
    tjhandle tj = tj3Init(TJINIT_DECOMPRESS);
    if (!tj) return false;
    bool ok = false;
    if (tj3DecompressHeader(tj, data, len) == 0) {
        int w = tj3Get(tj, TJPARAM_JPEGWIDTH), h = tj3Get(tj, TJPARAM_JPEGHEIGHT);
        if (w > 0 && h > 0 && (size_t)w * h <= MAX_PIXELS) {
            out->rgba = malloc((size_t)w * h * 4);
            if (out->rgba && tj3Decompress8(tj, data, len, out->rgba, 0, TJPF_RGBA) == 0) {
                out->w = w;
                out->h = h;
                ok = true;
            } else {
                free(out->rgba);
                out->rgba = NULL;
            }
        }
    }
    tj3Destroy(tj);
    return ok;
}

static bool decode_webp(const uint8_t *data, size_t len, struct image *out) {
    int w, h;
    if (!WebPGetInfo(data, len, &w, &h) || (size_t)w * h > MAX_PIXELS) return false;
    uint8_t *px = WebPDecodeRGBA(data, len, &w, &h);
    if (!px) return false;
    out->rgba = malloc((size_t)w * h * 4);
    if (out->rgba) memcpy(out->rgba, px, (size_t)w * h * 4);
    WebPFree(px);
    if (!out->rgba) return false;
    out->w = w;
    out->h = h;
    return true;
}

bool image_decode_file(const char *path, int maxw, int maxh, struct image *out) {
    memset(out, 0, sizeof *out);
    size_t len;
    uint8_t *data = (uint8_t *)read_file(path, MAX_FILE, &len);
    if (!data) return false;
    bool ok = false;
    if (len > 8 && !memcmp(data, "\x89PNG\r\n\x1a\n", 8)) ok = decode_png(data, len, out);
    else if (len > 3 && data[0] == 0xFF && data[1] == 0xD8 && data[2] == 0xFF) ok = decode_jpeg(data, len, out);
    else if (len > 12 && !memcmp(data, "RIFF", 4) && !memcmp(data + 8, "WEBP", 4)) ok = decode_webp(data, len, out);
    free(data);
    if (ok && !fit(out, maxw, maxh)) {
        image_free(out);
        ok = false;
    }
    return ok;
}

// ------------------------------------------------------------------------------------------ helper side
static int percent_decode(char *s) {
    char *o = s;
    for (char *p = s; *p; p++) {
        if (*p == '%' && p[1] && p[2]) {
            char hex[3] = {p[1], p[2], 0};
            char *end;
            long v = strtol(hex, &end, 16);
            if (*end || v <= 0) return -1;
            *o++ = (char)v;
            p += 2;
        } else *o++ = *p;
    }
    *o = 0;
    return 0;
}

static bool fetch(const char *url, char *tmp, size_t tmpsz) {
    snprintf(tmp, tmpsz, "%s/art-XXXXXX", bro_runtime_dir());
    int fd = mkstemp(tmp);
    if (fd < 0) return false;
    close(fd);
    char *argv[] = {"curl", "-sSfL", "--max-time", "4", "--max-filesize", "8000000", "--proto", "=https,http", "--max-redirs", "3",
                    "-o", tmp, "--", (char *)url, NULL};
    pid_t pid;
    if (posix_spawnp(&pid, "curl", NULL, NULL, argv, environ) != 0) {
        unlink(tmp);
        return false;
    }
    int st = 0;
    waitpid(pid, &st, 0);
    if (!WIFEXITED(st) || WEXITSTATUS(st) != 0) {
        unlink(tmp);
        return false;
    }
    return true;
}

int image_helper_main(int argc, char **argv) {
    if (argc < 5) return 64;
    alarm(8);
#if !defined(__SANITIZE_ADDRESS__)  // ASan reserves terabytes of shadow address space; the cap is for real builds
    struct rlimit rl = {512u << 20, 512u << 20};
    setrlimit(RLIMIT_AS, &rl);
#endif
    char path[PATH_MAX];
    snprintf(path, sizeof path, "%s", argv[2]);
    int maxw = atoi(argv[3]), maxh = atoi(argv[4]);
    bool net = argc > 5 && !strcmp(argv[5], "net");
    char tmp[PATH_MAX] = "";
    const char *file = path;
    if (!strncmp(path, "file://", 7)) {
        file = path + 7;
        if (percent_decode((char *)file) < 0) return 1;
    } else if (!strncmp(path, "https://", 8) || !strncmp(path, "http://", 7)) {
        if (!net || !fetch(path, tmp, sizeof tmp)) return 1;
        file = tmp;
    }
    struct image img;
    bool ok = image_decode_file(file, maxw, maxh, &img);
    if (tmp[0]) unlink(tmp);
    if (!ok) return 1;
    uint32_t hdr[3];
    memcpy(&hdr[0], "BIMG", 4);
    hdr[1] = (uint32_t)img.w;
    hdr[2] = (uint32_t)img.h;
    bool w = write_full(1, hdr, sizeof hdr) && write_full(1, img.rgba, (size_t)img.w * img.h * 4);
    image_free(&img);
    return w ? 0 : 1;
}

// ------------------------------------------------------------------------------------------ locker side
bool image_job_start(struct image_job *j, const char *src, int maxw, int maxh, bool net, int timeout_ms) {
    memset(j, 0, sizeof *j);
    j->fd = -1;
    j->pid = -1;
    int p[2];
    if (pipe2(p, O_CLOEXEC) < 0) return false;
    posix_spawn_file_actions_t fa;
    posix_spawn_file_actions_init(&fa);
    posix_spawn_file_actions_adddup2(&fa, p[1], 1);
    char ws[16], hs[16];
    snprintf(ws, sizeof ws, "%d", maxw);
    snprintf(hs, sizeof hs, "%d", maxh);
    char *argv[] = {"bouncer", "image-helper", (char *)src, ws, hs, net ? "net" : "local", NULL};
    int rc = posix_spawn(&j->pid, self_exe(), &fa, NULL, argv, environ);
    posix_spawn_file_actions_destroy(&fa);
    close(p[1]);
    if (rc != 0) {
        close(p[0]);
        j->pid = -1;
        return false;
    }
    set_nonblock(p[0]);
    j->fd = p[0];
    j->deadline = now_s() + timeout_ms / 1000.0;
    // +1: room for the read that returns EOF after a payload that exactly fills the maximum
    j->maxbytes = 12 + (size_t)(maxw > 0 ? maxw : 8192) * (maxh > 0 ? maxh : 8192) * 4 + 1;
    return true;
}

void image_job_cancel(struct image_job *j) {
    if (j->fd >= 0) close(j->fd);
    j->fd = -1;
    if (j->pid > 0) {
        kill(j->pid, SIGKILL);
        waitpid(j->pid, NULL, 0);
    }
    j->pid = -1;
    free(j->buf);
    j->buf = NULL;
    j->len = j->cap = 0;
}

int image_job_poll(struct image_job *j, struct image *out) {
    if (j->fd < 0) return -1;
    for (;;) {
        if (j->len == j->cap) {
            size_t ncap = j->cap ? j->cap * 2 : 1 << 16;
            if (ncap > j->maxbytes) ncap = j->maxbytes;
            if (ncap <= j->cap) {
                image_job_cancel(j);
                return -1;
            }
            uint8_t *nb = realloc(j->buf, ncap);
            if (!nb) {
                image_job_cancel(j);
                return -1;
            }
            j->buf = nb;
            j->cap = ncap;
        }
        ssize_t r = read(j->fd, j->buf + j->len, j->cap - j->len);
        if (r < 0 && errno == EINTR) continue;
        if (r < 0 && errno == EAGAIN) {
            if (now_s() > j->deadline) {
                image_job_cancel(j);
                return -1;
            }
            return 0;
        }
        if (r == 0) break;
        if (r < 0) {
            image_job_cancel(j);
            return -1;
        }
        j->len += (size_t)r;
    }
    close(j->fd);
    j->fd = -1;
    int st = 0;
    waitpid(j->pid, &st, 0);
    j->pid = -1;
    int res = -1;
    if (WIFEXITED(st) && WEXITSTATUS(st) == 0 && j->len >= 12 && !memcmp(j->buf, "BIMG", 4)) {
        uint32_t w, h;
        memcpy(&w, j->buf + 4, 4);
        memcpy(&h, j->buf + 8, 4);
        if (w && h && w <= 16384 && h <= 16384 && j->len == 12 + (size_t)w * h * 4) {
            out->w = (int)w;
            out->h = (int)h;
            out->rgba = malloc((size_t)w * h * 4);
            if (out->rgba) {
                memcpy(out->rgba, j->buf + 12, (size_t)w * h * 4);
                res = 1;
            }
        }
    }
    free(j->buf);
    j->buf = NULL;
    j->len = j->cap = 0;
    return res;
}

bool image_load(const char *src, int maxw, int maxh, bool net, struct image *out, int timeout_ms) {
    struct image_job j;
    memset(out, 0, sizeof *out);
    if (!image_job_start(&j, src, maxw, maxh, net, timeout_ms)) return false;
    for (;;) {
        int r = image_job_poll(&j, out);
        if (r != 0) return r > 0;
        struct pollfd pfd = {j.fd, POLLIN, 0};
        int left = (int)((j.deadline - now_s()) * 1000);
        if (left < 0) left = 0;
        poll(&pfd, 1, left > 50 ? 50 : left);
    }
}
