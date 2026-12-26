// bros-phone-notices: an iPhone's notices as BrOS notices, over Bluetooth, with no app on the phone.
//
// An iPhone hands its notices to any paired device that asks (Apple Notification Center Service, ANCS). It only does so
// while a program holds the subscription, and it only comes back to a device that is announcing itself. BlueZ drops both
// when the program that asked exits. That's why this stays open while phone notices are on: it is asleep on two D-Bus
// connections, has no timer unless a question is in flight or an iPhone is here without its notices, and ends with Bluetooth.
//
// Started as "bros-phone-notices found" it only lets new phones find this PC, asks nobody anything, and ends when whoever
// started it hangs up. Phone does that while its iPhone page is open and notices are still off.
//
// Nothing a phone says is written to disk or to the log here. The desktop's own notice history treats these like any other.
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <time.h>
#include <systemd/sd-bus.h>
#include <systemd/sd-daemon.h>
#include <systemd/sd-event.h>
#include <unistd.h>

#ifndef SECOND      // The test's is shorter.
#define SECOND 1000000ull
#endif
#define BLUEZ "org.bluez"
#define SERVICE "7905f431-b5ce-4e99-a40f-4b1e122d00d0"
#define CHARACTERISTIC "org.bluez.GattCharacteristic1"
#define DEVICE "org.bluez.Device1"
#define LOW_ENERGY "org.bluez.Bearer.LE1"
#define BEACON "/org/bros/phone/beacon"
static const char *const KINDS[] = { "9fbf120d-6301-42d9-8c58-25e699a21dbd",    // what happened
                                     "69d1d8f3-45e1-49a8-9821-9bbdfdaad9d9",    // where we ask
                                     "22eac6e9-24d6-4bb5-be44-b36ace7c7bfb" };  // what it answers
enum { SOURCE, CONTROL, DATA, ENDS };
enum { ADDED, MODIFIED, REMOVED };
enum { SILENT = 1, IMPORTANT = 2, OLD = 4, CLEARABLE = 16 };
enum { APP, TITLE, SUBTITLE, MESSAGE, SIZE, DATE, KEYS, PARTS = 5 };     // SIZE we never ask for.
enum { CALL = 1 };
enum { QUEUE = 64, SHOWN = 128, NAMES = 48, ANSWER = 8192, PATH = 128, LOOKERS = 8 };

typedef struct {
    uint32_t uid;
    uint8_t flags, category;
    bool listed, change, gone;      // it came with the phone's whole list, it's about one we've shown, the phone took it back meanwhile
} Ask;
typedef struct {
    uint32_t uid, notice;           // the phone's number, good while live, and the desktop's
    uint32_t waiting;               // for the desktop to tell us its number: which of our requests that is
    uint64_t print;
    uint8_t flags, category;
    bool live, change, gone;        // what the phone said while we waited: it changed, or it went
} Shown;

static struct {
    bool only;               // "found"
    sd_event *event;
    sd_bus *system, *session;
    char adapter[PATH], end[ENDS][PATH], phone[PATH];
    bool powered, announcing;
    bool here, asked;        // the iPhone is connected, and we've asked for its notices
    bool line;               // the line its notices come down is open. Being connected doesn't mean that: the regular kind of
                             // Bluetooth brings it only right after pairing, and a phone's old list of services outlives the link.
    bool late;               // it should have been by now, so we try the other way
    unsigned calls;          // and call the phone ourselves, this often so far
    uint64_t opened_at;      // when the line opened
    time_t listening;        // how far we've heard everything: when the line last closed, or when the first one opened
    bool answers, heard;     // it answered us, and something has come by itself. Only that proves somebody tapped Allow.
    bool open, opened;       // new phones can find this PC, and it was us who opened it
    bool hung;               // once each time the page opens
    unsigned looking, wait;  // Phone windows with the iPhone page open, and the seconds our timer is set to
    const char *told;
    bool asking, probing;
    Ask queue[QUEUE];
    unsigned head, size;
    Shown shown[SHOWN];
    unsigned next;
    uint32_t request;        // the desktop's last one
    struct { char *id, *name; } names[NAMES];
    unsigned known;
    uint8_t answer[ANSWER];
    size_t have;
    char *part[KEYS];
    bool naming;
    uintptr_t question;      // each one's number, so a late refusal can't end the next
    sd_event_source *patience, *nudge;
} S;

static void work(void);
static void settle(void);

static bool truth(const char *path, const char *interface, const char *what) {
    int yes = 0;
    return sd_bus_get_property_trivial(S.system, BLUEZ, path, interface, what, NULL, 'b', &yes) >= 0 && yes;
}

static void put32(uint8_t *p, uint32_t v) { for (int i = 0; i < 4; i++) p[i] = (uint8_t)(v >> (8 * i)); }
static uint32_t get32(const uint8_t *p) { return p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24; }

static void tell(const char *status) {
    if (S.told && !strcmp(S.told, status)) return;
    S.told = status;
    sd_notifyf(0, "STATUS=%s", status);
    const char *run = getenv("XDG_RUNTIME_DIR");
    char path[256];
    if (!run || snprintf(path, sizeof path, "%s/bros-phone-notices", run) >= (int)sizeof path) return;
    FILE *f = fopen(path, "we");
    if (f) { fputs(status, f); fclose(f); }
}

