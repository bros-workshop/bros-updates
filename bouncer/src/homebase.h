// homebase.h - Home Base: saved Wi-Fi networks where a swipe unlocks the screen in place of the password.
// SPDX-License-Identifier: MIT
#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <sys/types.h>

#define HOME_MAX 16
#define UUID_LEN 36

enum home_rule { HOME_OFF = 0, HOME_CONNECTED, HOME_RANGE };
struct home_base {
    int n;
    struct {
        char uuid[UUID_LEN + 1];   // NetworkManager's name for the saved network: a new one when it is saved again
        enum home_rule rule;
    } net[HOME_MAX];
};

bool home_load(struct home_base *h);              // ~/.config/hyprbro/home-base; anything odd in it means none
enum home_rule home_rule_of(const struct home_base *h, const char *uuid);
int home_base_main(int argc, char **argv);        // `bouncer home-base ...`

// The question the lock screen asks when a gesture ends, in a process of its own: NetworkManager can hang without
// holding up a frame, and the answer is never older than the gesture. `woke` is when the PC last woke (boot clock).
struct home_job {
    pid_t pid;               // 0 = nothing asked
    int fd;
    char buf[64];
    size_t len;
    double started, limit;
};
bool home_ask(struct home_job *j, const struct home_base *h, double woke);
int home_answer(struct home_job *j, const struct home_base *h);   // 1 yes, 0 no, -1 not yet
void home_cancel(struct home_job *j);
