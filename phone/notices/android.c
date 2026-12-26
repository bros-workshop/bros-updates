// bros-phone-android: an Android phone's notices as BrOS notices, through the KDE Connect app on it.
//
// Android hands its notices to an app, and that app hands them to a paired PC over one open TLS connection. The PC opens
// that connection itself, so nothing here listens for strangers and the firewall stays shut. It stays open while phone
// notices are on: the app only pushes to a connection that's there. With the phone here it sleeps on one socket. With the
// phone away it waits for its hello on the network and knocks at the last address every three minutes.
//
// In phone/android/: key.pem (ours, made by app.py), address (where the phone was last), print (whose key we trust), and for a
// moment answer (what the person said in Phone about the eight letters).
// Nothing a phone says is written to disk or to the log here.
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <ifaddrs.h>
#include <malloc.h>
#include <linux/filter.h>
#include <linux/netlink.h>
#include <linux/rtnetlink.h>
#include <netinet/tcp.h>
#include <openssl/err.h>
#include <openssl/pem.h>
#include <openssl/sha.h>
#include <openssl/ssl.h>
#include <signal.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/epoll.h>
#include <sys/inotify.h>
#include <sys/stat.h>
#include <systemd/sd-bus.h>
#include <systemd/sd-daemon.h>
#include <systemd/sd-event.h>
#include <systemd/sd-json.h>
#include <time.h>
#include <unistd.h>

#define SECOND 1000000ull
#define NOTICE "kdeconnect.notification"
#define ANSWER "kdeconnect.notification.request"
enum { PORT = 1716, NEWEST = 8, LONGEST = 256 << 10, SHOWN = 128, TEXT = 600, QUIET = 300 };
enum { AWAY, KNOCKING, SHAKING, MEETING, ASKING, HERE };

typedef struct { char *id; uint32_t notice; uint64_t what; bool live; } Shown;

static struct {
    sd_event *event;
    sd_bus *session;
    sd_event_source *io, *clock, *ear_io, *answer;
    SSL_CTX *tls;
    SSL *line;
    X509 *ours, *theirs;
    int socket, ear, step;
    char folder[400], us[64], name[33], letters[10];
    struct sockaddr_in phone;
    uint8_t print[32];
    bool paired, newer, flowing, phone_yes, pc_yes;
    int64_t asked;
    unsigned tries;
    uint64_t began;
    char *in, *out;
    size_t have, room, owed, sent;
    Shown shown[SHOWN];
    unsigned next;
} S;

static void away(uint64_t again);
static void meet(void);
static void hang_up(void);
static int answered(sd_event_source *src, const struct inotify_event *e, void *u);

static void tell(const char *status) {
    sd_notifyf(0, "STATUS=%s", status);
    const char *run = getenv("XDG_RUNTIME_DIR");
    char path[256];
    if (!run || snprintf(path, sizeof path, "%s/bros-phone-android", run) >= (int)sizeof path) return;
    FILE *f = fopen(path, "we");
    if (f) { fputs(status, f); fclose(f); }
}

static uint64_t now(void) { uint64_t t = 0; sd_event_now(S.event, CLOCK_BOOTTIME, &t); return t; }

static void alarm_in(uint64_t wait) {
    sd_event_source_set_time_accuracy(S.clock, wait / 8);   // Long waits may share a wake-up with something else.
    sd_event_source_set_time(S.clock, now() + wait);
    sd_event_source_set_enabled(S.clock, SD_EVENT_ONESHOT);
}

// ---- Files ----
static bool load(const char *name, char *into, size_t size) {
    char path[480];
    snprintf(path, sizeof path, "%s/%s", S.folder, name);
    FILE *f = fopen(path, "re");
    if (!f) return false;
    bool good = fgets(into, (int)size, f) != NULL;
    fclose(f);
    if (good) into[strcspn(into, "\n")] = 0;
    return good;
}

static void save(const char *name, const char *text) {
    char path[480], fresh[484];
    snprintf(path, sizeof path, "%s/%s", S.folder, name);
    snprintf(fresh, sizeof fresh, "%s.new", path);
    int fd = open(fresh, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC | O_NOFOLLOW, 0600);
    if (fd < 0) return;
    bool good = write(fd, text, strlen(text)) == (ssize_t)strlen(text) && fsync(fd) == 0;
    close(fd);
    if (!good || rename(fresh, path) < 0) unlink(fresh);
}