// ---- Announcing ourselves, so the phone comes back by itself ----
static int solicits(sd_bus *b, const char *p, const char *i, const char *n, sd_bus_message *m, void *u, sd_bus_error *e) {
    (void)b; (void)p; (void)i; (void)n; (void)u; (void)e;
    return sd_bus_message_append(m, "as", 1, SERVICE);
}
static int kind(sd_bus *b, const char *p, const char *i, const char *n, sd_bus_message *m, void *u, sd_bus_error *e) {
    (void)b; (void)p; (void)i; (void)n; (void)u; (void)e;
    return sd_bus_message_append(m, "s", "peripheral");
}
static int includes(sd_bus *b, const char *p, const char *i, const char *n, sd_bus_message *m, void *u, sd_bus_error *e) {
    (void)b; (void)p; (void)i; (void)n; (void)u; (void)e;
    return sd_bus_message_append(m, "as", 1, "local-name");
}
static int released(sd_bus_message *m, void *u, sd_bus_error *e) {
    (void)u; (void)e;
    S.announcing = false;
    return sd_bus_reply_method_return(m, "");
}
static const sd_bus_vtable beacon[] = {
    SD_BUS_VTABLE_START(0),
    SD_BUS_METHOD("Release", "", "", released, SD_BUS_VTABLE_UNPRIVILEGED),
    SD_BUS_PROPERTY("Type", "s", kind, 0, SD_BUS_VTABLE_PROPERTY_CONST),
    SD_BUS_PROPERTY("SolicitUUIDs", "as", solicits, 0, SD_BUS_VTABLE_PROPERTY_CONST),
    SD_BUS_PROPERTY("Includes", "as", includes, 0, SD_BUS_VTABLE_PROPERTY_CONST),
    SD_BUS_VTABLE_END
};

static int announced(sd_bus_message *m, void *u, sd_bus_error *e) {
    (void)u; (void)e;
    if (sd_bus_message_is_method_error(m, NULL)) {
        S.announcing = false;
        fprintf(stderr, "Bluetooth didn't let us announce: %s\n", sd_bus_message_get_error(m)->name);
    }
    return 0;
}

// The iPhone page holds a line to us while it's open. Just that long, new phones can find this PC and we press on until the
// notices arrive.
static bool wanted(void) { return S.adapter[0] && S.powered && S.looking && !S.heard; }

// A paired iPhone whose line isn't open is called over low energy, where it always opens one, until it does. That goes for one
// that is here over the regular kind too. With the page open and nobody coming, new phones get their turn.
static bool missing(void) {
    return S.adapter[0] && S.powered && S.phone[0] && !S.line && (S.here ? S.announcing || S.late : !(S.looking && S.late));
}

// Never while new phones can find this PC: an iPhone lists what announces itself apart from what answers its search, so it would
// show this PC twice.
static void announce(void) {
    bool want = missing() && !S.open && !S.opened;
    if (want == S.announcing) return;
    S.announcing = want;
    if (want)
        sd_bus_call_method_async(S.system, NULL, BLUEZ, S.adapter, "org.bluez.LEAdvertisingManager1", "RegisterAdvertisement",
                                 announced, NULL, "oa{sv}", BEACON, 0);
    else if (S.adapter[0] && S.powered)
        sd_bus_call_method_async(S.system, NULL, BLUEZ, S.adapter, "org.bluez.LEAdvertisingManager1",
                                 "UnregisterAdvertisement", announced, NULL, "o", BEACON);
}

// Bluetooth closes a PC again after three minutes, so we may have to open it more than once.
static void show(void) {
    bool want = wanted() && !missing();
    if (want ? S.open || S.opened : !S.opened) return;
    S.opened = want;
    sd_bus_call_method_async(S.system, NULL, BLUEZ, S.adapter, "org.freedesktop.DBus.Properties", "Set", NULL, NULL, "ssv",
                             "org.bluez.Adapter1", "Discoverable", "b", want);
}

static int left(sd_event_source *s, int fd, uint32_t what, void *u) {
    (void)what; (void)u;
    char said[64];
    ssize_t n = read(fd, said, sizeof said);
    if (n > 0 || (n < 0 && (errno == EAGAIN || errno == EINTR))) return 0;
    sd_event_source_disable_unref(s);
    S.looking--;
    settle();
    if (S.only) sd_event_exit(S.event, 0);
    return 0;
}

// However this ends, it hides this PC again. The bus still works here, and no longer after.
static int leaving(sd_event_source *s, void *u) {
    (void)s; (void)u;
    S.looking = 0;
    show();
    return 0;
}

static int looks(sd_event_source *s, int door, uint32_t what, void *u) {
    (void)s; (void)what; (void)u;
    int fd = accept4(door, NULL, NULL, SOCK_CLOEXEC | SOCK_NONBLOCK);
    if (fd < 0) return 0;
    sd_event_source *line = NULL;
    if (S.looking == LOOKERS || sd_event_add_io(S.event, &line, fd, EPOLLIN, left, NULL) < 0) { close(fd); return 0; }
    sd_event_source_set_io_fd_own(line, true);
    if (!S.looking++) { S.hung = S.late = false; S.calls = 0; }
    settle();
    return 0;
}

