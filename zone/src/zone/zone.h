// zone.h - entry points of the hyprbro-zone binary.
// SPDX-License-Identifier: MIT
#pragma once
#include "bro.h"

#define ZONE_VERSION "0.1.0"
#define ZONE_NS "hyprbro-zone"

int zone_render_main(int argc, char **argv);    // render.c   offscreen frames
int zone_saver_main(int argc, char **argv);     // overlay.c  the saver on every output (or a preview window)
int zone_watch_main(int argc, char **argv);     // watch.c    the idle watcher daemon
struct sockaddr_un;
bool zone_ctl_address(struct sockaddr_un *address, const char *dir);
int zone_ctl_main(int argc, char **argv);       // ctl.c      status / now / inhibit / reload clients
