// act.c - what Peace Out can do on this machine and how it does it: logind (Can*, ListInhibitors, PowerOff,
// Reboot, Suspend, reboot-to-firmware / boot-loader entry / boot-loader menu), the Hyprland IPC (window list,
// graceful close, exit), the lock command, a watchdog that guarantees the action, and the test stub.
//
// Test mode (PEACEOUT_TEST / HYPRBRO_TEST set): no logind call, no exit, no lock - every action goes to
// $PEACEOUT_ACTION_STUB (argv: ACTION [ENTRY]); without a stub the action is refused and logged.
// SPDX-License-Identifier: MIT
#include "peace.h"

#include <ctype.h>
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <sys/wait.h>
#include <systemd/sd-bus.h>
#include <time.h>
#include <unistd.h>

// Studio shows the menu in its page (`preview --follow`). Set before anything else runs and never cleared. Every road
// out of this process checks it: the compositor, a command, logind, the freeze marker, the lock and the watchdog.
bool peace_show_only;

bool peace_test_mode(void) { return getenv("PEACEOUT_TEST") || getenv("HYPRBRO_TEST"); }

void items_init(struct items *I) {
    memset(I, 0, sizeof *I);
    static const struct item def[A_N] = {
        [A_SHUTDOWN] = {A_SHUTDOWN, "shutdown", "Peace out", "Shut down", "peace out, BrOS.", 'p', 0, true},
        [A_REBOOT] = {A_REBOOT, "reboot", "Run it back", "Restart", "see you in a minute, BrOS.", 'r', 1, true},
        [A_SOFT] = {A_SOFT, "soft", "Soft Reset", "Soft Reset", "", 't', 8, true},
        [A_WINDOWS] = {A_WINDOWS, "windows", "Switch teams", "Restart into Windows", "see you in a minute, BrOS.", 'w', 6, true},
        [A_BOOTMENU] = {A_BOOTMENU, "bootmenu", "Pick a ride", "Restart to the startup menu", "see you in a minute, BrOS.", 'b', 7, true},
        [A_FIRMWARE] = {A_FIRMWARE, "firmware", "Pop the hood", "Firmware setup", "see you in a minute, BrOS.", 'f', 5, true},
        [A_LOGOUT] = {A_LOGOUT, "logout", "Bounce", "Log out", "later, BrOS.", 'o', 2, true},
        [A_LOCK] = {A_LOCK, "lock", "Brb", "Lock", "", 'l', 4, false},
        [A_SLEEP] = {A_SLEEP, "sleep", "Power nap", "Sleep", "sweet dreams, BrOS.", 's', 3, false},
    };
    memcpy(I->it, def, sizeof def);
}

struct item *items_find(struct items *I, const char *id) {
    for (int i = 0; i < A_N; i++)
        if (!strcmp(I->it[i].id, id)) return &I->it[i];
    return NULL;
}

// ------------------------------------------------------------------------------------------ logind
static sd_bus *sysbus(void) {
    static sd_bus *b;
    static bool tried;
    if (!tried) {
        tried = true;
        if (sd_bus_open_system(&b) < 0) b = NULL;
        else sd_bus_set_method_call_timeout(b, 5 * 1000000ULL);
    }
    return b;
}

static void login1_can(const char *method, char *out, size_t n) {
    snprintf(out, n, "na");
    sd_bus *b = sysbus();
    if (!b) return;
    sd_bus_message *reply = NULL;
    sd_bus_error err = SD_BUS_ERROR_NULL;
    if (sd_bus_call_method(b, "org.freedesktop.login1", "/org/freedesktop/login1", "org.freedesktop.login1.Manager", method,
                           &err, &reply, "") >= 0) {
        const char *s = NULL;
        if (sd_bus_message_read(reply, "s", &s) >= 0 && s) snprintf(out, n, "%s", s);
    }
    sd_bus_message_unref(reply);
    sd_bus_error_free(&err);
}

