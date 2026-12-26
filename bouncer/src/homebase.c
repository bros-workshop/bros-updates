// homebase.c - Home Base: on a saved Wi-Fi network the person picked, a swipe unlocks the screen.
//
// "Connected" is an identity, never a name. The network must be the saved profile that was picked, its settings must
// ask for its own password (WPA personal), and the link must be up now. Both ends prove that password to each other
// when they connect, so a copy of the name gets nowhere. "In range" has only a name, a radio address and a security
// type to go by, all of which can be imitated; the person is told so where they pick it.
//
// Nothing is remembered between gestures and nothing waits in the background. Every unknown is a no, and a no is the
// ordinary password. What this cannot stop, and what it does about the rest: README.md, "Home Base".
// SPDX-License-Identifier: MIT
#include "bouncer.h"
#include "homebase.h"

#include <ctype.h>
#include <errno.h>
#include <fcntl.h>
#include <json-c/json.h>
#include <signal.h>
#include <spawn.h>
#include <stdlib.h>
#include <string.h>
#include <sys/wait.h>
#include <systemd/sd-bus.h>
#include <unistd.h>

#define NM "org.freedesktop.NetworkManager"
#define NM_PATH "/org/freedesktop/NetworkManager"
#define SETTINGS_PATH NM_PATH "/Settings"
#define NM_CONNECTION NM ".Settings.Connection"
#define NM_ACTIVE NM ".Connection.Active"
#define NM_DEVICE NM ".Device"
#define NM_WIFI NM_DEVICE ".Wireless"
#define NM_AP NM ".AccessPoint"

#define SEEN_FOR 15          // seconds a sighting counts as "in range"
#define SCAN_FOR 4.5         // how long one asked-for scan may take
#define MAX_PATHS 256
#define MAX_SEEN 64

extern char **environ;

// ------------------------------------------------------------------------------------------ what was picked
static bool is_uuid(const char *s) {
    if (strlen(s) != UUID_LEN) return false;
    for (int i = 0; i < UUID_LEN; i++) {
        bool dash = i == 8 || i == 13 || i == 18 || i == 23;
        if (dash ? s[i] != '-' : !isxdigit((unsigned char)s[i])) return false;
    }
    return true;
}

static const char *rule_name(enum home_rule r) { return r == HOME_CONNECTED ? "connected" : r == HOME_RANGE ? "range" : "off"; }

static bool parse_rule(const char *s, enum home_rule *r) {
    if (!strcmp(s, "connected") || !strcmp(s, "on") || !strcmp(s, "true")) *r = HOME_CONNECTED;
    else if (!strcmp(s, "range")) *r = HOME_RANGE;
    else if (!strcmp(s, "off") || !strcmp(s, "false")) *r = HOME_OFF;
    else return false;
    return true;
}

enum home_rule home_rule_of(const struct home_base *h, const char *uuid) {
    for (int i = 0; i < h->n; i++)
        if (!strcasecmp(h->net[i].uuid, uuid)) return h->net[i].rule;
    return HOME_OFF;
}

bool home_load(struct home_base *h) {
    char body[1024];
    memset(h, 0, sizeof *h);
    if (!private_read("home-base", "home-base", body, sizeof body)) return false;
    struct home_base got = {0};
    char *save = NULL;
    for (char *line = strtok_r(body, "\n", &save); line; line = strtok_r(NULL, "\n", &save)) {
        char *space = strchr(line, ' ');
        enum home_rule rule;
        if (!space || got.n == HOME_MAX) return false;
        *space = 0;
        if (!parse_rule(line, &rule) || rule == HOME_OFF || !is_uuid(space + 1) || home_rule_of(&got, space + 1)) return false;
        memcpy(got.net[got.n].uuid, space + 1, UUID_LEN + 1);
        got.net[got.n++].rule = rule;
    }
    *h = got;
    return h->n > 0;
}

static bool home_save(const struct home_base *h) {
    if (!h->n) return private_write("home-base", "home-base", NULL);
    char body[1024];
    size_t len = 0;
    for (int i = 0; i < h->n; i++)
        len += (size_t)snprintf(body + len, sizeof body - len, "%s %s\n", rule_name(h->net[i].rule), h->net[i].uuid);
    return private_write("home-base", "home-base", body);
}

