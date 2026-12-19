// The in-window handheld. libmgba owns its VFiles and never writes a user file.
// SPDX-License-Identifier: MIT
#include "player.h"
#include <errno.h>
#include <fcntl.h>
#include <glib.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <unistd.h>
#include <mgba/core/blip_buf.h>
#include <mgba/core/core.h>
#include <mgba/core/log.h>
#include <mgba-util/vfs.h>

_Static_assert(sizeof(color_t) == 4 && G_BYTE_ORDER == G_LITTLE_ENDIAN, "expected RGBA8 pixels");

struct Player {
    struct mCore *core;
    struct VFile *memory; // Borrowed until the core closes its save.
    PlayerFrame frame;
    int lock;
    char *save, *quick, *hash;
    void *rom, *battery;
    size_t battery_size;
    double period, elapsed;
    unsigned since_flush;
    bool started;
};

static void core_log(struct mLogger *logger, int category, enum mLogLevel level, const char *format, va_list args) {
    if (!(level & (mLOG_FATAL | mLOG_ERROR))) return;
    fprintf(stderr, "arcade: mGBA %s: ", mLogCategoryName(category));
    vfprintf(stderr, format, args);
    fputc('\n', stderr);
}

static void *read_file(const char *path, size_t limit, size_t *size) {
    int fd = open(path, O_RDONLY | O_NOFOLLOW | O_CLOEXEC | O_NONBLOCK);
    if (fd < 0) return NULL;
    struct stat st;
    void *buf = NULL;
    if (fstat(fd, &st) == 0 && S_ISREG(st.st_mode) && st.st_size > 0 && (uint64_t)st.st_size <= limit) {
        *size = st.st_size;
        buf = malloc(*size);
        size_t off = 0;
        while (buf && off < *size) {
            ssize_t n = read(fd, (char *)buf + off, *size - off);
            if (n < 0 && errno == EINTR) continue;
            if (n <= 0) { free(buf); buf = NULL; break; }
            off += n;
        }
    }
    close(fd);
    if (!buf) errno = EIO; // Only a missing save may start from scratch.
    return buf;
}

static bool replace(const char *path, const void *data, size_t size) {
    return g_file_set_contents_full(path, data, size,
        G_FILE_SET_CONTENTS_CONSISTENT | G_FILE_SET_CONTENTS_DURABLE, 0600, NULL);
}

Player *player_open(const char *game, const char *expected, const char *save, const char **error) {
    Player *p = g_new0(Player, 1);
    p->lock = -1;
    struct VFile *rom = NULL;
    size_t size = 0;
    *error = "The game changed. Open the shelf and try again.";
    p->rom = read_file(game, 32u << 20, &size);
    if (!p->rom || size < 512) goto fail;
    p->hash = g_compute_checksum_for_data(G_CHECKSUM_SHA256, p->rom, size);
    if (strcmp(expected, p->hash)) goto fail;

    *error = "Another window may be playing. Close it and try again.";
    char *lock = g_strconcat(save, ".lock", NULL);
    p->lock = open(lock, O_WRONLY | O_CREAT | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK, 0600);
    g_free(lock);
    if (p->lock < 0 || flock(p->lock, LOCK_EX | LOCK_NB) != 0) goto fail;
    *error = "Couldn’t read your save. Check access to Documents and try again.";
    p->save = g_strdup(save);
    p->quick = g_strconcat(save, ".quick", NULL);
    p->battery = read_file(save, 1u << 20, &p->battery_size);
    if (!p->battery && errno != ENOENT) goto fail;

    *error = "This game didn’t start. Your saves are safe. Try another cartridge.";
    static struct mLogger logger = {.log = core_log};
    mLogSetDefaultLogger(&logger);
    rom = VFileFromMemory(p->rom, size);
    struct mCore *c = mCoreFindVF(rom);
    if (!c) goto fail;
    mCoreInitConfig(c, NULL);
    if (!c->init(c)) {
        mCoreConfigDeinit(&c->config);
        free(c);
        goto fail;
    }
    p->core = c;
    mCoreConfigSetDefaultIntValue(&c->config, "useBios", 0);
    mCoreConfigSetDefaultIntValue(&c->config, "sgb.borders", 0);
    mCoreConfigSetDefaultIntValue(&c->config, "volume", 0x100);
    mCoreLoadForeignConfig(c, &c->config);
    c->setVideoBuffer(c, p->frame.pixels, PLAYER_STRIDE);
    c->setAudioBufferSize(c, 2048);
    for (int i = 0; i < 2; i++) blip_set_rates(c->getAudioChannel(c, i), c->frequency(c), PLAYER_RATE);
    if (!c->loadROM(c, rom)) goto fail;
    rom = NULL;
    struct VFile *battery = VFileMemChunk(p->battery, p->battery_size);
    if (!battery || !c->loadSave(c, battery)) {
        if (battery) battery->close(battery);
        goto fail;
    }
    p->memory = battery;
    c->reset(c);
    c->desiredVideoDimensions(c, &p->frame.width, &p->frame.height);
    if (!p->frame.width || !p->frame.height ||
        p->frame.width > PLAYER_STRIDE || p->frame.height > PLAYER_HEIGHT) goto fail;
    p->period = (double)c->frameCycles(c) / c->frequency(c);
    p->started = true;
    *error = NULL;
    return p;
fail:
    if (rom) rom->close(rom);
    player_close(p);
    return NULL;
}

