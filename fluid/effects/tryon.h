// fluid/effects/tryon.h: trying settings on (HyprBro, EFFECTS.md "Trying on"). Included before load_config().
//
// Whoever tries something on (fluid/lib/tryon.py, for Studio) keeps one connection open and sends what is worn as
// config text. While it is open, that text stands in for the saved look and effect (config.look, config.effect).
// When it closes, for whatever reason, the saved files are all there is. Nothing about it is ever written down, so a
// crash leaves nothing behind.
#include <sys/stat.h>

#define TRYON_MAX 16384
static struct {
    int door, hand;                // the listening socket, and whoever is trying something (-1 = none)
    char text[TRYON_MAX];
    size_t len;
    bool worn, fresh;              // text stands in; it changed and has not been read yet
    struct { ino_t ino; struct timespec at; } saved[2];  // config.look and config.effect as they were at first wear
} tryon = {.door = -1, .hand = -1};

// The four config files in reading order: config, config.look, config.effect, config.level.
static FILE *tryon_open(int which, const char *path) {
    if (!tryon.worn || which == 0 || which == 3) return fopen(path, "r");
    return which == 1 && tryon.len ? fmemopen(tryon.text, tryon.len, "r") : NULL;
}

static void tryon_end(void) {
    if (tryon.hand >= 0) close(tryon.hand);
    tryon.hand = -1;
    tryon.fresh |= tryon.worn;
    tryon.worn = false;
}

// Were config.look and config.effect replaced since the first wear? Also remembers them.
static bool tryon_saved_moved(void) {
    static const char *const names[2] = {"look", "effect"};
    const char *xdg = getenv("XDG_CONFIG_HOME"), *home = getenv("HOME");
    bool moved = false;
    for (int i = 0; i < 2; i++) {
        char path[600];
        struct stat st = {0};
        if (xdg && *xdg) snprintf(path, sizeof path, "%s/cursor-fluid/config.%s", xdg, names[i]);
        else snprintf(path, sizeof path, "%s/.config/cursor-fluid/config.%s", home ? home : ".", names[i]);
        if (stat(path, &st)) memset(&st, 0, sizeof st);
        moved |= tryon.saved[i].ino != st.st_ino || tryon.saved[i].at.tv_sec != st.st_mtim.tv_sec ||
                 tryon.saved[i].at.tv_nsec != st.st_mtim.tv_nsec;
        tryon.saved[i].ino = st.st_ino;
        tryon.saved[i].at = st.st_mtim;
    }
    return moved;
}

// $XDG_RUNTIME_DIR/hyprbro/fluid-try.<signature>. Without it everything else works, and Studio offers Save.
static void tryon_listen(void) {
    const char *sig = getenv("HYPRLAND_INSTANCE_SIGNATURE"), *rt = getenv("XDG_RUNTIME_DIR");
    struct sockaddr_un addr = {.sun_family = AF_UNIX};
    if (!sig || !rt || snprintf(addr.sun_path, sizeof addr.sun_path, "%s/hyprbro/fluid-try.%s", rt, sig) >= (int)sizeof addr.sun_path)
        return;
    char *slash = strrchr(addr.sun_path, '/');
    *slash = 0;
    mkdir(addr.sun_path, 0700);
    *slash = '/';
    int fd = socket(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC | SOCK_NONBLOCK, 0);
    if (fd < 0) return;
    unlink(addr.sun_path);  // a dead one from an earlier run
    if (bind(fd, (struct sockaddr *)&addr, sizeof addr) || chmod(addr.sun_path, 0600) || listen(fd, 4)) {
        close(fd);
        return;
    }
    tryon.door = fd;
}

// After ppoll. The newest connection wins, so connecting and leaving again takes off whatever was worn.
static void tryon_tend(short door, short hand) {
    if (hand) {
        ssize_t n;
        while ((n = recv(tryon.hand, tryon.text, sizeof tryon.text, MSG_DONTWAIT)) > 0) {
            if (!tryon.worn) tryon_saved_moved();
            tryon.len = (size_t)n;
            tryon.worn = tryon.fresh = true;
        }
        if (n == 0 || (errno != EAGAIN && errno != EINTR)) tryon_end();
    }
    if (door & POLLIN) {
        int fd = accept4(tryon.door, NULL, NULL, SOCK_CLOEXEC | SOCK_NONBLOCK);
        if (fd >= 0) {
            tryon_end();
            tryon.hand = fd;
        }
    }
}

// Before a reload. SIGHUP means somebody saved: a new look or effect replaces what is being tried, a new Send level
// goes under it.
static bool tryon_due(bool hup) {
    if (hup && tryon.worn && tryon_saved_moved()) tryon_end();
    bool due = hup || tryon.fresh;
    tryon.fresh = false;
    return due;
}

static void tryon_shown(void) {
    if (tryon.worn && send(tryon.hand, "on", 2, MSG_DONTWAIT | MSG_NOSIGNAL) < 0 && errno == EPIPE) tryon_end();
}