// block-mode inhibitors -> warnings ("T3 Code blocks sleep: Agents are working")
static void warn_inhibitor(struct items *I, const char *what, const char *who, const char *why, uint32_t uid) {
    if (strstr(what, "sleep") && !I->it[A_SLEEP].warn[0])
        snprintf(I->it[A_SLEEP].warn, 256, "%s blocks sleep: %s", who, why);
    if (!strstr(what, "shutdown")) return;
    for (int a = A_SHUTDOWN; a <= A_FIRMWARE; a++)
        if (!I->it[a].warn[0]) snprintf(I->it[a].warn, 256, "%s blocks shutdown: %s", who, why);
    // logind protects sleep and shutdown, but a session can still end while a local copy is writing.
    if (uid == getuid() && !strcmp(who, "Big Bro") && !I->it[A_LOGOUT].warn[0])
        snprintf(I->it[A_LOGOUT].warn, 256, "%.180s. Signing out stops the copy.", why);
}

// An app holds this one back, so logind turns it down unless the person says to go ahead anyway.
bool item_held(const struct item *it) {
    return it->warn[0] && it->act != A_SOFT && it->act != A_LOGOUT && it->act != A_LOCK;
}

static void read_inhibitors(struct items *I) {
    sd_bus *b = sysbus();
    if (!b) return;
    sd_bus_message *reply = NULL;
    sd_bus_error err = SD_BUS_ERROR_NULL;
    if (sd_bus_call_method(b, "org.freedesktop.login1", "/org/freedesktop/login1", "org.freedesktop.login1.Manager",
                           "ListInhibitors", &err, &reply, "") < 0) {
        sd_bus_error_free(&err);
        return;
    }
    if (sd_bus_message_enter_container(reply, 'a', "(ssssuu)") >= 0) {
        const char *what, *who, *why, *mode;
        uint32_t uid, pid;
        while (sd_bus_message_read(reply, "(ssssuu)", &what, &who, &why, &mode, &uid, &pid) > 0) {
            if (strcmp(mode, "block")) continue;
            warn_inhibitor(I, what, who, why, uid);
        }
    }
    sd_bus_message_unref(reply);
}

// The app that held this back may have closed with the others.
void item_recheck(struct items *I, enum act a) {
    if (peace_test_mode()) return;
    struct items now = {0};
    read_inhibitors(&now);
    snprintf(I->it[a].warn, sizeof I->it[a].warn, "%s", now.it[a].warn);
    login1_can(a == A_SLEEP ? "CanSuspend" : a == A_SHUTDOWN ? "CanPowerOff" : "CanReboot", I->it[a].can, sizeof I->it[a].can);
}

// Boot Loader Interface: LoaderEntries (UTF-16, NUL separated) from the EFI variable, written by Limine/systemd-boot
static bool find_windows_entry(char *out, size_t n) {
    DIR *d = opendir("/sys/firmware/efi/efivars");
    if (!d) return false;
    struct dirent *e;
    bool found = false;
    while ((e = readdir(d)) && !found) {
        if (strncmp(e->d_name, "LoaderEntries-", 14)) continue;
        char p[512];
        snprintf(p, sizeof p, "/sys/firmware/efi/efivars/%s", e->d_name);
        size_t len = 0;
        char *raw = bro_read_file(p, &len);
        if (!raw || len < 6) {
            free(raw);
            continue;
        }
        // skip the 4-byte attribute header; ASCII-fold UTF-16LE
        char cur[256];
        size_t k = 0;
        for (size_t i = 4; i + 1 < len; i += 2) {
            uint16_t ch = (uint16_t)((unsigned char)raw[i] | ((unsigned char)raw[i + 1] << 8));
            if (ch == 0) {
                cur[k] = 0;
                char low[256];
                for (size_t j = 0; j <= k; j++) low[j] = (char)tolower((unsigned char)cur[j]);
                if (k && k < n && strstr(low, "windows")) {
                    memcpy(out, cur, k + 1);
                    found = true;
                    break;
                }
                k = 0;
            } else if (k < sizeof cur - 1)
                cur[k++] = ch < 128 ? (char)ch : '?';
        }
        free(raw);
    }
    closedir(d);
    return found;
}

