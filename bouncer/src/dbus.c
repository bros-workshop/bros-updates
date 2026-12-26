// dbus.c - services for the lock screen over sd-bus. Everything is asynchronous: a hung media player or
// a slow daemon can never stall the lock screen. Every service is optional; failures just hide the widget.
//   now playing: org.mpris.MediaPlayer2.* on the session bus (title, artist, art, play/pause/skip)
//   battery:     UPower DisplayDevice on the system bus
//   notifications: a session-bus *monitor* connection counts Notify calls made while locked. Only the
//                  replaces_id argument is read (to not count updates); summaries/bodies are never parsed.
//                  The opt-in glint (notify_glint) also reads the urgency hint byte (glint.c), nothing more.
//   reminders:   the org.bros.Reminder Due signal says which of three kinds came due, and nothing else
//   LockedHint:  org.freedesktop.login1.Session.SetLockedHint on our session
// SPDX-License-Identifier: MIT
#include "hint.h"
#include "locker.h"
#include "services.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <systemd/sd-bus.h>

#define MAX_PLAYERS 8

struct player {
    bool used;
    char name[128];
    char status[16];
    char title[256], artist[256], art[1024];
    bool can_prev, can_next, can_play;
    double changed;
};

struct services {
    struct locker *L;
    sd_bus *user, *sys, *mon;
    struct player pl[MAX_PLAYERS];
    char active[128];
    bool fake_media, fake_battery, fake_notifs;
    struct locked_hint hint;
};

static double tnow(void) { return now_s(); }

// ------------------------------------------------------------------------------------------ helpers
static void apply_media(struct services *s) {
    struct locker *L = s->L;
    struct media_info *m = &L->ui.media;
    struct player *best = NULL;
    for (int i = 0; i < MAX_PLAYERS; i++) {
        struct player *p = &s->pl[i];
        if (!p->used || !strcmp(p->status, "Stopped") || !p->status[0]) continue;
        if (!best) best = p;
        else {
            bool pp = !strcmp(p->status, "Playing"), bp = !strcmp(best->status, "Playing");
            if ((pp && !bp) || (pp == bp && p->changed > best->changed)) best = p;
        }
    }
    bool present = best != NULL;
    bool changed = present != m->present;
    if (best) {
        bool playing = !strcmp(best->status, "Playing");
        changed |= strcmp(m->title, best->title) || strcmp(m->artist, best->artist) || playing != m->playing ||
                   m->can_prev != best->can_prev || m->can_next != best->can_next || m->can_play != best->can_play ||
                   strcmp(m->player, best->name);
        bool art_changed = strcmp(m->art_url, best->art) != 0;
        snprintf(m->player, sizeof m->player, "%s", best->name);
        snprintf(m->title, sizeof m->title, "%s", best->title);
        snprintf(m->artist, sizeof m->artist, "%s", best->artist);
        m->playing = playing;
        m->can_prev = best->can_prev;
        m->can_next = best->can_next;
        m->can_play = best->can_play;
        if (art_changed) {
            snprintf(m->art_url, sizeof m->art_url, "%s", best->art);
            image_free(&m->art);
            image_job_cancel(&L->art_job);
            L->art_job.fd = -1;
            if (L->cfg.artwork && best->art[0]) {
                bool net = strncmp(best->art, "file://", 7) != 0;
                if (!net || L->cfg.fetch_art) image_job_start(&L->art_job, best->art, 512, 512, net && L->cfg.fetch_art, 6000);
            }
            changed = true;
        }
    }
    m->present = present;
    if (changed) {
        m->version++;
        L->ui.media_version++;
        lk_dirty_all(L);
    }
}

static struct player *player_slot(struct services *s, const char *name, bool create) {
    for (int i = 0; i < MAX_PLAYERS; i++)
        if (s->pl[i].used && !strcmp(s->pl[i].name, name)) return &s->pl[i];
    if (!create) return NULL;
    for (int i = 0; i < MAX_PLAYERS; i++) {
        if (!s->pl[i].used) {
            memset(&s->pl[i], 0, sizeof s->pl[i]);
            s->pl[i].used = true;
            snprintf(s->pl[i].name, sizeof s->pl[i].name, "%s", name);
            return &s->pl[i];
        }
    }
    return NULL;
}