static bool home_pick(struct home_base *h, const char *uuid, enum home_rule rule) {
    int at = 0;
    while (at < h->n && strcasecmp(h->net[at].uuid, uuid)) at++;
    if (rule == HOME_OFF) {
        if (at < h->n) h->net[at] = h->net[--h->n];
        return true;
    }
    if (at == HOME_MAX) return false;
    if (at == h->n) h->n++;
    snprintf(h->net[at].uuid, sizeof h->net[at].uuid, "%s", uuid);
    h->net[at].rule = rule;
    return true;
}

// ------------------------------------------------------------------------------------------ NetworkManager
// The bus is named here and never taken from the environment: a program could point that at a NetworkManager of its
// own. On the real bus only root may be NetworkManager.
static sd_bus *open_system(void) {
    const char *address = "unix:path=/run/dbus/system_bus_socket";
#ifdef BOUNCER_TEST_BUILD
    address = getenv("DBUS_SYSTEM_BUS_ADDRESS");   // a test never asks the real one
    if (!address) return NULL;
#else
    const char *sandbox = getenv("HYPRBRO_NO_LIVE");
    if (sandbox && !strcmp(sandbox, "1")) return NULL;
#endif
    sd_bus *b = NULL;
    if (sd_bus_new(&b) < 0) return NULL;
    if (sd_bus_set_address(b, address) < 0 || sd_bus_set_bus_client(b, 1) < 0 || sd_bus_start(b) < 0) return sd_bus_unref(b);
    sd_bus_set_method_call_timeout(b, 1500000);
    return b;
}

static bool number(sd_bus *b, const char *path, const char *iface, const char *name, uint32_t *v) {
    return sd_bus_get_property_trivial(b, NM, path, iface, name, NULL, 'u', v) >= 0;
}

static bool yes(sd_bus *b, const char *path, const char *iface, const char *name) {
    int v = 0;
    return sd_bus_get_property_trivial(b, NM, path, iface, name, NULL, 'b', &v) >= 0 && v;
}

// Strings and object paths. The caller frees it.
static char *words(sd_bus *b, const char *path, const char *iface, const char *name, const char *type) {
    sd_bus_message *m = NULL;
    const char *s = NULL;
    char *copy = NULL;
    if (sd_bus_get_property(b, NM, path, iface, name, NULL, &m, type) >= 0 && sd_bus_message_read_basic(m, *type, &s) > 0) copy = strdup(s);
    sd_bus_message_unref(m);
    return copy;
}

struct paths {
    char *at[MAX_PATHS];
    int n;
};

static void free_paths(struct paths *p) {
    while (p->n) free(p->at[--p->n]);
}

static bool read_paths(sd_bus_message *m, struct paths *p) {
    const char *s;
    if (sd_bus_message_enter_container(m, 'a', "o") <= 0) return false;
    while (p->n < MAX_PATHS && sd_bus_message_read(m, "o", &s) > 0) p->at[p->n++] = strdup(s);
    return true;
}

static struct paths list(sd_bus *b, const char *path, const char *iface, const char *name) {
    struct paths p = {.n = 0};
    sd_bus_message *m = NULL;
    if (sd_bus_get_property(b, NM, path, iface, name, NULL, &m, "ao") >= 0) read_paths(m, &p);
    sd_bus_message_unref(m);
    return p;
}

struct profile {
    char id[256], uuid[64], type[32], mode[16], key[32];
    uint8_t ssid[32];
    size_t ssid_len;
    char seen[MAX_SEEN][18];     // radio addresses this profile has really connected to
    int n_seen;
};

// Reads a variant holding that string into dst; anything else is skipped.
static bool read_words(sd_bus_message *m, const char *type, char *dst, size_t n) {
    const char *s;
    if (strcmp(type, "s")) return sd_bus_message_skip(m, "v") >= 0;
    if (sd_bus_message_read(m, "v", "s", &s) < 0) return false;
    snprintf(dst, n, "%s", s);
    return true;
}