static bool read_address(void) {
    char text[64];
    if (!load("address", text, sizeof text)) return false;
    char *port = strchr(text, ':');
    if (port) *port++ = 0;
    S.phone = (struct sockaddr_in){ .sin_family = AF_INET, .sin_port = htons(port && atoi(port) > 0 ? (uint16_t)atoi(port) : PORT) };
    return inet_pton(AF_INET, text, &S.phone.sin_addr) == 1;
}

static bool drop(const char *name) {
    char path[480];
    snprintf(path, sizeof path, "%s/%s", S.folder, name);
    return unlink(path) == 0;
}

// ---- Notices ----
static size_t cut(const char *text, size_t most) {   // Between two letters, never inside one.
    size_t size = strnlen(text, most + 1);
    if (size > most) for (size = most; size && ((uint8_t)text[size] & 0xc0) == 0x80; size--);
    return size;
}

static char *escape(const char *text) {
    size_t size = cut(text, TEXT);
    char *out = malloc(size * 5 + 4), *o = out;
    if (!out) return NULL;
    for (size_t i = 0; i < size; i++) {
        if (text[i] == '&') o = stpcpy(o, "&amp;");
        else if (text[i] == '<') o = stpcpy(o, "&lt;");
        else if (text[i] == '>') o = stpcpy(o, "&gt;");
        else *o++ = (uint8_t)text[i] < 0x20 && text[i] != '\n' ? ' ' : text[i];
    }
    strcpy(o, text[size] ? "…" : "");
    return out;
}

static Shown *find(const char *id) {
    for (unsigned i = 0; i < SHOWN; i++) if (S.shown[i].live && !strcmp(S.shown[i].id, id)) return &S.shown[i];
    return NULL;
}

static void desktop(const char *method, uint32_t id) {
    sd_bus_call_method_async(S.session, NULL, "org.freedesktop.Notifications", "/org/freedesktop/Notifications",
                             "org.freedesktop.Notifications", method, NULL, NULL, "u", id);
}

static int posted(sd_bus_message *m, void *u, sd_bus_error *e) {
    (void)e;
    uint32_t id = 0;
    Shown *s = u;
    if (sd_bus_message_is_method_error(m, NULL) || sd_bus_message_read(m, "u", &id) < 0) return 0;
    if (s->live) s->notice = id;
    else desktop("CloseNotification", id);   // Gone meanwhile.
    return 0;
}

static const char *text_of(sd_json_variant *body, const char *key) {
    sd_json_variant *v = sd_json_variant_by_key(body, key);
    const char *text = v ? sd_json_variant_string(v) : NULL;
    return text ? text : "";
}

static bool yes(sd_json_variant *body, const char *key, bool otherwise) {   // Older apps write "true" as a word.
    sd_json_variant *v = sd_json_variant_by_key(body, key);
    if (!v) return otherwise;
    const char *word = sd_json_variant_string(v);
    return word ? !strcmp(word, "true") : sd_json_variant_boolean(v) > 0;
}

static uint64_t mix(uint64_t h, const char *text) { for (; *text; text++) h = (h ^ (uint8_t)*text) * 1099511628211ull; return h * 31; }

static void notice(sd_json_variant *body) {
    const char *id = text_of(body, "id"), *app = text_of(body, "appName"), *title = text_of(body, "title"), *text = text_of(body, "text");
    Shown *s = *id ? find(id) : NULL;
    if (!*id || strlen(id) > 1000) return;
    if (yes(body, "isCancel", false)) {
        if (!s) return;
        s->live = false;
        if (s->notice) desktop("CloseNotification", s->notice);
        return;
    }
    // From before we came, or a thing that just stays there, like a song or a route.
    if (yes(body, "silent", false) || !yes(body, "isClearable", true)) return;
    if (!*title && !*text) text = text_of(body, "ticker");
    uint64_t what = mix(mix(14695981039346656037ull, title), text);
    if ((!*title && !*text) || (s && s->what == what)) return;
    uint32_t replaces = s ? s->notice : 0;
    if (!s) {
        s = &S.shown[S.next++ % SHOWN];
        free(s->id);
        s->id = strdup(id);
        if (!s->id) { s->live = false; return; }
    }
    s->notice = replaces; s->what = what; s->live = true;
    const char *top = *title ? title : app;
    char *under = escape(text), *head = strndup(top, cut(top, 200));
    if (under && head) {
        for (char *c = head; *c; c++) if ((uint8_t)*c < 0x20) *c = ' ';
        sd_bus_call_method_async(S.session, NULL, "org.freedesktop.Notifications", "/org/freedesktop/Notifications",
                                 "org.freedesktop.Notifications", "Notify", posted, s, "susssasa{sv}i", *app ? app : "Phone", replaces,
                                 "phone", *head ? head : "Phone", under, 0, 2, "urgency", "y", 1, "x-bros-from-phone", "b", 1, -1);
    }
    free(under); free(head);
}

