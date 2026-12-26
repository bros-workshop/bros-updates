// box.c - hyprbro-peek-box: reads one file for the peek, inside bwrap (boxes.c starts it). No network, no home folder,
// no display. It looks at the first bytes, loads the part that knows this kind of file, and paints into shared memory.
// SPDX-License-Identifier: MIT
#define _GNU_SOURCE
#include "box.h"

#include <ctype.h>
#include <dlfcn.h>
#include <errno.h>
#include <poll.h>
#include <seccomp.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/prctl.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

static double slow = 1;      // PEEK_SLOW, for filming the peek on a busy PC: the box's clock runs this many times slower
double now_s(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return ((double)t.tv_sec + (double)t.tv_nsec / 1e9) / slow;
}

static void post(const struct msg *m) {
    if (send(FD_SOCK, m, sizeof *m, MSG_NOSIGNAL) < 0 && errno != EAGAIN) _exit(0);
}
void say(uint32_t type, int a, int b, int c, int d, const char *text) {
    struct msg m = {.type = type, .a = a, .b = b, .c = c, .d = d};
    if (text) snprintf(m.text, sizeof m.text, "%s", text);
    post(&m);
}
void facts(const char *fmt, ...) {
    struct msg m = {.type = B_FACTS};
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(m.text, sizeof m.text, fmt, ap);
    va_end(ap);
    post(&m);
}
void fail(const char *why) {
    say(B_FAIL, 0, 0, 0, 0, why);
    _exit(0);
}

bool hear(struct box *b, struct msg *m, int ms) {
    double end = now_s() + ms / 1000.0;
    for (;;) {
        struct pollfd p = {.fd = FD_SOCK, .events = POLLIN};
        int left = ms < 0 ? -1 : (int)((end - now_s()) * slow * 1000 + .999);
        if (ms >= 0 && left < 0) left = 0;
        int r = poll(&p, 1, left);
        if (r < 0 && errno == EINTR) continue;
        if (r == 0) return false;
        ssize_t n = recv(FD_SOCK, m, sizeof *m, 0);
        if (n != sizeof *m) _exit(0);
        if (m->type == P_FREE) {
            if (m->a >= 0 && m->a < SLOTS) b->busy[m->a] = false;
            return true;
        }
        if (m->type == P_GO) b->shown = true;
        return true;
    }
}
void rest(struct box *b) {
    struct msg m;
    for (;;) hear(b, &m, -1);
}

uint8_t *slot_px(struct box *b, int slot) { return b->mem + (size_t)slot * SLOT_BYTES; }
int slot_get(struct box *b) {
    struct msg m;
    for (;;) {
        for (int i = 0; i < SLOTS; i++)
            if (!b->busy[i]) return i;
        hear(b, &m, -1);
    }
}
void frame(struct box *b, int slot, int w, int h, int stage) {
    b->busy[slot] = true;
    say(B_FRAME, slot, w, h, stage, NULL);
}

int grid(struct box *b, double px) {
    int l = (int)((px + .01) / b->scale);
    if (l < 1) l = 1;
    for (; l > 1 && (int)(l * b->scale + .5) > (int)(px + .01); l--) {}
    return MAX(1, (int)(l * b->scale + .5));
}
bool on_grid(struct box *b, int px) { return grid(b, px) == px; }
void fit(struct box *b, double w, double h, double grow, int *ow, int *oh) {
    if (!(w >= 1)) w = 1;
    if (!(h >= 1)) h = 1;
    double k = MIN(b->maxw / w, b->maxh / h);
    if (k > grow) k = grow;
    *ow = MIN(grid(b, MAX(1, w * k)), b->maxw);
    *oh = MIN(grid(b, MAX(1, h * k)), b->maxh);
}