static bool read_ssid(sd_bus_message *m, uint8_t dst[32], size_t *len) {
    const void *data;
    size_t n;
    if (sd_bus_message_read_array(m, 'y', &data, &n) < 0) return false;
    if (n <= 32) memcpy(dst, data, *len = n);
    return true;
}

static bool read_setting(sd_bus_message *m, const char *group, struct profile *p) {
    const char *name, *type;
    char kind;
    if (sd_bus_message_read(m, "s", &name) < 0 || sd_bus_message_peek_type(m, &kind, &type) < 0) return false;
    bool connection = !strcmp(group, "connection"), wifi = !strcmp(group, "802-11-wireless");
    if (connection && !strcmp(name, "id")) return read_words(m, type, p->id, sizeof p->id);
    if (connection && !strcmp(name, "uuid")) return read_words(m, type, p->uuid, sizeof p->uuid);
    if (connection && !strcmp(name, "type")) return read_words(m, type, p->type, sizeof p->type);
    if (wifi && !strcmp(name, "mode")) return read_words(m, type, p->mode, sizeof p->mode);
    if (!strcmp(group, "802-11-wireless-security") && !strcmp(name, "key-mgmt")) return read_words(m, type, p->key, sizeof p->key);
    if (wifi && !strcmp(name, "ssid") && !strcmp(type, "ay"))
        return sd_bus_message_enter_container(m, 'v', "ay") > 0 && read_ssid(m, p->ssid, &p->ssid_len) && sd_bus_message_exit_container(m) >= 0;
    if (wifi && !strcmp(name, "seen-bssids") && !strcmp(type, "as")) {
        const char *s;
        if (sd_bus_message_enter_container(m, 'v', "as") <= 0 || sd_bus_message_enter_container(m, 'a', "s") <= 0) return false;
        while (sd_bus_message_read(m, "s", &s) > 0)
            if (p->n_seen < MAX_SEEN) snprintf(p->seen[p->n_seen++], sizeof p->seen[0], "%s", s);
        return sd_bus_message_exit_container(m) >= 0 && sd_bus_message_exit_container(m) >= 0;
    }
    return sd_bus_message_skip(m, "v") >= 0;
}

// A profile's settings, a{sa{sv}}. NetworkManager leaves the password out of them.
static bool read_profile(sd_bus_message *m, struct profile *p) {
    memset(p, 0, sizeof *p);
    if (sd_bus_message_enter_container(m, 'a', "{sa{sv}}") <= 0) return false;
    while (sd_bus_message_enter_container(m, 'e', "sa{sv}") > 0) {
        const char *group;
        if (sd_bus_message_read(m, "s", &group) < 0 || sd_bus_message_enter_container(m, 'a', "{sv}") < 0) return false;
        while (sd_bus_message_enter_container(m, 'e', "sv") > 0)
            if (!read_setting(m, group, p) || sd_bus_message_exit_container(m) < 0) return false;
        if (sd_bus_message_exit_container(m) < 0 || sd_bus_message_exit_container(m) < 0) return false;
    }
    return is_uuid(p->uuid);
}

static bool saved_profile(sd_bus *b, const char *path, struct profile *p) {
    sd_bus_message *m = NULL;
    uint32_t flags = 1;
    // 1 unsaved, 2 made up by NetworkManager, 4 gone when it disconnects, 8 brought up by another program
    bool ok = sd_bus_call_method(b, NM, path, NM_CONNECTION, "GetSettings", NULL, &m, "") >= 0 && read_profile(m, p) &&
              number(b, path, NM_CONNECTION, "Flags", &flags) && !flags;
    sd_bus_message_unref(m);
    return ok;
}

// What the device is using now, which an edit since then does not change.
static bool applied_profile(sd_bus *b, const char *device, struct profile *p) {
    sd_bus_message *m = NULL;
    bool ok = sd_bus_call_method(b, NM, device, NM_DEVICE, "GetAppliedConnection", NULL, &m, "u", 0u) >= 0 && read_profile(m, p);
    sd_bus_message_unref(m);
    return ok;
}