// ---- Talking ----
static void look_for(uint32_t events) { if (S.io) sd_event_source_set_io_events(S.io, events); }

static void flush(void) {
    while (S.line && S.sent < S.owed) {
        ERR_clear_error();
        int n = SSL_write(S.line, S.out + S.sent, (int)(S.owed - S.sent));
        if (n <= 0) {
            int why = SSL_get_error(S.line, n);
            if (why == SSL_ERROR_WANT_WRITE) look_for(EPOLLIN | EPOLLOUT);
            else if (why != SSL_ERROR_WANT_READ) away(5 * SECOND);
            return;
        }
        S.sent += (size_t)n;
    }
    S.owed = S.sent = 0;
    look_for(EPOLLIN);
}

static void owe(const char *text, size_t size) {
    if (S.owed + size > LONGEST) return;
    char *more = realloc(S.out, S.owed + size);
    if (!more) return;
    S.out = more;
    memcpy(S.out + S.owed, text, size);
    S.owed += size;
}

// One packet: {"id": now, "type": ..., "body": {...}} and a line end. Eats the body.
static void say(const char *type, sd_json_variant *body) {
    sd_json_variant *packet = NULL;
    char *text = NULL;
    if (body && sd_json_buildo(&packet, SD_JSON_BUILD_PAIR("id", SD_JSON_BUILD_INTEGER((int64_t)time(NULL) * 1000)),
                               SD_JSON_BUILD_PAIR("type", SD_JSON_BUILD_STRING(type)), SD_JSON_BUILD_PAIR("body", SD_JSON_BUILD_VARIANT(body))) >= 0
        && sd_json_variant_format(packet, SD_JSON_FORMAT_NEWLINE, &text) >= 0) {
        owe(text, strlen(text));
        if (S.line) flush();
    }
    free(text);
    sd_json_variant_unref(packet);
    sd_json_variant_unref(body);
}

static void introduce(void) {
    sd_json_variant *who = NULL;
    sd_json_buildo(&who, SD_JSON_BUILD_PAIR("deviceId", SD_JSON_BUILD_STRING(S.us)), SD_JSON_BUILD_PAIR("deviceName", SD_JSON_BUILD_STRING(S.name)),
                   SD_JSON_BUILD_PAIR("deviceType", SD_JSON_BUILD_STRING("desktop")), SD_JSON_BUILD_PAIR("protocolVersion", SD_JSON_BUILD_INTEGER(NEWEST)),
                   SD_JSON_BUILD_PAIR("incomingCapabilities", SD_JSON_BUILD_ARRAY(SD_JSON_BUILD_STRING(NOTICE))),
                   SD_JSON_BUILD_PAIR("outgoingCapabilities", SD_JSON_BUILD_ARRAY(SD_JSON_BUILD_STRING(ANSWER))));
    say("kdeconnect.identity", who);
}

// The eight letters both screens show, so you know it's your phone and your PC.
static void code(char into[10]) {
    uint8_t *a = NULL, *b = NULL, sum[32];
    int na = i2d_X509_PUBKEY(X509_get_X509_PUBKEY(S.ours), &a), nb = i2d_X509_PUBKEY(X509_get_X509_PUBKEY(S.theirs), &b);
    char when[24] = "";
    if (S.newer) snprintf(when, sizeof when, "%lld", (long long)S.asked);
    into[0] = 0;
    if (na > 0 && nb > 0) {
        int order = memcmp(a, b, (size_t)(na < nb ? na : nb));
        bool first = order ? order > 0 : na >= nb;   // The larger key goes first.
        EVP_MD_CTX *sha = EVP_MD_CTX_new();
        if (sha && EVP_DigestInit_ex(sha, EVP_sha256(), NULL) && EVP_DigestUpdate(sha, first ? a : b, (size_t)(first ? na : nb))
            && EVP_DigestUpdate(sha, first ? b : a, (size_t)(first ? nb : na)) && EVP_DigestUpdate(sha, when, strlen(when))
            && EVP_DigestFinal_ex(sha, sum, NULL))
            snprintf(into, 10, "%02X%02X %02X%02X", sum[0], sum[1], sum[2], sum[3]);
        EVP_MD_CTX_free(sha);
    }
    OPENSSL_free(a); OPENSSL_free(b);
}