// Reads a{sv} Metadata into the player.
static void read_metadata(sd_bus_message *m, struct player *p) {
    if (sd_bus_message_enter_container(m, 'a', "{sv}") <= 0) return;
    p->title[0] = p->artist[0] = p->art[0] = 0;
    while (sd_bus_message_enter_container(m, 'e', "sv") > 0) {
        const char *key = NULL;
        if (sd_bus_message_read(m, "s", &key) < 0) break;
        const char *contents = NULL;
        char type;
        sd_bus_message_peek_type(m, &type, &contents);
        if (!strcmp(key, "xesam:title") && contents && !strcmp(contents, "s")) {
            const char *v;
            if (sd_bus_message_read(m, "v", "s", &v) >= 0) snprintf(p->title, sizeof p->title, "%s", v);
        } else if (!strcmp(key, "mpris:artUrl") && contents && !strcmp(contents, "s")) {
            const char *v;
            if (sd_bus_message_read(m, "v", "s", &v) >= 0) snprintf(p->art, sizeof p->art, "%s", v);
        } else if (!strcmp(key, "xesam:artist") && contents && !strcmp(contents, "as")) {
            if (sd_bus_message_enter_container(m, 'v', "as") > 0) {
                if (sd_bus_message_enter_container(m, 'a', "s") > 0) {
                    const char *a;
                    size_t used = 0;
                    while (sd_bus_message_read(m, "s", &a) > 0) {
                        int w = snprintf(p->artist + used, sizeof p->artist - used, "%s%s", used ? ", " : "", a);
                        if (w > 0) used = used + (size_t)w < sizeof p->artist ? used + (size_t)w : sizeof p->artist - 1;
                    }
                    sd_bus_message_exit_container(m);
                }
                sd_bus_message_exit_container(m);
            }
        } else sd_bus_message_skip(m, "v");
        sd_bus_message_exit_container(m);
    }
    sd_bus_message_exit_container(m);
}

static void read_player_props(sd_bus_message *m, struct player *p) {
    if (sd_bus_message_enter_container(m, 'a', "{sv}") <= 0) return;
    while (sd_bus_message_enter_container(m, 'e', "sv") > 0) {
        const char *key = NULL;
        if (sd_bus_message_read(m, "s", &key) < 0) break;
        const char *contents = NULL;
        char type;
        sd_bus_message_peek_type(m, &type, &contents);
        if (!strcmp(key, "PlaybackStatus") && contents && !strcmp(contents, "s")) {
            const char *v;
            if (sd_bus_message_read(m, "v", "s", &v) >= 0) snprintf(p->status, sizeof p->status, "%s", v);
        } else if (!strcmp(key, "Metadata") && contents && !strcmp(contents, "a{sv}")) {
            if (sd_bus_message_enter_container(m, 'v', "a{sv}") > 0) {
                read_metadata(m, p);
                sd_bus_message_exit_container(m);
            }
        } else if (contents && !strcmp(contents, "b") &&
                   (!strcmp(key, "CanGoNext") || !strcmp(key, "CanGoPrevious") || !strcmp(key, "CanPlay") || !strcmp(key, "CanPause"))) {
            int b = 0;
            sd_bus_message_read(m, "v", "b", &b);
            if (!strcmp(key, "CanGoNext")) p->can_next = b;
            else if (!strcmp(key, "CanGoPrevious")) p->can_prev = b;
            else p->can_play = p->can_play || b;
        } else sd_bus_message_skip(m, "v");
        sd_bus_message_exit_container(m);
    }
    sd_bus_message_exit_container(m);
    p->changed = tnow();
}

struct getall_ctx {
    struct services *s;
    char name[128];
};

static int on_player_getall(sd_bus_message *m, void *data, sd_bus_error *err) {
    struct getall_ctx *c = data;
    struct services *s = c->s;
    if (!sd_bus_message_is_method_error(m, NULL)) {
        struct player *p = player_slot(s, c->name, true);
        if (p) {
            p->can_play = false;
            read_player_props(m, p);
            apply_media(s);
        }
    }
    free(c);
    return 0;
}

static void query_player(struct services *s, const char *name) {
    struct getall_ctx *c = calloc(1, sizeof *c);
    if (!c) return;
    c->s = s;
    snprintf(c->name, sizeof c->name, "%s", name);
    if (sd_bus_call_method_async(s->user, NULL, name, "/org/mpris/MediaPlayer2", "org.freedesktop.DBus.Properties", "GetAll",
                                 on_player_getall, c, "s", "org.mpris.MediaPlayer2.Player") < 0)
        free(c);
}

static int on_list_names(sd_bus_message *m, void *data, sd_bus_error *err) {
    struct services *s = data;
    if (sd_bus_message_is_method_error(m, NULL)) return 0;
    if (sd_bus_message_enter_container(m, 'a', "s") <= 0) return 0;
    const char *n;
    while (sd_bus_message_read(m, "s", &n) > 0)
        if (!strncmp(n, "org.mpris.MediaPlayer2.", 23)) query_player(s, n);
    sd_bus_message_exit_container(m);
    return 0;
}

