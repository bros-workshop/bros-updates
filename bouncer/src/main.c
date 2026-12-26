// main.c - `bouncer <mode>` dispatch + doctor.
// SPDX-License-Identifier: MIT
#include "bouncer.h"
#include "toml.h"
#include "locker.h"
#include <json-c/json.h>
#include <sys/stat.h>

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <fcntl.h>
#include <unistd.h>

static void usage(void) {
    fprintf(stderr,
            "bouncer %s - HyprBro lock screen\n"
            "usage:\n"
            "  bouncer lock [--no-anim] [--style crt|glass|plain] [--plain] [-d|--daemonize] [--suspend] [--sleep]\n"
            "                       lock now (refuses to double-lock: exit 3)\n"
            "  bouncer status       print locked/locking/unlocking (exit 1 when not locked by bouncer)\n"
            "  bouncer ctl CMD      to a running lock: send <full-send|chill|locked-in>, calm (stop effects), ping\n"
            "  bouncer watch        logind watcher: lock on `loginctl lock-session` and before sleep\n"
            "  bouncer doctor       one status line (exit 0 ok, 1 degraded, 2 broken)\n"
            "  bouncer render-test --out DIR [...]   offscreen frames of every animation (no compositor needed)\n"
            "  bouncer greeter-kit --out DIR [--size WxH[@SCALE]]...   the lock screen's parts for Drop In's greeter (KIT.md)\n"
            "exit codes: 0 unlocked, 1 could not lock, 3 already locked, 4 locker kept crashing (session stays locked)\n",
            BOUNCER_VERSION);
}