static void open_door(void) {
    const char *run = getenv("XDG_RUNTIME_DIR");
    struct sockaddr_un at = { .sun_family = AF_UNIX };
    if (!run || snprintf(at.sun_path, sizeof at.sun_path, "%s/bros-phone-notices.sock", run) >= (int)sizeof at.sun_path) return;
    int door = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC | SOCK_NONBLOCK, 0);
    unlink(at.sun_path);
    if (door >= 0 && !bind(door, (struct sockaddr *)&at, sizeof at) && !listen(door, 4)
        && sd_event_add_io(S.event, NULL, door, EPOLLIN, looks, NULL) >= 0) return;
    fprintf(stderr, "Phone's window can't reach this: %s\n", strerror(errno));
    if (door >= 0) close(door);
}

// ---- Notices ----
static char *escape(const char *text) {
    char *out = malloc(strlen(text) * 5 + 1), *o = out;
    if (!out) return NULL;
    for (; *text; text++) {
        if (*text == '&') o = stpcpy(o, "&amp;");
        else if (*text == '<') o = stpcpy(o, "&lt;");
        else if (*text == '>') o = stpcpy(o, "&gt;");
        else *o++ = *text;
    }
    *o = 0;
    return out;
}

static Shown *find(uint32_t uid) {
    for (unsigned i = 0; i < SHOWN; i++) if (S.shown[i].live && S.shown[i].uid == uid) return &S.shown[i];
    return NULL;
}

// A phone sends its whole list each time its line opens, and marks what's old in it. Some apps' notices never get that mark, so
// we go by their own time. A minute's room, for clocks that differ and a phone that was gone before Bluetooth noticed. Without a
// time it shows.
static bool from_before(const Ask *a) {
    struct tm then = { .tm_isdst = -1 };
    const char *end = a->listed && S.part[DATE] ? strptime(S.part[DATE], "%Y%m%dT%H%M%S", &then) : NULL;
    return end && !*end && mktime(&then) + 60 < S.listening;
}

// What makes a notice that very one: its app, its second, its words. A returning phone numbers them anew.
static uint64_t print_of(void) {
    uint64_t h = 14695981039346656037u;
    for (int i = 0; i < KEYS; i++) for (const char *c = S.part[i] ? S.part[i] : ""; ; c++) { h = (h ^ (uint8_t)*c) * 1099511628211u; if (!*c) break; }
    return h;
}

static void put_away(uint32_t notice) {
    sd_bus_call_method_async(S.session, NULL, "org.freedesktop.Notifications", "/org/freedesktop/Notifications",
                             "org.freedesktop.Notifications", "CloseNotification", NULL, NULL, "u", notice);
}

static void ask_about(Ask a) {
    if (S.size == QUEUE) return;
    S.queue[(S.head + S.size++) % QUEUE] = a;
    work();
}

// The desktop has answered, or won't. Until then a change or an end has to wait: only this number says which notice it's about.
static int posted(sd_bus_message *m, void *u, sd_bus_error *e) {
    (void)e;
    Shown *s = NULL;
    for (unsigned i = 0; i < SHOWN; i++) if (S.shown[i].waiting == (uintptr_t)u) s = &S.shown[i];
    if (!s) return 0;       // More than we keep track of came after it.
    s->waiting = 0;
    if (!sd_bus_message_is_method_error(m, NULL)) sd_bus_message_read(m, "u", &s->notice);
    if (s->gone && s->notice) put_away(s->notice);
    if (s->change && s->live) ask_about((Ask){ .uid = s->uid, .flags = s->flags, .category = s->category, .change = true });
    s->gone = s->change = false;
    return 0;
}

static void post(const Ask *a, const char *app) {
    Shown *s = find(a->uid);
    if (a->gone || (a->change && !s)) return;
    uint64_t print = print_of();
    bool dated = S.part[DATE] && *S.part[DATE];     // Without a time, the same words may well be a second message.
    for (unsigned i = 0; i < SHOWN; i++) if (S.shown[i].print == print && (s ? s == &S.shown[i] : dated || a->listed)) {
        S.shown[i].uid = a->uid;
        S.shown[i].live = true;
        S.shown[i].gone = false;
        return;
    }
    if (from_before(a)) return;
    if (s && s->waiting) { s->change = true; return; }      // We ask for its words again then.
    static const char *const sorts[] = { "", "call.incoming", "call.unanswered", "call", "im.received", "", "email.arrived" };
    const char *title = S.part[TITLE] && *S.part[TITLE] ? S.part[TITLE] : app;
    char *under = escape(S.part[SUBTITLE] ? S.part[SUBTITLE] : ""), *text = escape(S.part[MESSAGE] ? S.part[MESSAGE] : ""), *body = NULL;
    if (under && text && asprintf(&body, "%s%s%s", under, *under && *text ? "\n" : "", text) >= 0) {
        uint32_t replaces = s ? s->notice : 0;
        if (!++S.request) S.request++;
        if (!s) s = &S.shown[S.next++ % SHOWN];
        *s = (Shown){ .uid = a->uid, .notice = replaces, .waiting = S.request, .print = print, .flags = a->flags, .category = a->category, .live = true };
        sd_bus_call_method_async(S.session, NULL, "org.freedesktop.Notifications", "/org/freedesktop/Notifications",
                                 "org.freedesktop.Notifications", "Notify", posted, (void *)(uintptr_t)S.request, "susssasa{sv}i", app, replaces, "phone",
                                 title, body, 0, 3, "urgency", "y", a->flags & SILENT ? 0 : 1,
                                 "category", "s", a->category < 7 ? sorts[a->category] : "", "x-bros-from-phone", "b", 1, -1);
    }
    free(under); free(text); free(body);
}