// Why a network can't be a Home Base, or NULL. The words are for the person picking one.
static const char *refusal(const struct profile *p) {
    if (p->mode[0] && strcmp(p->mode, "infrastructure")) return "This laptop makes that network itself.";
    if (!strcmp(p->key, "wpa-psk") || !strcmp(p->key, "sae")) return NULL;
    if (!p->key[0] || !strcmp(p->key, "owe")) return "Anybody can copy an open network, so it can’t be a Home Base.";
    if (!strcmp(p->key, "none")) return "Its old WEP password is easy to break, so it can’t be a Home Base.";
    return "It signs you in with a user name. A Home Base needs a Wi-Fi password of its own.";
}

struct radio {
    uint8_t ssid[32];
    size_t ssid_len;
    char address[18];
    bool guarded;                // asks for a password of its own (WPA personal)
    int32_t seen;                // boot clock, whole seconds; -1 never
};

static bool read_radio(sd_bus *b, const char *path, struct radio *r) {
    memset(r, 0, sizeof *r);
    uint32_t wpa = 0, rsn = 0, mode = 0;
    sd_bus_message *m = NULL;
    char *address = words(b, path, NM_AP, "HwAddress", "s");
    // A phone's hotspot can say WPA only, so both sets of flags count: 0x100 a password, 0x400 the same in WPA3.
    bool ok = address && number(b, path, NM_AP, "WpaFlags", &wpa) && number(b, path, NM_AP, "RsnFlags", &rsn) &&
              number(b, path, NM_AP, "Mode", &mode) && mode == 2 &&
              sd_bus_get_property_trivial(b, NM, path, NM_AP, "LastSeen", NULL, 'i', &r->seen) >= 0 &&
              sd_bus_get_property(b, NM, path, NM_AP, "Ssid", NULL, &m, "ay") >= 0 && read_ssid(m, r->ssid, &r->ssid_len);
    if (ok) {
        r->guarded = (wpa | rsn) & (0x100 | 0x400);
        snprintf(r->address, sizeof r->address, "%s", address);
    }
    sd_bus_message_unref(m);
    free(address);
    return ok;
}

// The kernel's word that the link is up at this moment: after the radio is lost NetworkManager says "connected" for
// some seconds more. "up" also means the supplicant has finished checking the password.
static bool link_up(const char *iface) {
    char path[PATH_MAX];
    const char *net = "/sys/class/net";
#ifdef BOUNCER_TEST_BUILD
    net = getenv("BOUNCER_TEST_NET");
    if (!net) return false;
#endif
    if (!iface[0] || iface[0] == '.' || strchr(iface, '/')) return false;
    snprintf(path, sizeof path, "%s/%s/operstate", net, iface);
    char *state = read_file(path, 32, NULL);
    bool up = state && !strcmp(state, "up\n");
    free(state);
    return up;
}

static bool radio_on(sd_bus *b) {
    uint32_t state = 0;
    return number(b, NM_PATH, NM, "State", &state) && state != 10 && yes(b, NM_PATH, NM, "NetworkingEnabled") &&
           yes(b, NM_PATH, NM, "WirelessEnabled") && yes(b, NM_PATH, NM, "WirelessHardwareEnabled");
}

// One active connection: is it a saved Wi-Fi network with a password of its own, connected this moment? Then its uuid.
static bool connected_to(sd_bus *b, const char *active, double woke, char uuid[UUID_LEN + 1]) {
    uint32_t state = 0, kind = 0, mode = 0;
    char *type = words(b, active, NM_ACTIVE, "Type", "s"), *id = words(b, active, NM_ACTIVE, "Uuid", "s");
    char *saved = words(b, active, NM_ACTIVE, "Connection", "o");
    struct paths devices = list(b, active, NM_ACTIVE, "Devices");
    const char *device = devices.n == 1 ? devices.at[0] : "/";
    char *current = NULL, *iface = NULL, *ap = NULL;
    struct profile kept, used;
    struct radio r;
    bool ok = type && id && saved && !strcmp(type, "802-11-wireless") && is_uuid(id) && number(b, active, NM_ACTIVE, "State", &state) && state == 2 &&
              saved_profile(b, saved, &kept) && !strcmp(kept.uuid, id) && !refusal(&kept) &&
              number(b, device, NM_DEVICE, "DeviceType", &kind) && kind == 2 && number(b, device, NM_DEVICE, "State", &state) && state == 100 &&
              (current = words(b, device, NM_DEVICE, "ActiveConnection", "o")) && !strcmp(current, active) &&
              applied_profile(b, device, &used) && !strcmp(used.uuid, id) && !refusal(&used) &&
              number(b, device, NM_WIFI, "Mode", &mode) && mode == 2 && (ap = words(b, device, NM_WIFI, "ActiveAccessPoint", "o")) &&
              read_radio(b, ap, &r) && r.guarded && r.seen >= (int32_t)woke &&
              (iface = words(b, device, NM_DEVICE, "Interface", "s")) && link_up(iface);
    if (ok) snprintf(uuid, UUID_LEN + 1, "%s", id);
    free(type), free(id), free(saved), free(current), free(iface), free(ap);
    free_paths(&devices);
    return ok;
}