// UEFI Boot#### whose description says Windows (readable without root); used only with the optional root helper
static bool find_windows_bootnum(char *out, size_t n) {
    DIR *d = opendir("/sys/firmware/efi/efivars");
    if (!d) return false;
    struct dirent *e;
    bool found = false;
    while ((e = readdir(d)) && !found) {
        const char *nm = e->d_name;
        if (strncmp(nm, "Boot", 4) || !isxdigit((unsigned char)nm[4]) || nm[8] != '-') continue;
        char p[512];
        snprintf(p, sizeof p, "/sys/firmware/efi/efivars/%s", nm);
        size_t len = 0;
        char *raw = bro_read_file(p, &len);
        // 4 attr + 4 Attributes + 2 FilePathListLength, then the UTF-16 description
        if (raw && len > 12) {
            char desc[128];
            size_t k = 0;
            for (size_t i = 10; i + 1 < len && k < sizeof desc - 1; i += 2) {
                uint16_t ch = (uint16_t)((unsigned char)raw[i] | ((unsigned char)raw[i + 1] << 8));
                if (!ch) break;
                desc[k++] = (char)tolower(ch < 128 ? ch : '?');
            }
            desc[k] = 0;
            if (strstr(desc, "windows boot manager")) {
                snprintf(out, n, "bootnext:%.4s", nm + 4);
                found = true;
            }
        }
        free(raw);
    }
    closedir(d);
    return found;
}

#define BOOTNEXT_HELPER "/usr/local/lib/hyprbro/peaceout-bootnext"

void items_detect(struct items *I) {
    bool test = peace_test_mode();
    static const struct {
        enum act a;
        const char *method;
    } can[] = {{A_SHUTDOWN, "CanPowerOff"}, {A_REBOOT, "CanReboot"}, {A_SLEEP, "CanSuspend"},
               {A_FIRMWARE, "CanRebootToFirmwareSetup"}, {A_BOOTMENU, "CanRebootToBootLoaderMenu"},
               {A_WINDOWS, "CanRebootToBootLoaderEntry"}};
    for (size_t i = 0; i < sizeof can / sizeof *can; i++) {
        struct item *it = &I->it[can[i].a];
        char env[64];
        snprintf(env, sizeof env, "PEACEOUT_CAN_%s", it->id);
        for (char *c = env; *c; c++) *c = (char)toupper((unsigned char)*c);
        const char *ov = test ? getenv(env) : NULL;
        if (ov) snprintf(it->can, sizeof it->can, "%s", ov);
        else if (test) snprintf(it->can, sizeof it->can, can[i].a == A_FIRMWARE || can[i].a == A_BOOTMENU || can[i].a == A_WINDOWS ? "na" : "yes");
        else login1_can(can[i].method, it->can, sizeof it->can);
    }
    snprintf(I->it[A_LOCK].can, 24, "yes");
    snprintf(I->it[A_LOGOUT].can, 24, "yes");
    if (!I->it[A_REBOOT].can[0]) snprintf(I->it[A_REBOOT].can, 24, "yes");
    for (int a = 0; a < A_N; a++) {
        struct item *it = &I->it[a];
        it->available = strcmp(it->can, "na") && strcmp(it->can, "no");
    }
    // Windows and boot menu are mutually exclusive, so there are at most eight tiles.
    struct item *soft = &I->it[A_SOFT];
    // Keyboard and power-key launchers can start this binary directly.
    // Read the same unprivileged preview regardless of how it was opened.
    char preview[300] = {0};
    const char *status = test ? getenv("PEACEOUT_SOFT") : NULL;
    if (!test && access("/usr/lib/hyprbro/soft-restart/soft_restart.py", X_OK) == 0) {
        FILE *stream = popen("timeout 1s bro peace --soft-preview 2>/dev/null", "re");
        if (stream) {
            if (fgets(preview, sizeof preview, stream)) preview[strcspn(preview, "\r\n")] = 0;
            if (pclose(stream) == 0) status = preview;
        }
    }
    soft->disabled = status && !strcmp(status, "kernel");
    soft->available = soft->disabled || (status && (!strcmp(status, "ready") || !strncmp(status, "ready ", 6)));
    snprintf(soft->can, sizeof soft->can, "%s", soft->disabled ? "no" : "yes");
    if (soft->disabled) snprintf(soft->warn, sizeof soft->warn, "An update needs a full Restart.");
    else if (soft->available && status[5]) snprintf(soft->warn, sizeof soft->warn, "%s", status + 6);
    // other OS: a Windows boot-loader entry (no root needed), else UEFI BootNext through the optional root helper
    struct item *w = &I->it[A_WINDOWS];
    const char *tw = test ? getenv("PEACEOUT_TEST_WINDOWS") : NULL;
    w->available = false;
    if (tw && *tw) {
        snprintf(w->entry, sizeof w->entry, "%s", tw);
        w->available = true;
    } else if (!test) {
        if (!strcmp(w->can, "yes") && find_windows_entry(w->entry, sizeof w->entry)) w->available = true;
        else if (access(BOOTNEXT_HELPER, X_OK) == 0 && find_windows_bootnum(w->entry, sizeof w->entry)) w->available = true;
    }
    // Completion must not query firmware or the system bus on each key.
    // Publish only a session hint. Actual requests always detect again.
    const char *rt = getenv("XDG_RUNTIME_DIR");
    if (!test && rt && *rt == '/') {
        char hint[1100];
        snprintf(hint, sizeof hint, "%s/peace-windows", bro_runtime_dir());
        if (w->available) bro_write_file_atomic(hint, "yes\n", 4);
        else unlink(hint);
    }
    if (!test) read_inhibitors(I);
    const char *job = getenv("PEACEOUT_TEST_JOB");
    if (test && job && *job) warn_inhibitor(I, "sleep:shutdown", "Big Bro", job, getuid());
    const char *tws = getenv("PEACEOUT_TEST_WARN");
    if (tws && *tws) snprintf(I->it[A_SLEEP].warn, 256, "%s", tws);
    I->n = 0;
    // The two tiles share a spot. Direct requests can still open the boot menu.
    for (int a = 0; a < A_N; a++)
        if (I->it[a].available && !(a == A_BOOTMENU && w->available)) I->order[I->n++] = a;
}