static void forget(uint32_t uid) {
    Shown *s = find(uid);
    if (!s) return;
    s->live = false;
    if (s->waiting) s->gone = true;
    else if (s->notice) put_away(s->notice);
}

// ---- Asking the phone ----
static void done(void) {
    for (int i = 0; i < KEYS; i++) { free(S.part[i]); S.part[i] = NULL; }
    S.have = 0;
    if (!S.probing) { S.head = (S.head + 1) % QUEUE; S.size--; }
    S.asking = S.naming = S.probing = false;
    sd_event_source_set_enabled(S.patience, SD_EVENT_OFF);
    work();
}

static int tired(sd_event_source *s, uint64_t t, void *u) {
    (void)s; (void)t; (void)u;
    if (S.asking) done();   // It never answered. The next one may.
    return 0;
}

static int written(sd_bus_message *m, void *u, sd_bus_error *e) {
    (void)e;
    if (!u || (uintptr_t)u != S.question || !S.asking || !sd_bus_message_is_method_error(m, NULL)) return 0;
    if (S.probing) fprintf(stderr, "The phone won't answer yet: %s\n", sd_bus_message_get_error(m)->message);
    done();     // A notice that's already gone from the phone, or it doesn't let us ask yet.
    return 0;
}

static void write_to_phone(const uint8_t *data, size_t size, bool answers) {
    sd_bus_message *m = NULL;
    if (answers) S.question++;
    if (sd_bus_message_new_method_call(S.system, &m, BLUEZ, S.end[CONTROL], CHARACTERISTIC, "WriteValue") >= 0
        && sd_bus_message_append_array(m, 'y', data, size) >= 0
        && sd_bus_message_append(m, "a{sv}", 1, "type", "s", "request") >= 0)
        sd_bus_call_async(S.system, NULL, m, written, answers ? (void *)S.question : NULL, 0);
    sd_bus_message_unref(m);
    if (answers) {
        uint64_t now;
        sd_event_now(S.event, CLOCK_MONOTONIC, &now);
        sd_event_source_set_time(S.patience, now + 10 * 1000000ull);
        sd_event_source_set_enabled(S.patience, SD_EVENT_ONESHOT);
    }
}

static void work(void) {
    if (S.asking || !S.size || !S.asked) return;
    const Ask *a = &S.queue[S.head];
    uint8_t ask[] = { 0, 0, 0, 0, 0, APP, TITLE, 120, 0, SUBTITLE, 120, 0, MESSAGE, 0, 2, DATE };
    put32(ask + 1, a->uid);
    S.asking = true;
    S.have = 0;
    write_to_phone(ask, sizeof ask, true);
}

static void ask_name(const char *id) {
    uint8_t ask[256] = { 1 };
    size_t length = strlen(id);
    memcpy(ask + 1, id, length + 1);
    ask[length + 2] = 0;
    S.naming = true;
    S.have = 0;
    write_to_phone(ask, length + 3, true);
}

// May we have its notices? A phone with none waiting sends nothing after a yes, so ask it something it can always answer.
static void probe(void) {
    if (S.asking || S.heard || !(S.part[APP] = strdup("com.apple.MobileSMS"))) return;
    S.asking = S.probing = true;
    ask_name(S.part[APP]);
}

static const char *name_of(const char *id) {
    for (unsigned i = 0; i < NAMES; i++) if (S.names[i].id && !strcmp(S.names[i].id, id)) return S.names[i].name;
    return NULL;
}

static void learn(const char *id, const char *name) {
    unsigned at = S.known++ % NAMES;
    free(S.names[at].id); free(S.names[at].name);
    S.names[at].id = strdup(id); S.names[at].name = strdup(name);
}

static bool plain(const char *text) {   // The bus takes valid UTF-8 only, and a phone cuts long text where it likes.
    const uint8_t *p = (const uint8_t *)text;
    while (*p) {
        int more = *p < 0x80 ? 0 : *p >= 0xc2 && *p < 0xe0 ? 1 : (*p & 0xf0) == 0xe0 ? 2 : *p >= 0xf0 && *p < 0xf5 ? 3 : -1;
        if (more < 0) return false;
        if ((*p == 0xe0 && p[1] < 0xa0) || (*p == 0xed && p[1] > 0x9f) || (*p == 0xf0 && p[1] < 0x90) || (*p == 0xf4 && p[1] > 0x8f)) return false;
        for (p++; more--; p++) if ((*p & 0xc0) != 0x80) return false;
    }
    return true;
}

static char *words(const uint8_t *data, size_t size) {
    char *text = strndup((const char *)data, size);
    if (!text) return NULL;
    for (size_t end = strlen(text), cut = 0; !plain(text) && end && cut < 4; cut++) text[--end] = 0;
    if (!plain(text)) *text = 0;
    for (char *c = text; *c; c++) if ((uint8_t)*c < 0x20 && *c != '\n') *c = ' ';
    return text;
}