static void say_pair(bool yes) {
    sd_json_variant *body = NULL;
    if (yes && S.newer && S.step == ASKING) sd_json_buildo(&body, SD_JSON_BUILD_PAIR("pair", SD_JSON_BUILD_BOOLEAN(true)), SD_JSON_BUILD_PAIR("timestamp", SD_JSON_BUILD_INTEGER(S.asked)));
    else sd_json_buildo(&body, SD_JSON_BUILD_PAIR("pair", SD_JSON_BUILD_BOOLEAN(yes)));
    say("kdeconnect.pair", body);
}

static void tell_letters(void) {
    char status[32];
    snprintf(status, sizeof status, "%s %s", S.pc_yes ? "matched" : S.phone_yes ? "accepted" : "asking", S.letters);
    tell(status);
}

static void ask_to_pair(void) {
    S.step = ASKING;
    S.asked = time(NULL);
    code(S.letters);
    drop("answer");
    sd_event_add_inotify(S.event, &S.answer, S.folder, IN_MOVED_TO, answered, NULL);
    tell_letters();
    alarm_in(35 * SECOND);
    say_pair(true);
}

static void here(void) {
    S.step = HERE;
    S.tries = 0;
    char at[INET_ADDRSTRLEN], text[40], was[64] = "";
    inet_ntop(AF_INET, &S.phone.sin_addr, at, sizeof at);
    snprintf(text, sizeof text, ntohs(S.phone.sin_port) == PORT ? "%s" : "%s:%u", at, ntohs(S.phone.sin_port));
    load("address", was, sizeof was);
    if (strcmp(was, text)) save("address", text);
    sd_event_source_set_enabled(S.clock, SD_EVENT_OFF);
    malloc_trim(0);   // The handshake is over, and this may stay for days.
    tell(S.flowing ? "flowing" : "on");
}

// The phone's key is trusted once both have said yes: the phone, and the person at this PC who saw the same letters on both.
static void one_more_yes(void) {
    if (!S.phone_yes || !S.pc_yes) { tell_letters(); return; }
    char hex[65];
    for (int i = 0; i < 32; i++) snprintf(hex + 2 * i, 3, "%02x", S.print[i]);
    save("print", hex);
    save("on", "");    // Used up at the start. From here on it also means "at every sign-in".
    S.answer = sd_event_source_disable_unref(S.answer);
    S.paired = true;
    here();
}

static void nobody(const char *why) { tell(why); sd_event_exit(S.event, 0); }   // Not paired. The phone hears it at the end of main().

static int answered(sd_event_source *src, const struct inotify_event *e, void *u) {
    (void)src; (void)u;
    char word[16];
    if (S.step != ASKING || !e->len || strcmp(e->name, "answer") || !load("answer", word, sizeof word)) return 0;
    drop("answer");
    if (!strcmp(word, "no")) nobody("different");
    else if (S.letters[0] && !strcmp(word, S.letters)) { S.pc_yes = true; one_more_yes(); }
    return 0;
}

static void refused(void) {   // Said no, or unpaired us. Asking again is the person's to do.
    drop("on");
    drop("print");
    S.paired = false;
    tell("refused");
    hang_up();       // Nothing it says after this counts.
    sd_event_exit(S.event, 0);
}

static void packet(char *text) {
    sd_json_variant *all = NULL;
    if (sd_json_parse(text, SD_JSON_PARSE_MUST_BE_OBJECT, &all, NULL, NULL) < 0) return;
    const char *type = text_of(all, "type");
    sd_json_variant *body = sd_json_variant_by_key(all, "body");
    if (!body) goto out;
    if (!strcmp(type, "kdeconnect.identity")) {
        if (S.step == MEETING) { S.newer = true; meet(); }
    } else if (!strcmp(type, "kdeconnect.pair")) {
        if (!yes(body, "pair", false)) {
            if (S.step == MEETING && S.paired) meet();   // Whose word is it? Only the key says. A stranger is gone after this.
            if (S.step == HERE || S.step == ASKING) refused();
        } else if (S.step == ASKING) {
            if (!S.phone_yes) alarm_in(120 * SECOND);   // Time to look at both.
            S.phone_yes = true;
            one_more_yes();
        } else if (S.step == HERE) say_pair(true);   // It lost us and asks again. Same key, so the answer is still yes.
    } else if (S.step == HERE && !strcmp(type, NOTICE)) {
        if (!S.flowing) { S.flowing = true; tell("flowing"); }   // So the app was allowed to read them.
        notice(body);
    }
out:
    sd_json_variant_unref(all);
}