// ------------------------------------------------------------------------------------------ Hyprland IPC
int hypr_request(const char *req, char *out, size_t n) {
    if (peace_show_only) return -1;
    const char *sig = getenv("HYPRLAND_INSTANCE_SIGNATURE"), *rt = getenv("XDG_RUNTIME_DIR");
    if (!sig || !rt) return -1;
    struct sockaddr_un a = {.sun_family = AF_UNIX};
    snprintf(a.sun_path, sizeof a.sun_path, "%s/hypr/%s/.socket.sock", rt, sig);
    int fd = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
    if (fd < 0) return -1;
    if (connect(fd, (struct sockaddr *)&a, sizeof a) < 0 || write(fd, req, strlen(req)) < 0) {
        close(fd);
        return -1;
    }
    size_t got = 0;
    struct pollfd p = {.fd = fd, .events = POLLIN};
    while (got < n - 1 && poll(&p, 1, 1000) > 0) {
        ssize_t r = read(fd, out + got, n - 1 - got);
        if (r <= 0) break;
        got += (size_t)r;
    }
    out[got] = 0;
    close(fd);
    return (int)got;
}

// count mapped client windows; `who` gets the first few classes
int hypr_windows(char *who, size_t n) {
    static char buf[1 << 18];
    if (who && n) who[0] = 0;
    if (hypr_request("j/clients", buf, sizeof buf) < 0) return -1;
    int count = 0;
    size_t wl = 0;
    for (char *s = buf; (s = strstr(s, "\"address\": \"0x")); s += 9) {
        char *mapped = strstr(s, "\"mapped\":");
        char *next = strstr(s + 9, "\"address\": \"0x");
        if (mapped && (!next || mapped < next) && !strncmp(mapped + 9, " false", 6)) continue;
        count++;
        char *cls = strstr(s, "\"class\": \"");
        if (who && cls && (!next || cls < next) && count <= 3) {
            cls += 10;
            char *q = strchr(cls, '"');
            if (q && wl + (size_t)(q - cls) + 3 < n) {
                if (wl) wl += (size_t)snprintf(who + wl, n - wl, ", ");
                memcpy(who + wl, cls, (size_t)(q - cls));
                wl += (size_t)(q - cls);
                who[wl] = 0;
            }
        }
    }
    return count;
}