// Answers come in pieces of whatever size the radio carries. True once `count` parts are whole.
static bool whole(size_t at, int count) {
    for (; count; count--) {
        if (at + 3 > S.have) return false;
        size_t size = S.answer[at + 1] | (size_t)S.answer[at + 2] << 8;
        at += 3 + size;
        if (at > S.have) return false;
    }
    return true;
}

static void answered(const uint8_t *data, size_t size) {
    if (!S.asking) return;
    if (size > ANSWER - S.have) { done(); return; }
    memcpy(S.answer + S.have, data, size);
    S.have += size;
    const Ask a = S.queue[S.head];
    if (!S.naming) {
        if (S.have < 5 || !whole(5, PARTS)) return;
        if (S.answer[0] != 0 || get32(S.answer + 1) != a.uid) { S.have = 0; return; }   // Not what we asked. Ours may still come.
        for (size_t at = 5, i = 0; i < PARTS; i++) {
            size_t long_ = S.answer[at + 1] | (size_t)S.answer[at + 2] << 8;
            uint8_t which = S.answer[at];
            if (which < KEYS && !S.part[which]) S.part[which] = words(S.answer + at + 3, long_);
            at += 3 + long_;
        }
        const char *id = S.part[APP] ? S.part[APP] : "", *name = name_of(id);
        size_t length = strlen(id);
        if (!name && length && length < 200) {   // Its first notice from this app: what is it called?
            ask_name(id);
            return;
        }
        post(&a, name && *name ? name : "Phone");
        done();
        return;
    }
    const uint8_t *end = memchr(S.answer + 1, 0, S.have > 1 ? S.have - 1 : 0);
    if (!end || !whole((size_t)(end - S.answer) + 1, 1)) return;
    size_t at = (size_t)(end - S.answer) + 1;
    char *name = words(S.answer + at + 3, S.answer[at + 1] | (size_t)S.answer[at + 2] << 8);
    if (S.answer[0] == 1 && name && *name && S.part[APP] && !name_of(S.part[APP])) learn(S.part[APP], name);
    if (S.probing) S.answers = true;
    else post(&a, name && *name ? name : "Phone");
    free(name);
    done();
    settle();
}

static void happened(const uint8_t *data, size_t size) {
    if (size < 8) return;
    if (!S.heard) { S.heard = true; settle(); }
    uint8_t what = data[0], flags = data[1], category = data[2];
    uint32_t uid = get32(data + 4);
    Ask *asked = S.asking && !S.probing ? &S.queue[S.head] : NULL;      // The one it's telling us about right now.
    if (asked && asked->uid != uid) asked = NULL;
    if (what == REMOVED) {
        if (asked) asked->gone = true;
        for (unsigned i = S.asking && !S.probing ? 1 : 0; i < S.size; i++) {     // Not even asked for yet: never show it.
            unsigned at = (S.head + i) % QUEUE;
            if (S.queue[at].uid != uid) continue;
            for (; i + 1 < S.size; i++) S.queue[(S.head + i) % QUEUE] = S.queue[(S.head + i + 1) % QUEUE];
            S.size--;
            break;
        }
        forget(uid);
        return;
    }
    if (flags & OLD) return;                          // From before the phone came: seen there already.
    if (what == MODIFIED && !find(uid) && !asked) return;
    uint64_t now;
    sd_event_now(S.event, CLOCK_MONOTONIC, &now);
    ask_about((Ask){ .uid = uid, .flags = flags, .category = category, .change = what == MODIFIED,
                     .listed = what == ADDED && (!S.line || now - S.opened_at < 5 * SECOND) });
}

// ---- Holding the phone's line ----
// An iPhone takes our subscription before anybody has tapped Allow, says nothing is wrong, and never sends a thing on it. After
// the yes it has to be asked again. So each new connection asks anew, and while the iPhone page is open we ask every few
// seconds until something has come.
static bool under(const char *path, const char *phone) {
    size_t n = strlen(phone);
    return n && !strncmp(path, phone, n) && path[n] == '/';
}

static bool offers(void) {
    for (int i = 0; i < ENDS; i++) if (!under(S.end[i], S.phone)) return false;
    return true;
}

static void hush(void) {
    if (S.line) S.listening = time(NULL);
    for (int i = 0; i < KEYS; i++) { free(S.part[i]); S.part[i] = NULL; }
    S.asked = S.line = S.answers = S.heard = S.asking = S.naming = S.probing = false;
    S.size = 0;
    S.have = 0;
    sd_event_source_set_enabled(S.patience, SD_EVENT_OFF);
    for (unsigned i = 0; i < SHOWN; i++) S.shown[i].live = S.shown[i].change = false;     // Its numbers start over with the next connection.
}

static int hearing(sd_bus_message *m, void *u, sd_bus_error *e) {
    (void)u; (void)e;
    if (!sd_bus_message_is_method_error(m, NULL)) return 0;
    const sd_bus_error *why = sd_bus_message_get_error(m);
    fprintf(stderr, "The phone doesn't share its notices yet: %s\n", why->message);
    if (S.here && strcmp(why->name, "org.bluez.Error.NotConnected") && strcmp(why->name, "org.bluez.Error.InProgress")) S.line = true;    // It said so itself.
    settle();
    return 0;
}