// ---- One connection ----
static void hang_up(void) {
    S.io = sd_event_source_disable_unref(S.io);
    S.answer = sd_event_source_disable_unref(S.answer);
    SSL_free(S.line);
    X509_free(S.theirs);
    if (S.socket >= 0) close(S.socket);
    free(S.in); free(S.out);
    S.line = NULL; S.theirs = NULL; S.in = S.out = NULL;
    S.socket = -1;
    S.have = S.room = S.owed = S.sent = 0;
    S.newer = S.phone_yes = S.pc_yes = false;
    S.step = AWAY;
}

static void away(uint64_t again) {
    if (S.step == HERE || (S.paired && S.step != AWAY)) tell("waiting");
    hang_up();
    alarm_in(again);
}

static int anybody(int good, X509_STORE_CTX *c) { (void)good; (void)c; return 1; }   // Their key vouches for itself: see meet().

static void meet(void) {
    char known[80];
    if (load("print", known, sizeof known)) {
        char hex[65];
        for (int i = 0; i < 32; i++) snprintf(hex + 2 * i, 3, "%02x", S.print[i]);
        if (strcmp(known, hex)) { away(180 * SECOND); return; }   // Somebody else lives at that address now.
        here();
    } else if (S.paired) sd_event_exit(S.event, 0);   // Forgotten while we ran. Whoever this is, nobody clicked.
    else ask_to_pair();
}

static void shake(void) {
    ERR_clear_error();
    int r = SSL_accept(S.line);   // Whoever opened the connection plays the TLS server here.
    if (r != 1) {
        int why = SSL_get_error(S.line, r);
        if (why == SSL_ERROR_WANT_READ) look_for(EPOLLIN);
        else if (why == SSL_ERROR_WANT_WRITE) look_for(EPOLLIN | EPOLLOUT);
        else away(S.paired ? 60 * SECOND : 4 * SECOND);
        return;
    }
    unsigned size = 32;
    S.theirs = SSL_get1_peer_certificate(S.line);
    if (!S.theirs || !X509_digest(S.theirs, EVP_sha256(), S.print, &size)) { away(60 * SECOND); return; }
    S.step = MEETING;
    alarm_in(3 * SECOND);     // A newer app introduces itself again in here. An older one says nothing.
    introduce();
}

static int spoke(sd_event_source *src, int fd, uint32_t events, void *u) {
    (void)src; (void)u;
    if (S.step == KNOCKING) {
        int wrong = 0;
        socklen_t size = sizeof wrong;
        getsockopt(fd, SOL_SOCKET, SO_ERROR, &wrong, &size);
        if (wrong || events & (EPOLLERR | EPOLLHUP)) {
            if (!S.paired) tell(wrong == ECONNREFUSED ? "noapp" : "looking");
            away(S.paired ? 180 * SECOND : 3 * SECOND);
            return 0;
        }
        // Who we are goes first, in the clear, the way every KDE Connect does it: a name, a number and what we take.
        introduce();
        ssize_t n = send(fd, S.out, S.owed, MSG_NOSIGNAL);
        bool all = n == (ssize_t)S.owed;
        S.owed = S.sent = 0;
        if (!all || !(S.line = SSL_new(S.tls)) || !SSL_set_fd(S.line, fd)) { away(60 * SECOND); return 0; }
        S.step = SHAKING;
        alarm_in(10 * SECOND);
    }
    if (S.step == SHAKING) { shake(); return 0; }
    if (events & EPOLLOUT) flush();
    while (S.line) {
        if (S.room - S.have < 4096) {
            char *more = S.room >= LONGEST ? NULL : realloc(S.in, S.room + 8192);
            if (!more) { away(60 * SECOND); return 0; }
            S.in = more;
            S.room += 8192;
        }
        ERR_clear_error();
        int n = SSL_read(S.line, S.in + S.have, (int)(S.room - S.have - 1));
        if (n <= 0) {
            int why = SSL_get_error(S.line, n);
            if (why != SSL_ERROR_WANT_READ && why != SSL_ERROR_WANT_WRITE) away(S.paired ? 20 * SECOND : 3 * SECOND);
            break;
        }
        S.have += (size_t)n;
        S.in[S.have] = 0;
        char *start = S.in, *end;
        while (S.line && (end = memchr(start, '\n', S.have - (size_t)(start - S.in)))) {
            *end = 0;
            if (end > start) packet(start);
            start = end + 1;
        }
        if (!S.line) return 0;
        S.have -= (size_t)(start - S.in);
        memmove(S.in, start, S.have);
    }
    if (S.line && !S.have && S.room > 8192) { free(S.in); S.in = NULL; S.room = 0; }
    return 0;
}