int hypr_close_all(void) {
    static char buf[1 << 18];
    if (hypr_request("j/clients", buf, sizeof buf) < 0) return -1;
    int n = 0;
    for (char *s = buf; (s = strstr(s, "\"address\": \"")); s += 12) {
        char addr[32];
        if (sscanf(s + 12, "%31[0-9a-fx]", addr) != 1) continue;
        char req[160], rep[256];
        snprintf(req, sizeof req, "dispatch hl.dsp.window.close({ window = \"address:%s\" })", addr);
        if (hypr_request(req, rep, sizeof rep) >= 0) n++;
    }
    return n;
}

// ------------------------------------------------------------------------------------------ actions
static int run_cmd(const char *cmd, int timeout_s) {
    if (peace_show_only) return -1;
    pid_t p = fork();
    if (p == 0) {
        int fd = open("/dev/null", O_RDWR | O_CLOEXEC);
        if (fd >= 0) dup2(fd, 0);
        execl("/bin/sh", "sh", "-c", cmd, (char *)NULL);
        _exit(127);
    }
    if (p < 0) return -1;
    for (int i = 0; i < timeout_s * 20; i++) {
        int st;
        pid_t r = waitpid(p, &st, WNOHANG);
        if (r == p) return WIFEXITED(st) ? WEXITSTATUS(st) : 128;
        usleep(50000);
    }
    kill(p, SIGKILL);
    waitpid(p, NULL, 0);
    return 124;
}

static void spawn_detached(const char *cmd) {
    if (peace_show_only) return;
    pid_t p = fork();
    if (p == 0) {
        setsid();
        if (fork() == 0) {
            int fd = open("/dev/null", O_RDWR | O_CLOEXEC);
            if (fd >= 0) dup2(fd, 0), dup2(fd, 1);
            execl("/bin/sh", "sh", "-c", cmd, (char *)NULL);
            _exit(127);
        }
        _exit(0);
    }
    if (p > 0) waitpid(p, NULL, 0);
}

static int stub(const struct item *it, bool force) {
    const char *s = getenv("PEACEOUT_ACTION_STUB");
    if (!s || !*s) {
        LOGW("test mode: refusing the real %s (no PEACEOUT_ACTION_STUB)", it->id);
        return 1;
    }
    char cmd[1200];
    snprintf(cmd, sizeof cmd, "%s %s %s%s", s, it->id, it->entry, force ? " anyway" : "");
    LOGI("test stub: %s", cmd);
    return run_cmd(cmd, 10);
}

void peace_lock_now(void) {
    const char *c = getenv("PEACEOUT_LOCK_CMD");
    spawn_detached(c && *c ? c : "bro lock -d || loginctl lock-session");
}

static int login1_call(const char *method, const char *sig, ...) {
    if (peace_show_only) return -1;
    sd_bus *b = sysbus();
    if (!b) return -1;
    sd_bus_message *m = NULL;
    sd_bus_error err = SD_BUS_ERROR_NULL;
    int r = sd_bus_message_new_method_call(b, &m, "org.freedesktop.login1", "/org/freedesktop/login1",
                                           "org.freedesktop.login1.Manager", method);
    if (r >= 0 && sig) {
        va_list ap;
        va_start(ap, sig);
        r = sd_bus_message_appendv(m, sig, ap);
        va_end(ap);
    }
    if (r >= 0) r = sd_bus_call(b, m, 8 * 1000000ULL, &err, NULL);
    if (r < 0) LOGW("logind %s: %s", method, err.message ? err.message : strerror(-r));
    sd_bus_message_unref(m);
    sd_bus_error_free(&err);
    return r < 0 ? -1 : 0;
}

static void touch(const char *path) {
    int fd = open(path, O_WRONLY | O_CREAT | O_NOFOLLOW | O_CLOEXEC, 0600);
    if (fd >= 0) close(fd);
}

// $HYPRBRO_STATE/reopen/NAME, a mark peaceout/lib/work.py reads at the next sign-in.
static bool mark_path(char *path, size_t n, const char *name, bool make) {
    char dir[1024];
    if (snprintf(dir, sizeof dir, "%s/reopen", bro_state_dir()) >= (int)sizeof dir) return false;
    if (make) {
        mkdir(bro_state_dir(), 0700);
        mkdir(dir, 0700);
    }
    return snprintf(path, n, "%s/%s", dir, name) < (int)n;
}