static void ask_again(void) {
    if (S.probing) done();
    S.asked = true;
    // The answers' line first, so the first question can't be asked before we'd hear the reply. Bluetooth tells us when both
    // are open ("Notifying"), and that's when we ask.
    for (int i = DATA; i >= SOURCE; i -= DATA - SOURCE)
        sd_bus_call_method_async(S.system, NULL, BLUEZ, S.end[i], CHARACTERISTIC, "StopNotify", NULL, NULL, "");
    for (int i = DATA; i >= SOURCE; i -= DATA - SOURCE)
        sd_bus_call_method_async(S.system, NULL, BLUEZ, S.end[i], CHARACTERISTIC, "StartNotify", hearing, NULL, "");
}

// An iPhone that comes back by itself takes the regular kind, for its music, and may then not answer our beacon for as long as it
// stays (seen for four minutes). Calling it over low energy brings its notices, and the song plays on. It may be at the edge of
// range, so we call a few times, further and further apart. An answer isn't needed: we see it when the line opens.
static const uint16_t CALLS[] = { 4, 15, 30, 60, 120 };
enum { ENOUGH = sizeof CALLS / sizeof *CALLS };

static int called(sd_bus_message *m, void *u, sd_bus_error *e) {
    (void)u; (void)e;
    if (sd_bus_message_is_method_error(m, NULL) && !S.line) fprintf(stderr, "The phone didn't take our call: %s\n", sd_bus_message_get_error(m)->message);
    return 0;
}

static void call(void) {
    if (S.calls++ && S.announcing) {     // A fresh beacon each time but the first.
        S.announcing = false;
        sd_bus_call_method_async(S.system, NULL, BLUEZ, S.adapter, "org.bluez.LEAdvertisingManager1", "UnregisterAdvertisement", NULL, NULL, "o", BEACON);
    }
    sd_bus_call_method_async(S.system, NULL, BLUEZ, S.phone, LOW_ENERGY, "Connect", called, NULL, "");
}

static bool hang_up(void) { return S.looking && !S.hung && S.calls == 2; }

static int nudged(sd_event_source *s, uint64_t t, void *u) {
    (void)s; (void)t; (void)u;
    S.wait = 0;
    if (S.line) ask_again();
    else if (!S.late) S.late = true;
    else if (hang_up()) {       // Only with the page open, because this stops its music for a moment.
        S.hung = true;
        sd_bus_call_method_async(S.system, NULL, BLUEZ, S.phone, DEVICE, "Disconnect", NULL, NULL, "");
    } else call();
    settle();
    return 0;
}

// Everything that follows from what we know now: what the page says, who can see this PC, and what the timer is for.
static void settle(void) {
    if (S.only) { show(); return; }
    if (S.here && offers() && !S.asked) ask_again();
    unsigned wait = !S.powered || !S.phone[0] || S.heard ? 0
        : S.line ? S.looking ? 4 : 0                                     // ask again, until somebody has tapped Allow
        : S.here ? !S.late ? 4 : hang_up() ? 12 : S.calls < ENOUGH ? CALLS[S.calls] : 0     // beacon, call, hang up once
        : S.looking && !S.late ? 10 : 0;                                 // it isn't coming, so let new phones find this PC
    if (!wait) sd_event_source_set_enabled(S.nudge, SD_EVENT_OFF);
    else if (wait != S.wait) {
        uint64_t now;
        sd_event_now(S.event, CLOCK_MONOTONIC, &now);
        sd_event_source_set_time(S.nudge, now + wait * SECOND);
        sd_event_source_set_enabled(S.nudge, SD_EVENT_ONESHOT);
    }
    S.wait = wait;
    announce();
    show();
    tell(!S.powered ? "dark" : S.heard ? "on" : S.answers ? "ready" : S.line ? "allow" : !S.here ? "waiting" : S.looking && wait && (!S.hung || S.calls < 2) ? "again" : "sound");
}

static bool iphone(const char *path) {
    if (under(S.end[SOURCE], path)) return true;
    char *icon = NULL, *made = NULL;
    bool yes = sd_bus_get_property_string(S.system, BLUEZ, path, DEVICE, "Icon", NULL, &icon) >= 0 && !strcmp(icon, "phone")
        && sd_bus_get_property_string(S.system, BLUEZ, path, DEVICE, "Modalias", NULL, &made) >= 0
        && !strncasecmp(made, "bluetooth:v004C", 15);
    free(icon); free(made);
    return yes;
}

// A paired iPhone, here or away. Either kind of Bluetooth will do, its notices come over both.
static void look_at(const char *path) {
    if (strcmp(path, S.phone)) {
        if (S.here || !truth(path, DEVICE, "Paired") || !iphone(path)) return;
        snprintf(S.phone, sizeof S.phone, "%s", path);
    }
    bool here = truth(path, DEVICE, "Connected") && truth(path, DEVICE, "Paired");
    if (here == S.here) return;
    hush();
    S.here = here;
    S.late = here && S.announcing;      // It came past our beacon without a look at it.
    S.calls = 0;
    S.wait = 0;
}