static bool in_range(sd_bus *b, const struct paths *wifi, const struct profile *p, double woke) {
    int32_t since = (int32_t)(boot_s() - SEEN_FOR);
    if (since < (int32_t)woke) since = (int32_t)woke;
    bool found = false;
    for (int d = 0; d < wifi->n && !found; d++) {
        uint32_t state = 0;
        if (!number(b, wifi->at[d], NM_DEVICE, "State", &state) || state < 30) continue;
        struct paths aps = list(b, wifi->at[d], NM_WIFI, "AccessPoints");
        for (int i = 0; i < aps.n && !found; i++) {
            struct radio r;
            if (!read_radio(b, aps.at[i], &r) || !r.guarded || r.seen < since || r.ssid_len != p->ssid_len || !r.ssid_len ||
                memcmp(r.ssid, p->ssid, r.ssid_len))
                continue;
            // The name and the lock are easy to copy. It must also be a radio this profile has connected to before.
            for (int s = 0; s < p->n_seen; s++) found |= !strcasecmp(p->seen[s], r.address);
        }
        free_paths(&aps);
    }
    return found;
}

// The whole question. `scan` lets it ask the radio once when the last look around is too old.
static enum home_rule home_now(sd_bus *b, const struct home_base *h, double woke, bool scan, char uuid[UUID_LEN + 1]) {
    if (!h->n || !radio_on(b)) return HOME_OFF;
    struct paths active = list(b, NM_PATH, NM, "ActiveConnections");
    bool on = false;
    for (int i = 0; i < active.n && !on; i++) on = connected_to(b, active.at[i], woke, uuid) && home_rule_of(h, uuid);
    free_paths(&active);
    if (on) return HOME_CONNECTED;

    struct profile near[HOME_MAX];
    int n = 0;
    for (int i = 0; i < h->n; i++) {
        sd_bus_message *m = NULL;
        const char *path;
        if (h->net[i].rule == HOME_RANGE &&
            sd_bus_call_method(b, NM, SETTINGS_PATH, NM ".Settings", "GetConnectionByUuid", NULL, &m, "s", h->net[i].uuid) >= 0 &&
            sd_bus_message_read(m, "o", &path) > 0 && saved_profile(b, path, &near[n]) && !strcasecmp(near[n].uuid, h->net[i].uuid) && !refusal(&near[n]))
            n++;
        sd_bus_message_unref(m);
    }
    if (!n) return HOME_OFF;
    struct paths devices = list(b, NM_PATH, NM, "Devices"), wifi = {.n = 0};
    for (int i = 0; i < devices.n; i++) {
        uint32_t kind = 0;
        if (number(b, devices.at[i], NM_DEVICE, "DeviceType", &kind) && kind == 2) wifi.at[wifi.n++] = strdup(devices.at[i]);
    }
    free_paths(&devices);
    enum home_rule result = HOME_OFF;
    double asked = 0;
    for (;;) {
        // Read before looking: a scan that ends in between is still looked at once more.
        bool done = asked > 0 && boot_s() - asked > SCAN_FOR;
        for (int d = 0; d < wifi.n && asked > 0; d++) {
            int64_t last = 0;
            done |= sd_bus_get_property_trivial(b, NM, wifi.at[d], NM_WIFI, "LastScan", NULL, 'x', &last) >= 0 && last >= (int64_t)(asked * 1000);
        }
        for (int i = 0; i < n && !result; i++)
            if (in_range(b, &wifi, &near[i], woke)) {
                snprintf(uuid, UUID_LEN + 1, "%s", near[i].uuid);
                result = HOME_RANGE;
            }
        if (result || done || !scan) break;
        if (!asked) {
            asked = boot_s();
            bool started = false;
            for (int d = 0; d < wifi.n; d++)
                started |= sd_bus_call_method(b, NM, wifi.at[d], NM_WIFI, "RequestScan", NULL, NULL, "a{sv}", 0) >= 0;
            if (!started) break;
        }
        usleep(120000);
    }
    free_paths(&wifi);
    return result;
}