// The PC's own address on the phone's network. Anywhere else, that number belongs to a stranger.
static bool same_network(struct in_addr *ours) {
    struct ifaddrs *all = NULL;
    bool found = false;
    if (getifaddrs(&all) < 0) return false;
    for (struct ifaddrs *i = all; i && !found; i = i->ifa_next) {
        if (!i->ifa_addr || !i->ifa_netmask || i->ifa_addr->sa_family != AF_INET) continue;
        struct in_addr a = ((struct sockaddr_in *)(void *)i->ifa_addr)->sin_addr, m = ((struct sockaddr_in *)(void *)i->ifa_netmask)->sin_addr;
        if (m.s_addr != 0xffffffff && (a.s_addr & m.s_addr) == (S.phone.sin_addr.s_addr & m.s_addr)) { *ours = a; found = true; }
    }
    freeifaddrs(all);
    return found;
}

static void knock(void) {
    struct in_addr ours;
    if (S.step != AWAY) return;
    if (!same_network(&ours)) {   // A new network wakes us, and so does the phone's hello.
        if (S.paired) sd_event_source_set_enabled(S.clock, SD_EVENT_OFF);
        else alarm_in(30 * SECOND);
        return;
    }
    S.socket = socket(AF_INET, SOCK_STREAM | SOCK_NONBLOCK | SOCK_CLOEXEC, 0);
    if (S.socket < 0) { alarm_in(60 * SECOND); return; }
    // A phone that left without a word is noticed within six minutes. The radio on both sides sleeps in between.
    setsockopt(S.socket, SOL_SOCKET, SO_KEEPALIVE, &(int){ 1 }, sizeof(int));
    setsockopt(S.socket, IPPROTO_TCP, TCP_KEEPIDLE, &(int){ QUIET }, sizeof(int));
    setsockopt(S.socket, IPPROTO_TCP, TCP_KEEPINTVL, &(int){ 15 }, sizeof(int));
    setsockopt(S.socket, IPPROTO_TCP, TCP_KEEPCNT, &(int){ 4 }, sizeof(int));
    if (connect(S.socket, (struct sockaddr *)&S.phone, sizeof S.phone) < 0 && errno != EINPROGRESS) { away(60 * SECOND); return; }
    S.step = KNOCKING;
    sd_event_add_io(S.event, &S.io, S.socket, EPOLLIN | EPOLLOUT, spoke, NULL);
    alarm_in(6 * SECOND);
}

// ---- Hearing the phone come home ----
static void call_out(void) {   // "Is there a KDE Connect here?", the way printers are found.
    static const char question[] = "\0\0\0\0\0\1\0\0\0\0\0\0\x0b_kdeconnect\x04_udp\x05local\0\0\x0c\0\1";
    struct sockaddr_in all = { .sin_family = AF_INET, .sin_port = htons(5353), .sin_addr.s_addr = htonl(0xe00000fb) };
    struct in_addr ours;
    if (S.ear < 0) return;
    if (!same_network(&ours)) {   // A network it wasn't on before. The PC's own way out is the one to call on.
        struct sockaddr_in me = { 0 };
        socklen_t size = sizeof me;
        int way = socket(AF_INET, SOCK_DGRAM | SOCK_CLOEXEC, 0);
        bool good = way >= 0 && connect(way, (struct sockaddr *)&all, sizeof all) == 0 && getsockname(way, (struct sockaddr *)&me, &size) == 0;
        if (way >= 0) close(way);
        if (!good) return;
        ours = me.sin_addr;
    }
    struct ip_mreq group = { .imr_multiaddr = all.sin_addr, .imr_interface = ours };
    setsockopt(S.ear, IPPROTO_IP, IP_ADD_MEMBERSHIP, &group, sizeof group);   // Already in is fine.
    setsockopt(S.ear, IPPROTO_IP, IP_MULTICAST_IF, &ours, sizeof ours);
    sendto(S.ear, question, sizeof question - 1, MSG_NOSIGNAL, (struct sockaddr *)&all, sizeof all);
}

static int heard(sd_event_source *src, int fd, uint32_t events, void *u) {
    (void)src; (void)events; (void)u;
    char text[2048];
    struct sockaddr_in from = { 0 };
    socklen_t size = sizeof from;
    ssize_t n = recvfrom(fd, text, sizeof text, MSG_DONTWAIT, (struct sockaddr *)&from, &size);
    if (n < 12 || !(text[2] & 0x80) || !memmem(text, (size_t)n, "\x0b_kdeconnect", 12) || !S.paired) return 0;
    if (S.step == HERE && from.sin_addr.s_addr == S.phone.sin_addr.s_addr) {   // Back already? Then our line may be dead. Ask it now.
        setsockopt(S.socket, IPPROTO_TCP, TCP_KEEPIDLE, &(int){ 1 }, sizeof(int));
        alarm_in(4 * SECOND);
    }
    if (S.step != AWAY) return 0;
    // Its key decides whether it's really the one. This only says where to knock.
    S.phone.sin_addr = from.sin_addr;
    S.phone.sin_port = htons(PORT);
    knock();
    return 0;
}

