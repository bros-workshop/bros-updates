// auth_helper_test.c - TEST BUILDS ONLY: the auth helper with a fixed password instead of PAM.
// Linked only into build/bouncer-test. The production binary is linked with auth_helper_pam.c and the
// Makefile, `make check`, hooks/install and hooks/doctor all refuse a binary containing TEST_MARKER.
// SPDX-License-Identifier: MIT
#ifndef BOUNCER_TEST_BUILD
#error "auth_helper_test.c must only be compiled into the test build (make build/bouncer-test)"
#endif
#include "bouncer.h"

#include <stdio.h>
#include <string.h>
#include <unistd.h>

// Grepped for by the Makefile / install / doctor. Must stay in this file only.
const char auth_test_marker[] = "BOUNCER-TEST-BUILD-DO-NOT-INSTALL";
#define TEST_PASSWORD "hunter2"

bool is_test_build(void) { return auth_test_marker[0] != 0; }

int auth_helper_main(int argc, char **argv) {
    char pw[1025];
    ssize_t n = read_full(0, pw, sizeof pw - 1);
    if (n < 0) n = 0;
    pw[n] = 0;
    // The helper independently enforces the same deadline as the tally reader.
    time_t until;
    if (faillock_status(NULL, &until) == 0 && until) {
        secure_wipe(pw, sizeof pw);
        const char *m = "FAIL fixture account locked\n";
        write_full(1, m, strlen(m));
        return 1;
    }
    // Simulated PAM behaviors for UI tests.
    if (!strcmp(pw, "lockout")) {
        usleep(300 * 1000);
        const char *m = "INFO The account is locked due to 3 failed logins.\nINFO (10 minutes left to unlock)\nFAIL Authentication failure\n";
        write_full(1, m, strlen(m));
        return 1;
    }
    if (!strcmp(pw, "helper-error")) {
        const char *m = "ERR simulated PAM system error\n";
        write_full(1, m, strlen(m));
        return 1;
    }
    if (!strcmp(pw, "slowpoke")) usleep(4 * 1000 * 1000);
    bool ok = n == (ssize_t)strlen(TEST_PASSWORD) && !memcmp(pw, TEST_PASSWORD, (size_t)n);
    secure_wipe(pw, sizeof pw);
    if (ok) {
        usleep(150 * 1000);
        write_full(1, "OK\n", 3);
        return 0;
    }
    usleep(900 * 1000);  // like pam_unix's fail delay, shorter
    const char *m = "DENIED Authentication failure\n";
    write_full(1, m, strlen(m));
    return 1;
}