// ------------------------------------------------------------------------------------------ the lock screen's side
bool home_ask(struct home_job *j, const struct home_base *h, double woke) {
    home_cancel(j);
    int out[2];
    if (!h->n || pipe2(out, O_CLOEXEC) < 0) return false;
    char since[32];
    snprintf(since, sizeof since, "%.3f", woke);
    char *argv[] = {"bouncer", "home-base", "ask", since, NULL};
    posix_spawn_file_actions_t fa;
    posix_spawn_file_actions_init(&fa);
    posix_spawn_file_actions_adddup2(&fa, out[1], 1);
    pid_t pid;
    int rc = posix_spawn(&pid, self_exe(), &fa, NULL, argv, environ);
    posix_spawn_file_actions_destroy(&fa);
    close(out[1]);
    if (rc) {
        close(out[0]);
        return false;
    }
    set_nonblock(out[0]);
    bool near = false;
    for (int i = 0; i < h->n; i++) near |= h->net[i].rule == HOME_RANGE;
    *j = (struct home_job){.pid = pid, .fd = out[0], .started = now_s(), .limit = near ? SCAN_FOR + 1.5 : 2.0};
    return true;
}

void home_cancel(struct home_job *j) {
    if (j->pid <= 0) return;
    close(j->fd);
    kill(j->pid, SIGKILL);
    waitpid(j->pid, NULL, 0);
    memset(j, 0, sizeof *j);
}

int home_answer(struct home_job *j, const struct home_base *h) {
    if (j->pid <= 0) return 0;
    bool over = now_s() - j->started > j->limit;
    while (!over) {
        ssize_t r = read(j->fd, j->buf + j->len, sizeof j->buf - 1 - j->len);
        if (r < 0 && errno == EINTR) continue;
        if (r < 0 && errno == EAGAIN) return -1;
        if (r <= 0) break;
        j->len += (size_t)r;
    }
    char rule[16] = "", uuid[UUID_LEN + 1] = "";
    enum home_rule said = HOME_OFF;
    bool ok = !over && sscanf(j->buf, "%15s %36s", rule, uuid) == 2 && parse_rule(rule, &said);
    home_cancel(j);
    // Picked before the screen locked, too: nothing can add a network behind a locked screen.
    enum home_rule picked = home_rule_of(h, uuid);
    return ok && picked && (said == HOME_CONNECTED || (said == HOME_RANGE && picked == HOME_RANGE));
}

// ------------------------------------------------------------------------------------------ choosing them
struct saved {
    struct profile p;
    bool on;                     // connected now
};

static int by_use(const void *a, const void *b) {
    const struct saved *x = a, *y = b;
    if (x->on != y->on) return x->on ? -1 : 1;
    bool left = refusal(&x->p), right = refusal(&y->p);
    return left != right ? (left ? 1 : -1) : strcasecmp(x->p.id, y->p.id);
}