// The kernel calls no reader of files has a use for. bwrap already took the network, the files and the rights away.
static void shut_doors(void) {
    static const int no[] = {SCMP_SYS(ptrace), SCMP_SYS(process_vm_readv), SCMP_SYS(process_vm_writev), SCMP_SYS(bpf),
        SCMP_SYS(perf_event_open), SCMP_SYS(userfaultfd), SCMP_SYS(io_uring_setup), SCMP_SYS(io_uring_enter),
        SCMP_SYS(io_uring_register), SCMP_SYS(keyctl), SCMP_SYS(add_key), SCMP_SYS(request_key), SCMP_SYS(mount),
        SCMP_SYS(umount2), SCMP_SYS(fsopen), SCMP_SYS(open_tree), SCMP_SYS(move_mount), SCMP_SYS(unshare), SCMP_SYS(setns),
        SCMP_SYS(pivot_root), SCMP_SYS(chroot), SCMP_SYS(socket), SCMP_SYS(connect), SCMP_SYS(bind), SCMP_SYS(kexec_load),
        SCMP_SYS(init_module), SCMP_SYS(finit_module), SCMP_SYS(personality), SCMP_SYS(acct), SCMP_SYS(swapon)};
    scmp_filter_ctx c = seccomp_init(SCMP_ACT_ALLOW);
    if (!c) _exit(1);
    for (size_t i = 0; i < sizeof no / sizeof *no; i++)
        if (seccomp_rule_add(c, SCMP_ACT_ERRNO(EPERM), no[i], 0) < 0) _exit(1);
    if (seccomp_load(c) < 0) _exit(1);
    seccomp_release(c);
}

static bool is(const struct box *b, int at, const char *magic, int n) {
    return b->nhead >= at + n && !memcmp(b->head + at, magic, (size_t)n);
}
static bool one_of(const char *ext, const char *list) {
    size_t n = strlen(ext);
    if (!n) return false;
    for (const char *p = list; (p = strstr(p, ext)); p += n)
        if ((p == list || p[-1] == ' ') && (p[n] == ' ' || !p[n])) return true;
    return false;
}
static bool texty(const struct box *b) {
    if (is(b, 0, "\xff\xfe", 2) || is(b, 0, "\xfe\xff", 2)) return true;
    int odd = 0;
    for (int i = 0; i < b->nhead; i++) {
        uint8_t c = b->head[i];
        if (!c) return false;
        if (c < 32 && c != '\t' && c != '\n' && c != '\r' && c != '\f' && c != 27) odd++;
    }
    return odd * 50 <= b->nhead;
}

// which part reads it: by its first bytes, then by its name
static const char *part(const struct box *b) {
    static const char *raw = "dng cr2 cr3 crw nef nrw arw srf sr2 orf rw2 raf pef srw x3f 3fr erf kdc mrw iiq rwl";
    static const char *office = "docx docm dotx xlsx xlsm pptx pptm ppsx odt ott ods odp odg epub";
    static const char *film = "mp4 m4v mov mkv webm avi mpg mpeg ts m2ts mts wmv flv ogv 3gp mp3 m4a aac flac ogg oga opus wav wma aiff aif "
        "ape mka mid webp gif apng avif avifs heic heif hif jxl tif tiff bmp dib tga psd qoi exr dds jp2 j2k ico cur pcx hdr ppm pgm pbm pnm "
        "amr wv ac3 dts";
    static const char *packed = "zip 7z rar tar gz tgz bz2 tbz tbz2 xz txz zst tzst lz4 lzma iso cab cbz cbr cb7 cbt jar apk whl xpi crate cpio ar deb rpm pkg";
    if (b->folder) return "list";
    if (one_of(b->ext, raw)) return "pic";
    if (is(b, 0, "\xff\xd8\xff", 3) || is(b, 0, "\x89PNG\r\n\x1a\n", 8)) return "pic";
    if (is(b, 0, "%PDF-", 5) || !strcmp(b->ext, "pdf")) return "page";
    if (!strcmp(b->ext, "svg") || !strcmp(b->ext, "svgz")) return "svg";
    if (one_of(b->ext, office)) return "office";
    if (one_of(b->ext, "ttf otf ttc otc woff woff2") || is(b, 0, "OTTO", 4) || is(b, 0, "\0\1\0\0\0", 5) || is(b, 0, "wOF2", 4)) return "font";
    if (!texty(b) && (one_of(b->ext, packed) || is(b, 0, "PK\3\4", 4) || is(b, 0, "7z\xbc\xaf\x27\x1c", 6) || is(b, 0, "Rar!", 4) || is(b, 0, "\x1f\x8b", 2) ||
                      is(b, 0, "\x28\xb5\x2f\xfd", 4) || is(b, 0, "\xfd" "7zXZ", 5) || is(b, 257, "ustar", 5))) return "list";
    if (one_of(b->ext, "csv tsv")) return "office";
    if (is(b, 0, "GIF8", 4) || (is(b, 0, "RIFF", 4) && b->nhead > 12) || is(b, 4, "ftyp", 4) || is(b, 0, "\x1a\x45\xdf\xa3", 4) ||
        is(b, 0, "ID3", 3) || is(b, 0, "OggS", 4) || is(b, 0, "fLaC", 4) || is(b, 0, "BM", 2) || is(b, 0, "8BPS", 4) || is(b, 0, "qoif", 4) ||
        is(b, 0, "II*\0", 4) || is(b, 0, "MM\0*", 4)) return "media";
    // a .ts is a film only when it isn't TypeScript
    if (one_of(b->ext, film) && !(one_of(b->ext, "ts mts") && texty(b))) return "media";
    return "words";
}