static int on_name_owner(sd_bus_message *m, void *data, sd_bus_error *err) {
    struct services *s = data;
    const char *name, *old, *new_;
    if (sd_bus_message_read(m, "sss", &name, &old, &new_) < 0) return 0;
    if (strncmp(name, "org.mpris.MediaPlayer2.", 23)) return 0;
    if (!new_[0]) {
        struct player *p = player_slot(s, name, false);
        if (p) p->used = false;
        apply_media(s);
    } else query_player(s, name);
    return 0;
}

static int on_props_changed(sd_bus_message *m, void *data, sd_bus_error *err) {
    struct services *s = data;
    // the signal comes from a unique name; refresh every known player (cheap, rare)
    for (int i = 0; i < MAX_PLAYERS; i++)
        if (s->pl[i].used) query_player(s, s->pl[i].name);
    sd_bus_call_method_async(s->user, NULL, "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "ListNames",
                             on_list_names, s, "");
    return 0;
}

// ------------------------------------------------------------------------------------------ battery
static int on_battery(sd_bus_message *m, void *data, sd_bus_error *err) {
    struct services *s = data;
    struct locker *L = s->L;
    if (sd_bus_message_is_method_error(m, NULL)) return 0;
    if (sd_bus_message_enter_container(m, 'a', "{sv}") <= 0) return 0;
    bool present = false;
    double pct = 0;
    uint32_t state = 0, type = 0;
    while (sd_bus_message_enter_container(m, 'e', "sv") > 0) {
        const char *key;
        if (sd_bus_message_read(m, "s", &key) < 0) break;
        const char *contents = NULL;
        char t;
        sd_bus_message_peek_type(m, &t, &contents);
        if (!strcmp(key, "IsPresent") && contents && !strcmp(contents, "b")) {
            int b;
            if (sd_bus_message_read(m, "v", "b", &b) >= 0) present = b;
        } else if (!strcmp(key, "Percentage") && contents && !strcmp(contents, "d")) sd_bus_message_read(m, "v", "d", &pct);
        else if (!strcmp(key, "State") && contents && !strcmp(contents, "u")) sd_bus_message_read(m, "v", "u", &state);
        else if (!strcmp(key, "Type") && contents && !strcmp(contents, "u")) sd_bus_message_read(m, "v", "u", &type);
        else sd_bus_message_skip(m, "v");
        sd_bus_message_exit_container(m);
    }
    sd_bus_message_exit_container(m);
    present = present && type == 2;
    bool charging = state == 1 || state == 5, full = state == 4;
    struct ui *ui = &L->ui;
    if (present != ui->bat_present || charging != ui->bat_charging || full != ui->bat_full || (int)pct != (int)ui->bat_pct) {
        ui->bat_present = present;
        ui->bat_charging = charging;
        ui->bat_full = full;
        ui->bat_pct = (float)pct;
        ui->status_version++;
        lk_dirty_all(L);
    }
    return 0;
}

static void query_battery(struct services *s) {
    sd_bus_call_method_async(s->sys, NULL, "org.freedesktop.UPower", "/org/freedesktop/UPower/devices/DisplayDevice",
                             "org.freedesktop.DBus.Properties", "GetAll", on_battery, s, "s", "org.freedesktop.UPower.Device");
}

static int on_battery_changed(sd_bus_message *m, void *data, sd_bus_error *err) {
    query_battery(data);
    return 0;
}

// ------------------------------------------------------------------------------------------ notifications
static sd_bus *open_monitor(void) {
    sd_bus *b = NULL;
    if (sd_bus_new(&b) < 0) return NULL;
    const char *addr = getenv("DBUS_SESSION_BUS_ADDRESS");
    char def[PATH_MAX];
    if (!addr || !addr[0]) {
        const char *rt = getenv("XDG_RUNTIME_DIR");
        if (!rt) {
            sd_bus_unref(b);
            return NULL;
        }
        snprintf(def, sizeof def, "unix:path=%s/bus", rt);
        addr = def;
    }
    if (sd_bus_set_address(b, addr) < 0 || sd_bus_set_bus_client(b, 1) < 0 || sd_bus_set_monitor(b, 1) < 0 || sd_bus_start(b) < 0) {
        sd_bus_unref(b);
        return NULL;
    }
    sd_bus_message *msg = NULL;
    int r = sd_bus_message_new_method_call(b, &msg, "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus.Monitoring", "BecomeMonitor");
    if (r >= 0) r = sd_bus_message_append(msg, "as", 1, "type='method_call',interface='org.freedesktop.Notifications',member='Notify'");
    if (r >= 0) r = sd_bus_message_append(msg, "u", 0u);
    if (r >= 0) r = sd_bus_call(b, msg, 1500000, NULL, NULL);
    sd_bus_message_unref(msg);
    if (r < 0) {
        LOGD("notification monitor unavailable: %s", strerror(-r));
        sd_bus_unref(b);
        return NULL;
    }
    return b;
}