// Every saved Wi-Fi network. NULL when NetworkManager does not answer.
static struct saved *saved_networks(sd_bus *b, int *n) {
    sd_bus_message *m = NULL;
    struct paths all = {.n = 0};
    *n = 0;
    if (!b || sd_bus_call_method(b, NM, SETTINGS_PATH, NM ".Settings", "ListConnections", NULL, &m, "") < 0 || !read_paths(m, &all)) {
        sd_bus_message_unref(m);
        return NULL;
    }
    sd_bus_message_unref(m);
    struct saved *s = calloc((size_t)all.n + 1, sizeof *s);
    for (int i = 0; s && i < all.n; i++)
        if (saved_profile(b, all.at[i], &s[*n].p) && !strcmp(s[*n].p.type, "802-11-wireless")) ++*n;
    free_paths(&all);
    struct paths active = list(b, NM_PATH, NM, "ActiveConnections");
    for (int i = 0; i < active.n; i++) {
        uint32_t state = 0;
        char *id = words(b, active.at[i], NM_ACTIVE, "Uuid", "s");
        for (int k = 0; id && s && k < *n; k++)
            s[k].on |= !strcmp(s[k].p.uuid, id) && number(b, active.at[i], NM_ACTIVE, "State", &state) && state == 2;
        free(id);
    }
    free_paths(&active);
    if (s) qsort(s, (size_t)*n, sizeof *s, by_use);
    return s;
}

static json_object *facts(sd_bus *b, const struct home_base *h, const struct saved *s, int n) {
    json_object *o = json_object_new_object(), *rows = json_object_new_array();
    int known = 0;
    for (int i = 0; s && i < n; i++) {
        json_object *row = json_object_new_object();
        const char *why = refusal(&s[i].p);
        enum home_rule rule = home_rule_of(h, s[i].p.uuid);
        known += rule != HOME_OFF;
        json_object_object_add(row, "uuid", json_object_new_string(s[i].p.uuid));
        json_object_object_add(row, "name", json_object_new_string(s[i].p.id));
        json_object_object_add(row, "rule", json_object_new_string(rule_name(rule)));
        json_object_object_add(row, "connected", json_object_new_boolean(s[i].on));
        if (why) json_object_object_add(row, "why", json_object_new_string(why));
        json_object_array_add(rows, row);
    }
    char uuid[UUID_LEN + 1] = "";
    enum home_rule now = b ? home_now(b, h, 0, false, uuid) : HOME_OFF;
    json_object_object_add(o, "available", json_object_new_boolean(s != NULL));
    json_object_object_add(o, "networks", rows);
    json_object_object_add(o, "chosen", json_object_new_int(h->n));
    json_object_object_add(o, "forgotten", json_object_new_int(s ? h->n - known : 0));
    json_object_object_add(o, "now", json_object_new_string(rule_name(now)));
    json_object_object_add(o, "at", json_object_new_string(uuid));
    json_object_object_add(o, "swipe", json_object_new_boolean(swipe_enabled()));
    return o;
}

// Sentences leave a first "the" out of a name, so it never tells two names apart.
static bool same_name(const char *a, const char *b) {
    return !strcasecmp(strncasecmp(a, "the ", 4) ? a : a + 4, strncasecmp(b, "the ", 4) ? b : b + 4);
}

static const struct saved *find(const struct saved *s, int n, const char *wanted, const char **why) {
    const struct saved *found = NULL;
    bool here = !strcmp(wanted, "here");
    for (int i = 0; i < n; i++) {
        const struct profile *p = &s[i].p;
        char radio[33] = "";
        memcpy(radio, p->ssid, p->ssid_len);
        bool same = here ? s[i].on : !strcasecmp(p->uuid, wanted) || same_name(p->id, wanted) || same_name(radio, wanted);
        if (!same) continue;
        if (found && !found->on) {   // the one in use comes first, and is the one meant
            *why = "Two saved networks have that name. Pick one in Toggles, Home Base.";
            return NULL;
        }
        if (!found) found = &s[i];
    }
    if (!found) *why = here ? "You’re not connected to a saved Wi-Fi network." : "No saved Wi-Fi network has that name.";
    return found;
}

static int say_no(const char *why) {
    fprintf(stderr, "%s\n", why);
    return 1;
}

static void print_list(const struct home_base *h, const struct saved *s, int n) {
    int shown = 0;
    for (int i = 0; i < n; i++) {
        enum home_rule rule = home_rule_of(h, s[i].p.uuid);
        if (rule) printf("%s  ·  %s\n", s[i].p.id, rule == HOME_RANGE ? "While in range" : "While connected"), shown++;
    }
    if (!shown) puts("No Home Base yet. On your own Wi-Fi, say: bro make this my home base");
    else if (swipe_enabled()) puts("You swipe to unlock everywhere now, so Home Base has nothing to add.");
}

