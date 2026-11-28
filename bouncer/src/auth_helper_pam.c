// auth_helper_pam.c - `bouncer auth-helper SERVICE`: one PAM authentication of the invoking user.
// stdin: the password (until EOF). stdout: "INFO <msg>" lines for PAM's messages, then "OK" or "FAIL <why>".
// Production builds only. The test build links auth_helper_test.c instead (no PAM, fixed test password).
// SPDX-License-Identifier: MIT
#ifdef BOUNCER_TEST_BUILD
#error "auth_helper_pam.c is the production backend; test builds link auth_helper_test.c"
#endif
#include "bouncer.h"

#include <ctype.h>
#include <pwd.h>
#include <security/pam_appl.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/mman.h>
#include <unistd.h>

#define PW_MAX 1024

static char password[PW_MAX + 1];
static size_t password_len;
static int echo_off_prompts;
static const char *username;

bool is_test_build(void) { return false; }

static void say(const char *kind, const char *text) {
    char line[320];
    int n = snprintf(line, sizeof line, "%s%s%s\n", kind, text ? " " : "", text ? text : "");
    if (n > 0) write_full(1, line, (size_t)(n < (int)sizeof line ? n : (int)sizeof line - 1));
}

static int conv(int num, const struct pam_message **msgs, struct pam_response **resp, void *data) {
    if (num <= 0 || num > PAM_MAX_NUM_MSG) return PAM_CONV_ERR;
    struct pam_response *r = calloc((size_t)num, sizeof *r);
    if (!r) return PAM_BUF_ERR;
    for (int i = 0; i < num; i++) {
        const char *m = msgs[i]->msg ? msgs[i]->msg : "";
        switch (msgs[i]->msg_style) {
        case PAM_PROMPT_ECHO_OFF:
            // The first hidden prompt gets the password. A second one (new password, OTP...) is something a
            // lock screen cannot answer: fail the conversation instead of resending the password.
            if (echo_off_prompts++ > 0) goto fail;
            r[i].resp = strndup(password, password_len);
            if (!r[i].resp) goto fail;
            break;
        case PAM_PROMPT_ECHO_ON:
            if (strcasestr(m, "login") || strcasestr(m, "user")) {
                r[i].resp = strdup(username);
                if (!r[i].resp) goto fail;
            } else goto fail;
            break;
        case PAM_ERROR_MSG:
        case PAM_TEXT_INFO:
            say("INFO", m);
            break;
        default:
            goto fail;
        }
    }
    *resp = r;
    return PAM_SUCCESS;
fail:
    for (int i = 0; i < num; i++) {
        if (r[i].resp) {
            secure_wipe(r[i].resp, strlen(r[i].resp));
            free(r[i].resp);
        }
    }
    free(r);
    return PAM_CONV_ERR;
}

int auth_helper_main(int argc, char **argv) {
    // A hung PAM module must not hang the lock screen: the default SIGALRM action ends us, the locker
    // sees EOF without a result and treats it as an error.
    alarm(25);
    mlock(password, sizeof password);
    const char *service = argc > 2 ? argv[2] : "login";
    struct passwd *pw = getpwuid(getuid());
    if (!pw) {
        say("ERR", "unknown user");
        return 1;
    }
    username = pw->pw_name;
    ssize_t n = read_full(0, password, PW_MAX);
    if (n < 0) {
        say("ERR", "no password");
        return 1;
    }
    password_len = (size_t)n;
    password[password_len] = 0;

    struct pam_conv pc = {conv, NULL};
    pam_handle_t *h = NULL;
    int rc = pam_start(service, username, &pc, &h);
    if (rc != PAM_SUCCESS) {
        say("ERR", pam_strerror(h, rc));
        secure_wipe(password, sizeof password);
        return 1;
    }
    rc = pam_authenticate(h, 0);
    secure_wipe(password, sizeof password);
    if (rc == PAM_SUCCESS) {
        // Refresh credentials (Kerberos tickets etc.). Its result does not decide the unlock.
        pam_setcred(h, PAM_REFRESH_CRED);
        say("OK", NULL);
    } else if (rc == PAM_AUTH_ERR) {
        say("DENIED", pam_strerror(h, rc));
    } else if (rc == PAM_MAXTRIES || rc == PAM_PERM_DENIED || rc == PAM_USER_UNKNOWN) {
        say("FAIL", pam_strerror(h, rc));
    } else {
        say("ERR", pam_strerror(h, rc));
    }
    pam_end(h, rc);
    return rc == PAM_SUCCESS ? 0 : 1;
}