bool peace_fresh_next(void) {
    char path[1100];
    return mark_path(path, sizeof path, "skip", false) && access(path, F_OK) == 0;
}

// Start fresh next time, once. Whoever brings the apps back removes the mark.
void peace_start_fresh(bool on) {
    char path[1100];
    if (peace_show_only || peace_test_mode() || !mark_path(path, sizeof path, "skip", on)) return;
    if (on) touch(path);
    else unlink(path);
}

// PowerOff, Reboot or Suspend. `anyway` goes past the apps that hold it back: logind then has the desktop ask for the
// administrator's password, and the answer can take a while.
static int login1_power(const char *method, bool anyway, bool interactive) {
    if (!anyway) return login1_call(method, "b", interactive);
    sd_bus *b = peace_show_only ? NULL : sysbus();
    if (!b) return -1;
    char flagged[40];
    snprintf(flagged, sizeof flagged, "%sWithFlags", method);
    sd_bus_message *m = NULL;
    sd_bus_error err = SD_BUS_ERROR_NULL;
    int r = sd_bus_message_new_method_call(b, &m, "org.freedesktop.login1", "/org/freedesktop/login1",
                                           "org.freedesktop.login1.Manager", flagged);
    if (r >= 0) r = sd_bus_message_append(m, "t", (uint64_t)1 << 4);   // SD_LOGIND_SKIP_INHIBITORS
    if (r >= 0) r = sd_bus_message_set_allow_interactive_authorization(m, 1);
    if (r >= 0) r = sd_bus_call(b, m, 180 * 1000000ULL, &err, NULL);
    if (r < 0) LOGW("logind %s: %s", flagged, err.message ? err.message : strerror(-r));
    sd_bus_message_unref(m);
    sd_bus_error_free(&err);
    return r < 0 ? -1 : 0;
}

// This sentinel lives exactly as long as the compositor. Set it before asking even
// the first window to close, including direct requests without the menu. The second
// mark outlives it and says the desktop was asked to end, so nothing asks at sign-in.
void peace_freeze(bool on) {
    if (peace_show_only) return;
    const char *runtime = getenv("XDG_RUNTIME_DIR"), *sig = getenv("HYPRLAND_INSTANCE_SIGNATURE");
    if (peace_test_mode() || !runtime || !sig || !*sig || strchr(sig, '/')) return;
    char path[1024];
    int n = snprintf(path, sizeof path, "%s/hypr/%s/.bros-frozen", runtime, sig);
    if (n < 0 || (size_t)n >= sizeof path) return;
    if (on) touch(path);
    else unlink(path);
    if (!mark_path(path, sizeof path, "left", on)) return;
    if (on) touch(path);
    else unlink(path);
}

static int request_action(const struct item *it, bool force);

int peace_run_action(const struct item *it, bool force) {
    if (peace_show_only) return -1;
    if (!it->available || it->disabled || (it->act == A_WINDOWS && !it->entry[0])) return -1;
    if (peace_test_mode()) return stub(it, force);
    bool freeze = it->destructive && it->act != A_SOFT;
    if (freeze) peace_freeze(true);
    int rc = request_action(it, force);
    if (rc && freeze) peace_freeze(false);
    return rc;
}

