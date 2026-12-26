// main.c - hyprbro-peace: `bro peace` (the menu), `bro peace ACTION` (send-off + action), actions, render.
// SPDX-License-Identifier: MIT
#include "peace.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int usage(void) {
    fprintf(stderr,
            "hyprbro-peace %s - HyprBro Peace Out (power menu + send-off)\n"
            "usage:\n"
            "  hyprbro-peace [menu] [--plain]          the power menu (L lock, S sleep, O log out, R restart, T Soft Reset,\n"
            "                                          P shut down, F firmware, W Windows, B startup menu; Esc stay)\n"
            "  hyprbro-peace ACTION [--force] [--no-anim] [--no-close]\n"
            "                                          shutdown reboot soft logout lock sleep firmware windows bootmenu:\n"
            "                                          close apps (stops if one holds out), send-off, then the action\n"
            "  hyprbro-peace preview --follow          the menu in Studio's page: every pick plays, none of them acts\n"
            "  hyprbro-peace actions                   what this machine offers (JSON)\n"
            "  hyprbro-peace render --out DIR [--size WxH] [--desktop PNG]   offscreen frames\n",
            PEACE_VERSION);
    return 64;
}

static int actions_json(void) {
    struct items I;
    items_init(&I);
    items_detect(&I);
    printf("[");
    for (int k = 0; k < I.n; k++) {
        struct item *it = &I.it[I.order[k]];
        printf("%s{\"id\":\"%s\",\"label\":\"%s\",\"plain\":\"%s\",\"key\":\"%c\",\"can\":\"%s\",\"destructive\":%s", k ? "," : "",
               it->id, it->bro, it->plain, it->key, it->can, it->destructive ? "true" : "false");
        if (it->entry[0]) printf(",\"entry\":\"%s\"", it->entry);
        if (it->warn[0]) {
            printf(",\"warn\":\"");
            for (const char *c = it->warn; *c; c++)
                if (*c == '"' || *c == '\\') printf("\\%c", *c);
                else if ((unsigned char)*c >= 32) putchar(*c);
            printf("\"");
        }
        printf("}");
    }
    printf("]\n");
    return 0;
}

int main(int argc, char **argv) {
    bro_log_init("peace");
    struct peace_opts o = {.hold_s = 0.75, .countdown_s = 1.6, .close_timeout = 4.0, .close_apps = true};
    if (argc == 2 && !strcmp(argv[1], "--check-windows")) {
        o.only_action = "windows";
        o.check_only = true;
        return peace_menu_main(&o);
    }
    if (argc > 1 && !strcmp(argv[1], "preview")) {
        peace_show_only = true;
        if (argc != 3 || strcmp(argv[2], "--follow")) return usage();
        return peace_menu_main(&o);
    }
    const char *cmd = NULL;
    for (int i = 1; i < argc; i++) {
        const char *a = argv[i];
        if (!strcmp(a, "--plain")) o.plain = true;
        else if (!strcmp(a, "--no-anim")) o.no_anim = true;
        else if (!strcmp(a, "--force")) o.force = true;
        else if (!strcmp(a, "--no-close")) o.close_apps = false;
        else if (!strcmp(a, "--help") || !strcmp(a, "-h")) return usage();
        else if (!strcmp(a, "render")) return peace_render_main(argc, argv);
        else if (a[0] != '-' && !cmd) cmd = a;
        else if (!strcmp(a, "do") ) continue;
        else return usage();
    }
    const char *e = getenv("PEACEOUT_CLOSE_TIMEOUT");
    if (e && atof(e) > 0) o.close_timeout = atof(e);
    if (!cmd || !strcmp(cmd, "menu")) return peace_menu_main(&o);
    if (!strcmp(cmd, "do") && argc > 2) cmd = argv[2];
    if (!strcmp(cmd, "actions")) return actions_json();
    if (!strcmp(cmd, "version") || !strcmp(cmd, "--version")) {
        printf("hyprbro-peace %s\n", PEACE_VERSION);
        return 0;
    }
    static const char *acts[] = {"shutdown", "poweroff", "reboot", "restart", "soft", "logout", "lock", "sleep", "suspend",
                                 "firmware", "windows", "bootmenu"};
    for (size_t i = 0; i < sizeof acts / sizeof *acts; i++)
        if (!strcmp(cmd, acts[i])) {
            if (!strcmp(cmd, "soft") && argc != 2) return usage();
            const char *id = !strcmp(cmd, "poweroff") ? "shutdown" : !strcmp(cmd, "restart") ? "reboot"
                           : !strcmp(cmd, "suspend") ? "sleep" : cmd;
            o.only_action = id;
            return peace_menu_main(&o);
        }
    return usage();
}