static void monitor_dispatch(struct services *s) {
    for (int guard = 0; guard < 64; guard++) {
        sd_bus_message *m = NULL;
        int r = sd_bus_process(s->mon, &m);
        if (r < 0) {
            sd_bus_unref(s->mon);
            s->mon = NULL;
            return;
        }
        if (m) {
            uint32_t replaces = 0;
            int urgency = URG_NORMAL;
            // arrival_parse reads replaces_id and the urgency byte only (glint.h): nothing else leaves the message
            if (arrival_parse(m, &replaces, &urgency) && replaces == 0) {
                struct ui *ui = &s->L->ui;
                ui->notif_count++;
                glint_arrive(&ui->glint, s->L->cfg.notify_glint, urgency, now_s());
                LOGD("notification counted (%d)", ui->notif_count);
                ui->status_version++;
                lk_dirty_all(s->L);
            }
            sd_bus_message_unref(m);
        }
        if (r == 0) return;
    }
}

// ------------------------------------------------------------------------------------------ reminders
// One word of our own choosing for each kind. Nothing from the message is ever drawn.
static int on_reminder(sd_bus_message *m, void *data, sd_bus_error *err) {
    struct services *s = data;
    const char *kind = "";
    if (sd_bus_message_read(m, "s", &kind) < 0) kind = "";
    s->L->ui.reminder = !strcmp(kind, "alarm") ? "Alarm" : !strcmp(kind, "timer") ? "Timer" : "Reminder";
    s->L->ui.status_version++;
    lk_dirty_all(s->L);
    return 0;
}

