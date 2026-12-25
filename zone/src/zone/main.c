// main.c - hyprbro-zone dispatch.
// SPDX-License-Identifier: MIT
#include "saver.h"
#include "zone.h"

#include <stdio.h>
#include <string.h>

static int usage(void) {
    fprintf(stderr,
            "hyprbro-zone %s - HyprBro idle screensaver\n"
            "usage:\n"
            "  hyprbro-zone watch                 the idle watcher (one per session; systemd user unit)\n"
            "  hyprbro-zone saver [--saver NAME] [--duration S] [--no-lock] [--manual]\n"
            "                                     the saver overlay on every output (normally started by watch)\n"
            "  hyprbro-zone preview NAME [--size WxH] [--duration S]   the saver in a window\n"
            "  hyprbro-zone render NAME --out DIR [...]                 offscreen frames + GPU ms/frame\n"
            "  hyprbro-zone status | now | inhibit [on|off|toggle|SECONDS] | reload\n"
            "savers: %s\n",
            ZONE_VERSION, saver_list());
    return 64;
}

int main(int argc, char **argv) {
    bro_log_init("zone");
    const char *cmd = argc > 1 ? argv[1] : "";
    if (!strcmp(cmd, "render")) return zone_render_main(argc, argv);
    if (!strcmp(cmd, "saver") || !strcmp(cmd, "preview")) return zone_saver_main(argc, argv);
    if (!strcmp(cmd, "watch")) return zone_watch_main(argc, argv);
    if (!strcmp(cmd, "status") || !strcmp(cmd, "now") || !strcmp(cmd, "inhibit") || !strcmp(cmd, "reload") ||
        !strcmp(cmd, "dismiss") || !strcmp(cmd, "power-key"))
        return zone_ctl_main(argc, argv);
    if (!strcmp(cmd, "--version") || !strcmp(cmd, "version")) {
        printf("hyprbro-zone %s\n", ZONE_VERSION);
        return 0;
    }
    return usage();
}