const PlayerFrame *player_frame(const Player *p) { return &p->frame; }
double player_until_frame(const Player *p) { return p->period - p->elapsed; }

// A frame is 280896 GBA cycles or 70224 GB cycles. Keep the fractional part across redraws.
bool player_advance(Player *p, double dt, unsigned keys, PlayerAudio audio) {
    struct mCore *c = p->core;
    c->setKeys(c, keys);
    p->elapsed += CLAMP(dt, 0.0, 0.1);
    while (p->elapsed >= p->period) {
        p->elapsed -= p->period;
        c->runFrame(c);
        blip_t *l = c->getAudioChannel(c, 0), *r = c->getAudioChannel(c, 1);
        int16_t pcm[2048 * 2];
        int n = blip_read_samples(l, pcm, 2048, true);
        int nr = blip_read_samples(r, pcm + 1, 2048, true);
        if (audio && n && n == nr) audio(pcm, n);
        if (++p->since_flush >= 60 && !player_flush(p)) return false;
    }
    return true;
}

bool player_flush(Player *p) {
    p->since_flush = 0;
    // savedataClone returns only raw GBA memory. The VFile also includes mGBA's clock footer.
    struct VFile *vf = p->memory;
    ssize_t length = vf->size(vf);
    if (length < 0 || length > (1 << 20) || (size_t)length < p->battery_size) return false;
    if (!length) return true;
    size_t n = length;
    void *data = vf->map(vf, n, MAP_READ);
    if (!data) return false;
    bool ok = true;
    if (p->battery_size != n || memcmp(p->battery, data, n)) {
        void *copy = malloc(n);
        ok = copy && replace(p->save, data, n);
        if (ok) {
            free(p->battery);
            p->battery = memcpy(copy, data, n);
            p->battery_size = n;
        } else free(copy);
    }
    vf->unmap(vf, data, n);
    return ok;
}

// Native states exclude persistent battery saves. Keep them separate, pinned to these game bytes.
// Include the last displayed frame so a paused load has immediate visual feedback.
typedef struct {
    char version[16], game[64], checksum[64];
    PlayerFrame frame;
    unsigned char state[];
} Quick;

static bool quick_state(Player *p, bool load) {
    struct mCore *c = p->core;
    size_t size = sizeof(Quick) + c->stateSize(c);
    size_t length = 0;
    Quick *q = load ? read_file(p->quick, size, &length) : calloc(1, size);
    if (!q) return false;
    static const char version[16] = "BrOS-mGBA-105-1";
    bool ok = false;
    if (load) {
        if (length != size || memcmp(version, q->version, 16) || memcmp(p->hash, q->game, 64) ||
            q->frame.width != p->frame.width || q->frame.height != p->frame.height) goto done;
    } else {
        memcpy(q->version, version, 16);
        memcpy(q->game, p->hash, 64);
        q->frame = p->frame;
        if (!c->saveState(c, q->state)) goto done;
    }
    char *digest = g_compute_checksum_for_data(G_CHECKSUM_SHA256, (unsigned char *)&q->frame,
                                               sizeof(q->frame) + c->stateSize(c));
    if (load) {
        ok = !memcmp(digest, q->checksum, 64) && c->loadState(c, q->state);
        if (ok) {
            p->frame = q->frame;
            p->elapsed = 0;
            for (int i = 0; i < 2; i++) blip_clear(c->getAudioChannel(c, i));
        }
    } else {
        memcpy(q->checksum, digest, 64);
        ok = replace(p->quick, q, size);
    }
    g_free(digest);
done:
    free(q);
    return ok;
}

bool player_quick_save(Player *p) { return player_flush(p) && quick_state(p, false); }
bool player_quick_load(Player *p) { return player_flush(p) && quick_state(p, true); }

void player_close(Player *p) {
    if (!p) return;
    if (p->core) {
        if (p->started) player_flush(p);
        mCoreConfigDeinit(&p->core->config);
        p->core->deinit(p->core);
    }
    free(p->rom);
    free(p->battery);
    g_free(p->hash);
    g_free(p->save);
    g_free(p->quick);
    if (p->lock >= 0) close(p->lock);
    g_free(p);
}