// `bouncer config [--template | --init | --check [FILE]]`: the effective options and every problem found.
static int config_main(int argc, char **argv) {
    const char *mode = argc > 2 ? argv[2] : "";
    if (!strcmp(mode, "--lock-password")) {
        if (argc == 3) puts(swipe_enabled() ? "off" : "on");
        else if (argc != 4 || (strcmp(argv[3], "on") && strcmp(argv[3], "off"))) return EXIT_USAGE;
        else if (!set_swipe(!strcmp(argv[3], "off"))) {
            fprintf(stderr, "Couldn’t save the lock choice. Check permissions on your BrOS settings and try again.\n");
            return 1;
        } else puts(!strcmp(argv[3], "on") ? "Your next lock will ask for your password."
                                            : "Anyone can slide to unlock your laptop.");
        return 0;
    }
    if (!strcmp(mode, "--check-scene") && argc == 4) return config_check_scene(argv[3]);
    if (!strcmp(mode, "--scene-facts")) {
        struct config c;
        config_defaults(&c);
        config_load(&c);
        json_object *object = json_object_new_object();
        json_object_object_add(object, "background", json_object_new_string(config_background(&c)));
        json_object_object_add(object, "scene_notice", json_object_new_string(config_scene_notice(&c)));
        puts(json_object_to_json_string_ext(object, JSON_C_TO_STRING_PLAIN));
        json_object_put(object);
        return 0;
    }
    if (!strcmp(mode, "--template")) {
        fputs(config_template(), stdout);
        return 0;
    }
    if (!strcmp(mode, "--init")) {
        const char *p = config_user_path();
        if (access(p, F_OK) == 0) {
            fprintf(stderr, "%s exists already - not touching it (bouncer config --template prints a fresh one)\n", p);
            return 1;
        }
        char dir[PATH_MAX];
        snprintf(dir, sizeof dir, "%s", p);
        char *slash = strrchr(dir, '/');
        if (slash) {
            *slash = 0;
            mkdir(dir, 0755);
        }
        int fd = open(p, O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0644);
        if (fd < 0 || !write_full(fd, config_template(), strlen(config_template()))) {
            fprintf(stderr, "cannot write %s\n", p);
            if (fd >= 0) close(fd);
            return 1;
        }
        close(fd);
        printf("wrote %s (everything commented out: uncomment what you want; `bro lock preview` shows it live)\n", p);
        return 0;
    }
    if (!strcmp(mode, "--validate") && argc > 4) {
        // `bro lock set KEY VALUE`: is it a real option with a good value? Prints the deck's name for the key.
        const char *canon = config_canonical_key(argv[3]);
        const char *dn = canon ? config_deck_name(canon) : NULL;
        struct config c;
        config_defaults(&c);
        memset(&config_problems, 0, sizeof config_problems);
        bool ok = canon && dn && config_apply_cli(&c, argv[3], argv[4]);
        if (!ok) {
            if (!canon || !dn) fprintf(stderr, "bouncer: no option \"%s\" (bro lock config --template lists them)\n", argv[3]);
            for (int i = 0; i < config_problems.n; i++) fprintf(stderr, "bouncer: %s\n", config_problems.msg[i]);
            return 2;
        }
        printf("%s\n", dn);
        return 0;
    }
    if (!strcmp(mode, "--deck-name") && argc > 3) {
        const char *canon = config_canonical_key(argv[3]);
        const char *dn = canon ? config_deck_name(canon) : NULL;
        if (!dn) {
            fprintf(stderr, "bouncer: no option \"%s\"\n", argv[3]);
            return 2;
        }
        printf("%s\n", dn);
        return 0;
    }
    if (!strcmp(mode, "--get") && argc > 3) {
        // the value in effect for one option (as TOML), e.g. `bouncer config --get crt` -> "medium"
        const char *canon = config_canonical_key(argv[3]);
        if (!canon) {
            fprintf(stderr, "bouncer: no option \"%s\"\n", argv[3]);
            return 2;
        }
        char want[128];
        snprintf(want, sizeof want, "%s", canon);
        struct config c;
        config_defaults(&c);
        config_load(&c);
        char *buf = NULL;
        size_t len = 0;
        FILE *mf = open_memstream(&buf, &len);
        if (!mf) return 1;
        config_dump(&c, mf);
        fclose(mf);
        struct tdoc d;
        int rc = 2;
        if (toml_parse(buf, len, &d)) {
            if (!strcmp(want, "colors") || !strcmp(want, "text")) {
                const char *prefix = !strcmp(want, "colors") ? "colors." : "text.";
                size_t n = strlen(prefix);
                json_object *object = json_object_new_object();
                for (int i = 0; i < d.n; i++) {
                    if (strncmp(d.kv[i].key, prefix, n)) continue;
                    const char *member = d.kv[i].key + n;
                    if (!strcmp(want, "text")) {
                        bool line = false;
                        for (int k = 0; k < TX_COUNT; k++) line |= !strcmp(member, TEXT_KEYS[k]);
                        if (!line) continue;
                    }
                    const struct tval *v = &d.kv[i].v;
                    json_object *value = NULL;
                    if (v->t == TV_STR) value = json_object_new_string(v->s);
                    else if (v->t == TV_ARR) {
                        value = json_object_new_array();
                        for (int k = 0; k < v->n; k++)
                            json_object_array_add(value, json_object_new_string(v->arr[k].s));
                    }
                    if (value) json_object_object_add(object, member, value);
                }
                puts(json_object_to_json_string_ext(object, JSON_C_TO_STRING_PLAIN));
                json_object_put(object);
                rc = 0;
            }
            for (int i = 0; i < d.n; i++) {
                if (strcmp(d.kv[i].key, want)) continue;
                const struct tval *v = &d.kv[i].v;
                if (v->t == TV_STR) printf("%s\n", v->s);
                else if (v->t == TV_BOOL) printf("%s\n", v->b ? "true" : "false");
                else if (v->t == TV_INT) printf("%lld\n", (long long)v->d);
                else if (v->t == TV_FLOAT) printf("%g\n", v->d);
                else printf("(list)\n");
                rc = 0;
            }
            toml_free(&d);
        }
        free(buf);
        if (rc) fprintf(stderr, "bouncer: %s has no single value to show\n", want);
        return rc;
    }
    if (!strcmp(mode, "--check") && argc > 3) setenv("BOUNCER_CONFIG", argv[3], 1);
    struct config c;
    config_defaults(&c);
    config_load(&c);
    ui_fonts_init();
    ui_check_fonts(&c);
    bool check = !strcmp(mode, "--check");
    if (config_problems.n) {
        fprintf(check ? stdout : stderr, "%d problem%s (these values were skipped; the lock screen uses the others):\n", config_problems.n,
                config_problems.n == 1 ? "" : "s");
        for (int i = 0; i < config_problems.n; i++) fprintf(check ? stdout : stderr, "  %s\n", config_problems.msg[i]);
    } else if (check) printf("ok: %s\n", config_problems.file_read ? config_problems.file : "no bouncer.toml (defaults + deck)");
    if (check) return config_problems.n ? 1 : 0;
    printf("# %s: %s\n", config_problems.file, config_problems.file_read ? "read" : "not present (bouncer config --init writes a template)");
    config_dump(&c, stdout);
    return config_problems.n ? 1 : 0;
}

