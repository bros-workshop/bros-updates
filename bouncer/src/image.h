// image.h - asynchronous image decode jobs (helper process). See image.c.
// SPDX-License-Identifier: MIT
#pragma once
#include "bouncer.h"

struct image_job {
    pid_t pid;
    int fd;
    uint8_t *buf;
    size_t len, cap, maxbytes;
    double deadline;
};

bool image_job_start(struct image_job *j, const char *src, int maxw, int maxh, bool net, int timeout_ms);
int image_job_poll(struct image_job *j, struct image *out);  // 0 pending, 1 done, -1 failed (job closed)
void image_job_cancel(struct image_job *j);