static struct rgb hex(const char *s) {
    unsigned v = (unsigned)strtoul(s, NULL, 16);
    return (struct rgb){(float)(v >> 16 & 255) / 255, (float)(v >> 8 & 255) / 255, (float)(v & 255) / 255};
}

int main(int argc, char **argv) {
    // hyprbro-peek-box NAME file|folder COLORS FONT
    if (argc != 5) return 64;
    prctl(PR_SET_DUMPABLE, 0);
    shut_doors();
    if (getenv("PEEK_SLOW")) slow = MAX(1, atof(getenv("PEEK_SLOW")));
    static struct box b;
    b.name = argv[1];
    b.folder = !strcmp(argv[2], "folder");
    b.file = b.folder ? -1 : FD_FILE;
    struct rgb *cols[] = {&b.bg, &b.surface, &b.fg, &b.muted, &b.accent, &b.accent2, &b.good, &b.warn, &b.bad};
    int n = 0;
    for (char *t = strtok(argv[3], ","); t; t = strtok(NULL, ","), n++) {
        if (n < 9) *cols[n] = hex(t);
        else if (b.nrainbow < 8) b.rainbow[b.nrainbow++] = hex(t);
    }
    if (n < 10) return 64;
    snprintf(b.font, sizeof b.font, "%s", argv[4]);
    static char ext[24];
    const char *dot = strrchr(b.name, '.');
    if (dot && dot != b.name && strlen(dot + 1) < sizeof ext)
        for (int i = 0; dot[1 + i]; i++) ext[i] = (char)tolower((unsigned char)dot[1 + i]);
    b.ext = ext;
    b.mem = mmap(NULL, SLOT_BYTES * SLOTS, PROT_READ | PROT_WRITE, MAP_SHARED, FD_MEM, 0);
    if (b.mem == MAP_FAILED) return 1;
    if (!b.folder) {
        struct stat st;
        if (fstat(b.file, &st) < 0) return 1;
        b.size = st.st_size;
        ssize_t r = pread(b.file, b.head, sizeof b.head, 0);
        if (r < 0) fail("It can't be read");
        b.nhead = (int)r;
        if (!b.size && !r) fail("Empty");
    }
    struct msg m;
    while (b.maxw <= 0) {
        hear(&b, &m, -1);
        if (m.type != P_FIT) continue;
        b.maxw = MIN(MAX(m.a, 16), MAX_W);
        b.maxh = MIN(MAX(m.b, 16), MAX_H);
        b.scale = MIN(MAX(m.c, 60), 600) / 120.0;
    }
    char so[256];
    const char *dir = getenv("PEEK_PARTS");
    snprintf(so, sizeof so, "%s/peek-%s.so", dir ? dir : "/peek", part(&b));
    void *lib = dlopen(so, RTLD_NOW | RTLD_GLOBAL);
    run_fn *run = lib ? (run_fn *)dlsym(lib, "peek_run") : NULL;
    if (!run) {
        fprintf(stderr, "peek: %s\n", dlerror());
        fail("");
    }
    run(&b);
    fail("");
}