static int gone(sd_bus_message *m, void *u, sd_bus_error *e) {
    (void)u; (void)e;
    const char *path;
    if (sd_bus_message_read(m, "o", &path) < 0) return 0;
    if (!strcmp(path, S.adapter)) { S.adapter[0] = 0; S.powered = S.announcing = S.opened = false; sd_event_exit(S.event, 0); }
    for (int i = 0; i < ENDS; i++) if (!strcmp(path, S.end[i])) { S.end[i][0] = 0; hush(); }
    if (!strcmp(path, S.phone) && !truth(path, DEVICE, "Paired")) { hush(); S.phone[0] = 0; S.here = false; }
    settle();
    return 0;
}

// One interface's properties: a{sv}. Only a few of them mean anything here.
static void read_properties(sd_bus_message *m, const char *path, const char *interface, bool fresh) {
    bool adapter = !strcmp(interface, "org.bluez.Adapter1"), device = !strcmp(interface, DEVICE);
    bool end = !strcmp(interface, CHARACTERISTIC), link = !strncmp(interface, "org.bluez.Bearer.", 17), look = false;
    if (adapter && fresh && !S.adapter[0]) snprintf(S.adapter, sizeof S.adapter, "%s", path);
    if (sd_bus_message_enter_container(m, 'a', "{sv}") < 0) return;
    while (sd_bus_message_enter_container(m, 'e', "sv") > 0) {
        const char *key = "", *type = "";
        sd_bus_message_read(m, "s", &key);
        sd_bus_message_peek_type(m, NULL, &type);
        int yes = 0;
        if (adapter && !strcmp(key, "Powered") && !strcmp(path, S.adapter)) {
            sd_bus_message_read(m, "v", "b", &yes);
            S.powered = yes;
            if (!yes) { S.announcing = S.opened = S.here = false; hush(); }
        } else if (adapter && !strcmp(key, "Discoverable") && !strcmp(path, S.adapter)) {
            sd_bus_message_read(m, "v", "b", &yes);
            S.open = yes;
            if (!yes) S.opened = false;
        } else if (device && (!strcmp(key, "Connected") || !strcmp(key, "Paired") || !strcmp(key, "Modalias"))) {
            sd_bus_message_skip(m, "v");
            look = true;
        } else if (link && !fresh && !strcmp(key, "Connected") && !strcmp(path, S.phone)) {
            sd_bus_message_read(m, "v", "b", &yes);
            if (!yes) hush();   // It left one kind of Bluetooth and may still be here by the other. Its line has to be opened there.
        } else if (end && fresh && !strcmp(key, "UUID")) {
            const char *uuid = "";
            sd_bus_message_read(m, "v", "s", &uuid);
            for (int i = 0; i < ENDS; i++)
                if (!strcasecmp(uuid, KINDS[i]) && (!S.here || under(path, S.phone) || !offers())) snprintf(S.end[i], sizeof S.end[i], "%s", path);
        } else if (end && !fresh && !strcmp(key, "Notifying") && !strcmp(path, S.end[SOURCE])) {
            sd_bus_message_read(m, "v", "b", &yes);
            if (yes && S.here) {
                sd_event_now(S.event, CLOCK_MONOTONIC, &S.opened_at);
                if (!S.listening) S.listening = time(NULL);
                S.line = true;
                S.late = false;
                S.calls = 0;
                probe();
            }
        } else if (end && !fresh && !strcmp(key, "Value") && !strcmp(type, "ay")) {
            const void *data;
            size_t size;
            sd_bus_message_enter_container(m, 'v', "ay");
            if (sd_bus_message_read_array(m, 'y', &data, &size) >= 0 && S.asked) {
                if (!strcmp(path, S.end[SOURCE])) happened(data, size);
                else if (!strcmp(path, S.end[DATA])) answered(data, size);
            }
            sd_bus_message_exit_container(m);
        } else sd_bus_message_skip(m, "v");
        sd_bus_message_exit_container(m);
    }
    sd_bus_message_exit_container(m);
    if (look) look_at(path);
}

static void read_object(sd_bus_message *m) {
    const char *path = "", *interface = "";
    sd_bus_message_read(m, "o", &path);
    sd_bus_message_enter_container(m, 'a', "{sa{sv}}");
    while (sd_bus_message_enter_container(m, 'e', "sa{sv}") > 0) {
        sd_bus_message_read(m, "s", &interface);
        read_properties(m, path, interface, true);
        sd_bus_message_exit_container(m);
    }
    sd_bus_message_exit_container(m);
}

// Apple's lines may show up before the rest of what tells us it's an iPhone.
static void whose(void) {
    char phone[PATH];
    snprintf(phone, sizeof phone, "%s", S.end[SOURCE]);
    char *cut = strstr(phone, "/service");
    if (cut) { *cut = 0; look_at(phone); }
}

static int came(sd_bus_message *m, void *u, sd_bus_error *e) {
    (void)u; (void)e;
    read_object(m);
    whose();
    settle();
    return 0;
}

static int changed(sd_bus_message *m, void *u, sd_bus_error *e) {
    (void)u; (void)e;
    const char *interface = "";
    sd_bus_message_read(m, "s", &interface);
    read_properties(m, sd_bus_message_get_path(m), interface, false);
    settle();
    return 0;
}