// ------------------------------------------------------------------------------------------ api
struct services *services_start(struct locker *L) {
    struct services *s = calloc(1, sizeof *s);
    if (!s) return NULL;
    s->L = L;
#ifdef BOUNCER_TEST_BUILD
    // test builds can stage the widgets for screenshots without real players/batteries
    const char *fm = getenv("BOUNCER_TEST_MEDIA");  // "Title|Artist|/path/art.png|playing"
    if (fm) {
        char buf[2048];
        snprintf(buf, sizeof buf, "%s", fm);
        char *f[4] = {0};
        char *save = NULL;
        int n = 0;
        for (char *t = strtok_r(buf, "|", &save); t && n < 4; t = strtok_r(NULL, "|", &save)) f[n++] = t;
        struct player *p = player_slot(s, "org.mpris.MediaPlayer2.test", true);
        snprintf(p->title, sizeof p->title, "%s", f[0] ? f[0] : "");
        snprintf(p->artist, sizeof p->artist, "%s", f[1] ? f[1] : "");
        if (f[2] && f[2][0] == '/') snprintf(p->art, sizeof p->art, "file://%s", f[2]);
        snprintf(p->status, sizeof p->status, "%s", f[3] && !strcmp(f[3], "paused") ? "Paused" : "Playing");
        p->can_prev = p->can_next = p->can_play = true;
        s->fake_media = true;
        apply_media(s);
    }
    const char *fb = getenv("BOUNCER_TEST_BATTERY");  // "73|charging"
    if (fb) {
        L->ui.bat_present = true;
        L->ui.bat_pct = (float)atof(fb);
        L->ui.bat_charging = strstr(fb, "charging") != NULL;
        L->ui.status_version++;
        s->fake_battery = true;
    }
    if (getenv("BOUNCER_TEST_NOTIFS")) {
        L->ui.notif_count = atoi(getenv("BOUNCER_TEST_NOTIFS"));
        L->ui.status_version++;
        s->fake_notifs = true;
    }
#endif
    if (sd_bus_open_user(&s->user) >= 0) {
        if (L->cfg.media && !s->fake_media) {
            sd_bus_match_signal(s->user, NULL, "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "NameOwnerChanged", on_name_owner, s);
            sd_bus_add_match(s->user, NULL,
                             "type='signal',interface='org.freedesktop.DBus.Properties',member='PropertiesChanged',path='/org/mpris/MediaPlayer2'",
                             on_props_changed, s);
            sd_bus_call_method_async(s->user, NULL, "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "ListNames",
                                     on_list_names, s, "");
        }
        sd_bus_match_signal(s->user, NULL, NULL, "/org/bros/Reminder", "org.bros.Reminder", "Due", on_reminder, s);
    } else LOGD("no session bus");
    if (sd_bus_open_system(&s->sys) >= 0) {
        if (L->cfg.battery && !s->fake_battery) {
            sd_bus_match_signal(s->sys, NULL, "org.freedesktop.UPower", "/org/freedesktop/UPower/devices/DisplayDevice",
                                "org.freedesktop.DBus.Properties", "PropertiesChanged", on_battery_changed, s);
            query_battery(s);
        }
    } else LOGD("no system bus");
    if ((L->cfg.notifications || L->cfg.notify_glint != NG_OFF) && !s->fake_notifs) s->mon = open_monitor();
    return s;
}

int services_pollfds(struct services *s, struct pollfd *pfds, int max) {
    if (!s) return 0;
    int n = 0;
    sd_bus *b[3] = {s->user, s->sys, s->mon};
    for (int i = 0; i < 3 && n < max; i++) {
        if (!b[i]) continue;
        int fd = sd_bus_get_fd(b[i]);
        int ev = sd_bus_get_events(b[i]);
        if (fd < 0 || ev < 0) continue;
        pfds[n++] = (struct pollfd){fd, (short)ev, 0};
    }
    return n;
}

int services_timeout_ms(struct services *s) {
    if (!s) return -1;
    int best = -1;
    sd_bus *b[3] = {s->user, s->sys, s->mon};
    for (int i = 0; i < 3; i++) {
        if (!b[i]) continue;
        uint64_t usec;
        if (sd_bus_get_timeout(b[i], &usec) <= 0 || usec == UINT64_MAX) continue;
        struct timespec ts;
        clock_gettime(CLOCK_MONOTONIC, &ts);
        uint64_t nowu = (uint64_t)ts.tv_sec * 1000000 + (uint64_t)ts.tv_nsec / 1000;
        int ms = usec <= nowu ? 0 : (int)((usec - nowu + 999) / 1000);
        if (best < 0 || ms < best) best = ms;
    }
    return best;
}

void services_dispatch(struct services *s) {
    if (!s) return;
    sd_bus *b[2] = {s->user, s->sys};
    for (int i = 0; i < 2; i++) {
        if (!b[i]) continue;
        for (int guard = 0; guard < 64; guard++) {
            int r = sd_bus_process(b[i], NULL);
            if (r <= 0) break;
        }
    }
    if (s->mon) monitor_dispatch(s);
}

void services_stop(struct services *s) {
    if (!s) return;
    // The screen is already unlocked by now; this only keeps us on the bus until logind has heard.
    if (s->sys && !locked_hint_settle(&s->hint, s->sys, 2000000)) LOGW("logind did not answer about LockedHint");
    else if (s->hint.error[0]) LOGW("LockedHint was not set: %s", s->hint.error);
    if (s->user) sd_bus_flush_close_unref(s->user);
    if (s->sys) sd_bus_flush_close_unref(s->sys);
    if (s->mon) sd_bus_close_unref(s->mon);
    free(s);
}

void services_media_action(struct services *s, int action) {
    if (!s || !s->L->ui.media.present) return;
    const char *method = action == 0 ? "Previous" : action == 2 ? "Next" : "PlayPause";
#ifdef BOUNCER_TEST_BUILD
    if (s->fake_media || !getenv("BOUNCER_TEST_MEDIA_ACTIONS")) {  // never poke the user's real players
        LOGI("media: %s (test build: not sent)", method);
        return;
    }
#endif
    if (!s->user) return;
    sd_bus_call_method_async(s->user, NULL, s->L->ui.media.player, "/org/mpris/MediaPlayer2", "org.mpris.MediaPlayer2.Player", method,
                             NULL, NULL, "");
    LOGD("media: %s", method);
}

void services_set_locked_hint(struct services *s, bool locked) {
    if (!s || !s->sys) return;
#ifdef BOUNCER_TEST_BUILD
    if (!getenv("BOUNCER_TEST_LOCKEDHINT")) {  // the real session's hint is not ours to flip in tests
        LOGI("LockedHint %s (test build: not sent)", locked ? "true" : "false");
        return;
    }
#endif
    int r = locked_hint_send(&s->hint, s->sys, locked);
    if (r < 0) LOGW("LockedHint was not sent: %s", strerror(-r));
}
