// SPDX-License-Identifier: MIT
// Unit tests for the native tally ABI, deadline, and the copy used by Bouncer.
#include "../src/auth.c"
#include <assert.h>

int main(void) {
    int deny = 3, interval = 900, wait = 600;
    char dir[PATH_MAX] = "/run/faillock";
    char config[] = "# deny=3\n  deny = 3 # old\ndeny = 6\nfail_interval = 40\nunlock_time=60\n"
                    "dir = /somewhere/faillock\naudit\n";
    assert(get_policy(config, &deny, &interval, &wait, dir));
    assert(deny == 6 && interval == 40 && wait == 60 && !strcmp(dir, "/somewhere/faillock"));
    char disabled[] = "deny = 0\n";
    assert(get_policy(disabled, &deny, &interval, &wait, dir) && deny == 0);
    char unknown[] = "admin_group = wheel\n";
    assert(!get_policy(unknown, &deny, &interval, &wait, dir));
    char no_timeout[] = "deny = 6\nunlock_time = never\n";
    assert(get_policy(no_timeout, &deny, &interval, &wait, dir) && wait == 0);

    struct tally records[] = {
        {.status = 0, .time = 120}, {.status = 1, .time = 70},
        {.status = 1, .time = 90}, {.status = 1, .time = 105},
        {.status = 1, .time = 106}, {.status = 3, .time = 110},
        {.status = 5, .time = 115}, {.status = 1, .time = 125},
    };
    time_t until = 0;
    assert(tally_status(records, 6, 6, 40, 60, 130, &until) == 3 && !until);
    assert(tally_status(records, 7, 6, 40, 60, 130, &until) == 2 && !until);
    // Older failures may age out while locked. PAM counts relative to the last miss.
    assert(tally_status(records, 8, 6, 40, 60, 144, &until) == 0 && until == 186);
    char buf[80];
    text_expand("Too many tries. Try again in {time}.", buf, sizeof buf, 0, (int)(until - 144));
    assert(!strcmp(buf, "Too many tries. Try again in 0:42."));
    assert(tally_status(records, 8, 6, 40, 60, 185, &until) == 0 && until == 186);
    until = 0;
    assert(tally_status(records, 8, 6, 40, 60, 186, &until) == 6 && !until);
    assert(tally_status(records, 8, 6, 40, 0, 186, &until) == 0 && until == -1);
    until = 0;
    assert(tally_status(records, 8, 6, 40, 60, 124, &until) == -1 && !until);
    text_expand("{tries} left", buf, sizeof buf, 2, 0);
    assert(!strcmp(buf, "2 tries left"));
    text_expand("{tries} left", buf, sizeof buf, 1, 0);
    assert(!strcmp(buf, "1 try left"));
    puts("faillock policy, tally, and countdown passed");
}