static int owner(sd_bus_message *m, void *u, sd_bus_error *e) {
    (void)u; (void)e;
    const char *name, *old, *now;
    if (sd_bus_message_read(m, "sss", &name, &old, &now) >= 0 && !*now) { S.opened = false; sd_event_exit(S.event, 0); }   // Bluetooth stopped.
    return 0;
}

static int closed(sd_bus_message *m, void *u, sd_bus_error *e) {
    (void)u; (void)e;
    uint32_t id, reason;
    if (sd_bus_message_read(m, "uu", &id, &reason) < 0) return 0;
    for (unsigned i = 0; i < SHOWN; i++) {
        Shown *s = &S.shown[i];
        if (!s->live || !id || s->notice != id) continue;
        if (reason == 1) return 0;   // It timed out here and still waits on the phone. A later change shows it again.
        s->live = false;
        s->gone = s->waiting;        // A change of it is on its way to the desktop, and would bring it back.
        // You cleared it here, so it's cleared there. A call's second button is Decline, which clearing never means.
        if (reason == 2 && S.asked && s->flags & CLEARABLE && s->category != CALL) {
            uint8_t act[6] = { 2, 0, 0, 0, 0, 1 };
            put32(act + 1, s->uid);
            write_to_phone(act, sizeof act, false);
        }
        return 0;
    }
    return 0;
}

int main(int argc, char **argv) {
    int r;
    S.only = argc > 1 && !strcmp(argv[1], "found");
    sd_bus_message *all = NULL;
    if ((r = sd_event_default(&S.event)) < 0 || (r = sd_bus_open_system(&S.system)) < 0 || (r = sd_bus_open_user(&S.session)) < 0) goto out;
    sd_event_set_signal_exit(S.event, true);
    sd_bus_attach_event(S.system, S.event, 0);
    sd_bus_attach_event(S.session, S.event, 0);
    sd_event_add_time(S.event, &S.patience, CLOCK_MONOTONIC, 0, 0, tired, NULL);
    sd_event_source_set_enabled(S.patience, SD_EVENT_OFF);
    sd_event_add_time(S.event, &S.nudge, CLOCK_MONOTONIC, 0, 0, nudged, NULL);
    sd_event_source_set_enabled(S.nudge, SD_EVENT_OFF);
    sd_event_source *last = NULL;
    sd_event_add_exit(S.event, &last, leaving, NULL);
    sd_event_source_set_priority(last, SD_EVENT_PRIORITY_IMPORTANT);
    if ((r = sd_bus_add_object_vtable(S.system, NULL, BEACON, "org.bluez.LEAdvertisement1", beacon, NULL)) < 0) goto out;
    sd_bus_match_signal(S.system, NULL, BLUEZ, "/", "org.freedesktop.DBus.ObjectManager", "InterfacesAdded", came, NULL);
    sd_bus_match_signal(S.system, NULL, BLUEZ, "/", "org.freedesktop.DBus.ObjectManager", "InterfacesRemoved", gone, NULL);
    // Only these kinds of change wake us.
    for (int i = 0; i < (S.only ? 1 : 5); i++) {
        char rule[256];
        snprintf(rule, sizeof rule, "type='signal',sender='" BLUEZ "',interface='org.freedesktop.DBus.Properties',"
                 "member='PropertiesChanged',arg0='%s'", (const char *[]){ "org.bluez.Adapter1", DEVICE, LOW_ENERGY, "org.bluez.Bearer.BREDR1", CHARACTERISTIC }[i]);
        sd_bus_add_match(S.system, NULL, rule, changed, NULL);
    }
    sd_bus_add_match(S.system, NULL, "type='signal',sender='org.freedesktop.DBus',member='NameOwnerChanged',arg0='" BLUEZ "'", owner, NULL);
    sd_bus_match_signal(S.session, NULL, "org.freedesktop.Notifications", "/org/freedesktop/Notifications",
                        "org.freedesktop.Notifications", "NotificationClosed", closed, NULL);
    r = sd_bus_call_method(S.system, BLUEZ, "/", "org.freedesktop.DBus.ObjectManager", "GetManagedObjects", NULL, &all, "");
    if (r < 0) { r = 0; goto out; }   // No Bluetooth here, so nothing to do.
    sd_bus_message_enter_container(all, 'a', "{oa{sa{sv}}}");
    while (sd_bus_message_enter_container(all, 'e', "oa{sa{sv}}") > 0) { read_object(all); sd_bus_message_exit_container(all); }
    all = sd_bus_message_unref(all);
    if (!S.adapter[0]) goto out;
    if (S.only) {
        sd_event_source *line = NULL;
        if ((r = sd_event_add_io(S.event, &line, STDIN_FILENO, EPOLLIN, left, NULL)) < 0) goto out;
        S.looking = 1;
        settle();
        r = sd_event_loop(S.event);
        goto out;
    }
    open_door();
    whose();
    settle();
    sd_notify(0, "READY=1");
    r = sd_event_loop(S.event);
    tell("");
out:
    if (r < 0) fprintf(stderr, "bros-phone-notices: %s\n", strerror(-r));
    sd_bus_flush_close_unref(S.system);
    sd_bus_flush_close_unref(S.session);
    return r < 0;
}