int home_base_main(int argc, char **argv) {
    const char *what = argc > 2 ? argv[2] : "list";
    struct home_base h;
    home_load(&h);
    if (!strcmp(what, "ask") && argc == 4) {   // the lock screen: one line, no names
        alarm(8);
        char uuid[UUID_LEN + 1] = "";
        sd_bus *b = h.n ? open_system() : NULL;
        enum home_rule now = b ? home_now(b, &h, atof(argv[3]), true, uuid) : HOME_OFF;
        printf("%s %s\n", rule_name(now), now ? uuid : "-");
        return 0;
    }
    enum home_rule rule = HOME_OFF;
    bool set = !strcmp(what, "set") && argc >= 5, clear = !strcmp(what, "clear") && argc == 3;
    if (!set && !clear && !((!strcmp(what, "list") || !strcmp(what, "read")) && argc <= 3)) return EXIT_USAGE;
    if (set && !parse_rule(argv[3], &rule)) return say_no("Choose connected, range or off.");
    char wanted[256] = "";
    for (int i = 4; set && i < argc; i++) {   // a name can be several words
        size_t len = strlen(wanted);
        if (snprintf(wanted + len, sizeof wanted - len, "%s%s", i > 4 ? " " : "", argv[i]) >= (int)(sizeof wanted - len)) return EXIT_USAGE;
    }
    if (clear) {
        h.n = 0;
        if (!home_save(&h)) return say_no("Couldn’t save Home Base. Check permissions on your BrOS settings and try again.");
        puts(swipe_enabled() ? "Home Base is off. You still swipe to unlock everywhere." : "Home Base is off. The lock screen asks for your password everywhere.");
        return 0;
    }
    alarm(20);
    int n = 0, code = 0;
    sd_bus *b = open_system();
    struct saved *s = saved_networks(b, &n);
    if (set) {
        const char *why = NULL, *name = NULL;
        const struct saved *at = s ? find(s, n, wanted, &why) : NULL;
        const char *uuid = at ? at->p.uuid : rule == HOME_OFF && home_rule_of(&h, wanted) ? wanted : NULL;
        if (at) name = at->p.id;
        if (!uuid) code = say_no(why ? why : "NetworkManager isn’t answering. Try again in a moment.");
        else if (rule && (why = refusal(&at->p))) code = say_no(why);
        else {
            // Networks forgotten since then leave with this save. Saved again, they come back as new ones.
            for (int i = h.n - 1; s && i >= 0; i--) {
                bool known = false;
                for (int k = 0; k < n; k++) known |= !strcasecmp(h.net[i].uuid, s[k].p.uuid);
                if (!known) home_pick(&h, h.net[i].uuid, HOME_OFF);
            }
            char keep[UUID_LEN + 1];
            snprintf(keep, sizeof keep, "%.36s", uuid);
            if (!home_pick(&h, keep, rule)) code = say_no("That’s 16 networks already. Turn one off first.");
            else if (!home_save(&h)) code = say_no("Couldn’t save Home Base. Check permissions on your BrOS settings and try again.");
            else if (rule == HOME_OFF) printf("%s asks for your password again.\n", name ? name : "That network");
            else {
                printf("Home Base: %s. Swipe to unlock while %s.\n", name, rule == HOME_RANGE ? "it’s in range" : "you’re connected to it");
                if (rule == HOME_RANGE) puts("Nearby networks can be imitated, and then anyone holding your laptop could swipe in.");
                if (swipe_enabled()) puts("You swipe to unlock everywhere now, so this waits until the lock screen asks for your password.");
            }
        }
    } else if (!strcmp(what, "read")) {
        json_object *o = facts(b, &h, s, n);
        puts(json_object_to_json_string_ext(o, JSON_C_TO_STRING_PLAIN | JSON_C_TO_STRING_NOSLASHESCAPE));
        json_object_put(o);
    } else if (!s) code = say_no("NetworkManager isn’t answering. Try again in a moment.");
    else print_list(&h, s, n);
    free(s);
    sd_bus_flush_close_unref(b);
    return code;
}