static void open_ear(void) {
    S.ear = socket(AF_INET, SOCK_DGRAM | SOCK_NONBLOCK | SOCK_CLOEXEC, 0);
    struct sockaddr_in here_ = { .sin_family = AF_INET, .sin_port = htons(5353), .sin_addr.s_addr = htonl(0xe00000fb) };
    if (S.ear < 0) return;
    // Only answers wake us. Everybody's questions stay in the kernel: the first bit of the third byte, after UDP's own eight.
    struct sock_filter answers[] = { { 0x30, 0, 0, 10 }, { 0x45, 0, 1, 0x80 }, { 0x06, 0, 0, 2048 }, { 0x06, 0, 0, 0 } };
    setsockopt(S.ear, SOL_SOCKET, SO_ATTACH_FILTER, &(struct sock_fprog){ 4, answers }, sizeof(struct sock_fprog));
    setsockopt(S.ear, SOL_SOCKET, SO_REUSEADDR, &(int){ 1 }, sizeof(int));
    setsockopt(S.ear, IPPROTO_IP, IP_MULTICAST_LOOP, &(int){ 0 }, sizeof(int));
    if (bind(S.ear, (struct sockaddr *)&here_, sizeof here_) < 0 || sd_event_add_io(S.event, &S.ear_io, S.ear, EPOLLIN, heard, NULL) < 0) {
        close(S.ear);
        S.ear = -1;
    }
}

static int moved(sd_event_source *src, int fd, uint32_t events, void *u) {   // The PC joined or left a network.
    (void)src; (void)events; (void)u;
    char drop[4096];
    while (recv(fd, drop, sizeof drop, MSG_DONTWAIT) > 0);
    if (S.step != AWAY) {
        struct in_addr ours;
        if (same_network(&ours)) return 0;
        away(2 * SECOND);
    }
    S.tries = 0;
    alarm_in(2 * SECOND);
    return 0;
}

static int rang(sd_event_source *src, uint64_t t, void *u) {
    (void)src; (void)t; (void)u;
    switch (S.step) {
    case AWAY:
        if (!S.paired && now() - S.began > 600 * SECOND) { tell("tired"); sd_event_exit(S.event, 0); break; }
        if (S.paired) call_out();
        knock();
        break;
    case HERE: setsockopt(S.socket, IPPROTO_TCP, TCP_KEEPIDLE, &(int){ QUIET }, sizeof(int)); break;
    case MEETING: meet(); break;                        // An older app: it said nothing in time.
    case ASKING: nobody("tired"); break;                // One of them never said yes. The window can ask again.
    default:
        if (!S.paired) tell("looking");
        away(S.paired ? 180 * SECOND : 3 * SECOND);
    }
    return 0;
}

static int closed(sd_bus_message *m, void *u, sd_bus_error *e) {
    (void)u; (void)e;
    uint32_t id, reason;
    if (sd_bus_message_read(m, "uu", &id, &reason) < 0) return 0;
    for (unsigned i = 0; i < SHOWN; i++) {
        Shown *s = &S.shown[i];
        if (!s->live || !id || s->notice != id) continue;
        if (reason == 1) return 0;   // It timed out here and still waits on the phone.
        s->live = false;
        if (reason == 2 && S.step == HERE) {   // You cleared it here, so it's cleared there.
            sd_json_variant *body = NULL;
            sd_json_buildo(&body, SD_JSON_BUILD_PAIR("cancel", SD_JSON_BUILD_STRING(s->id)));
            say(ANSWER, body);
        }
        return 0;
    }
    return 0;
}