int doctor_main(int argc, char **argv) {
    struct config cc;
    config_defaults(&cc);
    config_load(&cc);
    char svc[64];
    const char *pam = pam_service_resolve(cc.pam_service, svc, sizeof svc);
    int status = 0;
    char line[512];
    int n = snprintf(line, sizeof line, "bouncer %s%s", BOUNCER_VERSION, is_test_build() ? " TEST BUILD" : "");
    if (is_test_build()) status = 2;
    if (!pam) {
        n += snprintf(line + n, sizeof line - n, ", NO PAM SERVICE (cannot lock safely)");
        status = 2;
    } else n += snprintf(line + n, sizeof line - n, ", PAM '%s'", pam);
    char p[PATH_MAX];
    snprintf(p, sizeof p, "%s/bouncer-watch.lock", bro_runtime_dir());
    int fd = open(p, O_RDONLY | O_CLOEXEC);
    bool watching = false;
    if (fd >= 0) {
        watching = flock(fd, LOCK_EX | LOCK_NB) < 0;
        close(fd);
    }
    n += snprintf(line + n, sizeof line - n, ", watcher %s", watching ? "up" : "DOWN (no lock before sleep / lock-session)");
    if (!watching && status < 1) status = 1;
    time_t until;
    faillock_status(pam, &until);
    if (until) {
        char remaining[48];
        if (until == -1) snprintf(remaining, sizeof remaining, "administrator reset required");
        else text_expand("{time} remaining", remaining, sizeof remaining, 0, (int)(until - time(NULL)));
        n += snprintf(line + n, sizeof line - n, ", password lockout active (%s)", remaining);
        if (status < 1) status = 1;
    }
    ui_fonts_init();
    ui_check_fonts(&cc);
    if (config_problems.n) {
        n += snprintf(line + n, sizeof line - n, ", config: %d problem%s (bro lock config)", config_problems.n, config_problems.n == 1 ? "" : "s");
        if (status < 1) status = 1;
    }
    // the display `bro lock` would use (on a TTY: the live Hyprland it finds, i.e. what --recover would lock)
    bool found = !getenv("WAYLAND_DISPLAY") && bro_discover_session(true);
    const char *wd = getenv("WAYLAND_DISPLAY");
    n += snprintf(line + n, sizeof line - n, ", display %s%s", wd ? wd : "NONE FOUND", found ? " (found)" : "");
    char reply[64];
    if (ctl_request("status", reply, sizeof reply, 300) == 0) n += snprintf(line + n, sizeof line - n, ", session %s", reply);
    printf("%s\n", line);
    return status;
}

// `bouncer greeter-kit --out DIR [--size WxH[@SCALE]]...`: the plate, clock glyphs and layout Drop In's SDDM theme is
// assembled from (KIT.md). Sizes default to 1920x1080@1. Exit 0 all sizes, 2 some, 1 none.
static int greeter_kit_main(int argc, char **argv) {
    const char *out = NULL;
    int ws[16], hs[16], n = 0;
    float sc[16];
    for (int i = 2; i < argc; i++) {
        if (!strcmp(argv[i], "--out") && i + 1 < argc) out = argv[++i];
        else if (!strcmp(argv[i], "--size") && i + 1 < argc) {
            int w = 0, h = 0;
            float s = 1;
            const char *v = argv[++i];
            if (sscanf(v, "%dx%d@%f", &w, &h, &s) < 2 || w < 320 || h < 240 || w > 8192 || h > 8192 || s < 0.5f || s > 4) {
                fprintf(stderr, "greeter-kit: bad size %s (WxH or WxH@SCALE)\n", v);
                return EXIT_USAGE;
            }
            bool dup = false;
            for (int k = 0; k < n; k++) dup |= ws[k] == w && hs[k] == h && sc[k] == s;
            if (!dup && n < 16) {
                ws[n] = w;
                hs[n] = h;
                sc[n++] = s;
            }
        } else {
            fprintf(stderr, "usage: bouncer greeter-kit --out DIR [--size WxH[@SCALE]]...\n");
            return EXIT_USAGE;
        }
    }
    if (!out) {
        fprintf(stderr, "usage: bouncer greeter-kit --out DIR [--size WxH[@SCALE]]...\n");
        return EXIT_USAGE;
    }
    if (!n) {
        ws[0] = 1920;
        hs[0] = 1080;
        sc[0] = 1;
        n = 1;
    }
    return rendertest_greeter_kit(out, n, ws, hs, sc);
}