static int request_action(const struct item *it, bool force) {
    bool interactive = strcmp(it->can, "yes") != 0;   // polkit may ask (inhibited / challenge)
    char cmd[512];
    switch (it->act) {
    case A_LOCK: peace_lock_now(); return 0;
    case A_SLEEP:
        if (login1_power("Suspend", force, interactive) == 0) return 0;
        if (force) return -1;   // the person was asked already
        return run_cmd("systemctl suspend", 10) == 0 ? 0 : -1;
    case A_LOGOUT: {
        char rep[256];
        // A frozen desktop takes the request and never answers.
        if (hypr_request("dispatch hl.dsp.exit()", rep, sizeof rep) > 0 && !strstr(rep, "rror")) return 0;
        return run_cmd("bro peace --end-desktop", 10) == 0 ? 0 : -1;
    }
    case A_SHUTDOWN:
        if (login1_power("PowerOff", force, interactive) == 0) return 0;
        if (force) return -1;
        return run_cmd("systemctl poweroff", 15) == 0 ? 0 : -1;
    case A_SOFT:
        // The same authenticated operation as the sentence owns graceful
        // window closing and recovery. Never fall through to a full reboot.
        execlp("bro", "bro", "peace", "--soft-request", (char *)NULL);
        return -1;
    case A_REBOOT:
        if (login1_power("Reboot", force, interactive) == 0) return 0;
        if (force) return -1;
        return run_cmd("systemctl reboot", 15) == 0 ? 0 : -1;
    case A_FIRMWARE:
        if (login1_call("SetRebootToFirmwareSetup", "b", 1) == 0 && login1_power("Reboot", force, interactive) == 0) return 0;
        if (force) return -1;
        return run_cmd("systemctl reboot --firmware-setup", 15) == 0 ? 0 : -1;
    case A_BOOTMENU:
        if (login1_call("SetRebootToBootLoaderMenu", "t", (uint64_t)30000000) == 0 && login1_power("Reboot", force, interactive) == 0)
            return 0;
        if (force) return -1;
        return run_cmd("systemctl reboot --boot-loader-menu=30", 15) == 0 ? 0 : -1;
    case A_WINDOWS:
        if (!strncmp(it->entry, "bootnext:", 9)) {
            // optional root helper (peaceout/root): sets UEFI BootNext to the Windows Boot Manager only
            snprintf(cmd, sizeof cmd, "pkexec " BOOTNEXT_HELPER " %.4s", it->entry + 9);
            if (run_cmd(cmd, 60) != 0) return -1;
        } else if (login1_call("SetRebootToBootLoaderEntry", "s", it->entry) < 0) {
            snprintf(cmd, sizeof cmd, "systemctl reboot --boot-loader-entry='%s'", it->entry);
            return run_cmd(cmd, 15) == 0 ? 0 : -1;
        }
        if (login1_power("Reboot", force, interactive) == 0) return 0;
        if (force) return -1;
        return run_cmd("systemctl reboot", 15) == 0 ? 0 : -1;
    default: return -1;
    }
}

// ------------------------------------------------------------------------------------------ watchdog
// A detached child that performs the action itself if the animation process dies or hangs: it waits for one
// byte ('D' = done) on a pipe; EOF without it (crash) or the deadline -> run the action. Never blocks shutdown.
pid_t watchdog_start(const struct item *it, double deadline_s, int *write_fd) {
    if (peace_show_only) return -1;
    int fds[2];
    if (pipe2(fds, O_CLOEXEC) < 0) return -1;
    pid_t p = fork();
    if (p == 0) {
        close(fds[1]);
        if (peace_lock_fd >= 0) close(peace_lock_fd);   // a lingering watchdog must not block the next menu
        setsid();
        signal(SIGTERM, SIG_DFL);
        struct pollfd pf = {.fd = fds[0], .events = POLLIN};
        int r = poll(&pf, 1, (int)(deadline_s * 1000));
        char c = 0;
        if (r > 0 && read(fds[0], &c, 1) == 1 && c == 'D') _exit(0);
        LOGW("watchdog: %s - running %s now", r == 0 ? "the send-off took too long" : "the send-off died", it->id);
        _exit(peace_run_action(it, false) == 0 ? 0 : 1);
    }
    close(fds[0]);
    if (p < 0) {
        close(fds[1]);
        return -1;
    }
    *write_fd = fds[1];
    return p;
}

void watchdog_done(int write_fd) {
    if (write_fd < 0) return;
    ssize_t w = write(write_fd, "D", 1);
    (void)w;
    close(write_fd);
}

char *peace_state_line(char *buf, size_t n) {
    struct bro_deck d;
    bro_deck_load(&d, NULL);
    const char *lvl = bro_level_name(bro_send_level("peaceout"));
    long up = 0;
    char *u = bro_read_file("/proc/uptime", NULL);
    if (u) up = atol(u), free(u);
    snprintf(buf, n, "BrOS  \xc2\xb7  %s  \xc2\xb7  %s  \xc2\xb7  up %ldh %02ldm%s", lvl, d.title, up / 3600, (up / 60) % 60,
             bro_bailed() ? "  \xc2\xb7  bailed" : "");
    return buf;
}