static bool open_key(void) {
    char path[480];
    snprintf(path, sizeof path, "%s/key.pem", S.folder);
    S.tls = SSL_CTX_new(TLS_server_method());
    if (!S.tls || !SSL_CTX_use_certificate_file(S.tls, path, SSL_FILETYPE_PEM) || !SSL_CTX_use_PrivateKey_file(S.tls, path, SSL_FILETYPE_PEM)) return false;
    SSL_CTX_set_min_proto_version(S.tls, TLS1_2_VERSION);
    SSL_CTX_set_verify(S.tls, SSL_VERIFY_PEER | SSL_VERIFY_FAIL_IF_NO_PEER_CERT, anybody);
    SSL_CTX_set_session_cache_mode(S.tls, SSL_SESS_CACHE_OFF);
    SSL_CTX_set_options(S.tls, SSL_OP_NO_TICKET | SSL_OP_NO_RENEGOTIATION);
    SSL_CTX_set_num_tickets(S.tls, 0);
    SSL_CTX_set_mode(S.tls, SSL_MODE_ENABLE_PARTIAL_WRITE | SSL_MODE_ACCEPT_MOVING_WRITE_BUFFER | SSL_MODE_RELEASE_BUFFERS);
    S.ours = SSL_CTX_get0_certificate(S.tls);
    const X509_NAME *who = S.ours ? X509_get_subject_name(S.ours) : NULL;
    int at = who ? X509_NAME_get_index_by_NID(who, NID_commonName, -1) : -1;
    unsigned char *us = NULL;
    int size = at >= 0 ? ASN1_STRING_to_UTF8(&us, X509_NAME_ENTRY_get_data(X509_NAME_get_entry(who, at))) : 0;
    bool good = size >= 32 && size < (int)sizeof S.us;
    if (good) memcpy(S.us, us, (size_t)size);
    OPENSSL_free(us);
    return good;
}

static void own_name(void) {   // The app takes no more than 32 letters, and none of these.
    char full[65] = "";
    gethostname(full, sizeof full - 1);
    size_t n = 0;
    for (const char *c = full; *c && n < 32; c++) if (!strchr("\"',;:.!?()[]<>", *c)) S.name[n++] = *c;
    if (!n) strcpy(S.name, "BrOS");
}

int main(void) {
    int r = 0, news = -1;
    char known[80];
    const char *state = getenv("HYPRBRO_STATE"), *home = getenv("HOME");
    S.socket = S.ear = -1;
    if (state) snprintf(S.folder, sizeof S.folder, "%s/phone/android", state);
    else snprintf(S.folder, sizeof S.folder, "%s/.local/state/hyprbro/phone/android", home ? home : "");
    signal(SIGPIPE, SIG_IGN);
    OPENSSL_init_ssl(OPENSSL_INIT_NO_LOAD_CONFIG | OPENSSL_INIT_NO_LOAD_SSL_STRINGS | OPENSSL_INIT_NO_LOAD_CRYPTO_STRINGS, NULL);
    own_name();
    if (!open_key() || !read_address()) { fputs("bros-phone-android: no phone was chosen yet\n", stderr); return 0; }
    S.paired = load("print", known, sizeof known);
    // Nobody is asked to pair without a click in Phone. The click left a word in "on", and it's good for one try: a no, silence, a
    // crash or a restart, and the next try takes another click. An empty "on" only says to start at sign-in.
    bool click = load("on", known, sizeof known);
    if (!S.paired && (!drop("on") || !click)) return 0;
    if ((r = sd_event_default(&S.event)) < 0 || (r = sd_bus_open_user(&S.session)) < 0) goto out;
    sd_event_set_signal_exit(S.event, true);
    sd_bus_attach_event(S.session, S.event, 0);
    sd_event_add_time(S.event, &S.clock, CLOCK_BOOTTIME, 0, 15 * SECOND, rang, NULL);
    sd_event_source_set_enabled(S.clock, SD_EVENT_OFF);
    news = socket(AF_NETLINK, SOCK_RAW | SOCK_NONBLOCK | SOCK_CLOEXEC, NETLINK_ROUTE);
    if (news >= 0 && bind(news, (struct sockaddr *)&(struct sockaddr_nl){ .nl_family = AF_NETLINK, .nl_groups = RTMGRP_IPV4_IFADDR }, sizeof(struct sockaddr_nl)) == 0)
        sd_event_add_io(S.event, NULL, news, EPOLLIN, moved, NULL);
    open_ear();
    sd_bus_match_signal(S.session, NULL, "org.freedesktop.Notifications", "/org/freedesktop/Notifications",
                        "org.freedesktop.Notifications", "NotificationClosed", closed, NULL);
    sd_event_now(S.event, CLOCK_BOOTTIME, &S.began);
    tell(S.paired ? "waiting" : "looking");
    sd_notify(0, "READY=1");
    if (S.paired) call_out();
    knock();
    r = sd_event_loop(S.event);
out:
    if (r < 0) fprintf(stderr, "bros-phone-android: %s\n", strerror(-r));
    if (S.step == ASKING) say_pair(false);   // The phone may think we're paired already.
    hang_up();
    sd_bus_flush_close_unref(S.session);
    return r < 0;
}