int main(int argc, char **argv) {
    const char *cmd = argc > 1 ? argv[1] : "";
    if (!strcmp(cmd, "auth-helper")) return auth_helper_main(argc, argv);
    if (!strcmp(cmd, "image-helper")) return image_helper_main(argc, argv);
    if (!strcmp(cmd, "render-test")) return rendertest_main(argc, argv);
    if (!strcmp(cmd, "doctor")) return doctor_main(argc, argv);
    if (!strcmp(cmd, "config")) return config_main(argc, argv);
    if (!strcmp(cmd, "home-base")) return home_base_main(argc, argv);  // Wi-Fi networks where a swipe unlocks
    if (!strcmp(cmd, "preview")) return preview_main(argc, argv);  // a window; never locks, never checks a password
    if (!strcmp(cmd, "customize")) return customize_main(argc, argv);  // the HyprBro Customize page + thumbnails
    if (!strcmp(cmd, "greeter-kit")) return greeter_kit_main(argc, argv);  // Drop In's greeter reuses the lock screen
#ifdef BOUNCER_TEST_BUILD
    if (!strcmp(cmd, "text-expand") && argc > 4) {  // tests: [text] placeholders ({n} {tries} {time}), into 48 bytes too
        char big[512], small[48];
        text_expand(argv[2], big, sizeof big, atoi(argv[3]), atoi(argv[4]));
        text_expand(argv[2], small, sizeof small, atoi(argv[3]), atoi(argv[4]));
        printf("%s\n%s\n", big, small);
        return 0;
    }
#endif
    if (!strcmp(cmd, "scenes")) {  // the background scenes this binary has: name, kind, title
        for (int i = 0; i < scene_count(); i++) {
            const struct scene_def *d = scene_at(i);
            if (strcmp(d->kind, "test")) printf("%-10s %-8s %s\n", d->name, d->kind, d->title);
        }
        return 0;
    }
    if (!strcmp(cmd, "--version") || !strcmp(cmd, "version")) {
        printf("bouncer %s%s\n", BOUNCER_VERSION, is_test_build() ? " (TEST BUILD)" : "");
        return 0;
    }
    if (!strcmp(cmd, "ctl") && argc > 2) {  // talk to a running locker: send <level> | calm | status | ping
        char req[128] = "", reply[128];
        for (int i = 2; i < argc; i++) {
            if (i > 2) strncat(req, " ", sizeof req - strlen(req) - 1);
            strncat(req, argv[i], sizeof req - strlen(req) - 1);
        }
        if (ctl_request(req, reply, sizeof reply, 800) != 0) {
            fprintf(stderr, "bouncer: no lock is running\n");
            return 1;
        }
        printf("%s\n", reply);
        return 0;
    }
    if (!strcmp(cmd, "status")) {
        char reply[64];
        if (ctl_request("status", reply, sizeof reply, 500) == 0) {
            printf("%s\n", reply);
            return 0;
        }
        if (session_locked()) {
            puts("locked");
            return 0;
        }
        printf("unlocked\n");
        return 1;
    }
    if (!strcmp(cmd, "lock") || !strcmp(cmd, "locker") || !strcmp(cmd, "watch")) {
        if (is_test_build() && !getenv("BOUNCER_TEST_ALLOW")) {
            fprintf(stderr, "bouncer: this is the TEST build (fixed password). It only runs with BOUNCER_TEST_ALLOW=1, inside test/.\n");
            return EXIT_USAGE;
        }
        if (!strcmp(cmd, "lock")) return supervisor_main(argc, argv);
        if (!strcmp(cmd, "locker")) return locker_main(argc, argv);
        return watch_main(argc, argv);
    }
    usage();
    return EXIT_USAGE;
}
