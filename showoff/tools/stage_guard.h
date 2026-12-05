// tools/stage_guard.h - the one rule about which compositor a Show Off tool may call its stage, shared by
// stagehand.c and presenter.c. Include it after defining refuse() and fail() (both noreturn, printf-like), so that
// each tool says no in its own name. Nothing here reads the environment or asks libwayland to find anything.
// A stage's socket is:
//   - given as an absolute path, and (after realpath) a socket of the calling user's;
//   - in a directory that holds the marker .bro-showoff-stage, a regular file of that user's (not a symlink), which
//     the show puts in the private runtime directory it makes for its stages;
//   - never in the session's own runtime directory, and never in the caller's XDG_RUNTIME_DIR without the marker.
// SPDX-License-Identifier: MIT
#ifndef SHOWOFF_STAGE_GUARD_H
#define SHOWOFF_STAGE_GUARD_H
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <stdio.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <unistd.h>

#define MARKER ".bro-showoff-stage"

// Is `other` the directory `dir` (already resolved, with its stat in `ds`)?
static int same_dir(const char *dir, const struct stat *ds, const char *other) {
    char real[PATH_MAX];
    struct stat st;
    if (realpath(other, real)) other = real;
    if (!strcmp(other, dir)) return 1;
    return !stat(other, &st) && st.st_dev == ds->st_dev && st.st_ino == ds->st_ino;
}

// NULL if `dir` carries the show's marker, else why not.
static const char *marker_fault(const char *dir, uid_t me) {
    char path[PATH_MAX];
    struct stat st;
    if (snprintf(path, sizeof path, "%s/%s", dir, MARKER) >= (int)sizeof path) return "has a path too long to check";
    if (lstat(path, &st)) return "has no " MARKER " marker";
    if (!S_ISREG(st.st_mode)) return "has a " MARKER " marker that is not a regular file";
    if (st.st_uid != me) return "has a " MARKER " marker that belongs to another user";
    return NULL;
}

// What any socket these tools are handed must be: an absolute path to a socket of ours. `resolved` is the socket after
// realpath, `dir` its directory and `ds` that directory's stat. `whose` names it in a refusal ("stage's").
static void socket_of_mine(const char *given, const char *whose, char resolved[PATH_MAX], char dir[PATH_MAX], struct stat *ds) {
    struct stat st;
    if (given[0] != '/') refuse("%s: the %s socket must be given as an absolute path", given, whose);
    if (!realpath(given, resolved)) refuse("%s: cannot resolve it (%s)", given, strerror(errno));
    if (lstat(resolved, &st)) refuse("%s: cannot look at it (%s)", resolved, strerror(errno));
    if (!S_ISSOCK(st.st_mode)) refuse("%s: it is not a socket", resolved);
    if (st.st_uid != getuid()) refuse("%s: the socket belongs to another user", resolved);

    char *slash = strrchr(resolved, '/');
    size_t n = slash == resolved ? 1 : (size_t)(slash - resolved);
    memcpy(dir, resolved, n);
    dir[n] = '\0';
    if (stat(dir, ds)) refuse("%s: cannot look at its directory (%s)", resolved, strerror(errno));
}

// Returns only for a Show Off stage. `session_root`/<uid> is a session's runtime directory; `xdg` is the caller's
// XDG_RUNTIME_DIR (or NULL), which is only ever compared with, never used to find a socket.
static void guard_stage(const char *given, const char *session_root, const char *xdg, char resolved[PATH_MAX], char dir[PATH_MAX]) {
    uid_t me = getuid();
    struct stat ds;
    socket_of_mine(given, "stage's", resolved, dir, &ds);

    char session[PATH_MAX];
    snprintf(session, sizeof session, "%s/%u", session_root, (unsigned)me);
    if (same_dir(dir, &ds, session)) refuse("%s: %s is your session's own runtime directory", resolved, dir);

    const char *fault = marker_fault(dir, me);
    if (!fault) return;
    if (xdg && *xdg && same_dir(dir, &ds, xdg))
        refuse("%s: %s is this session's XDG_RUNTIME_DIR and %s, so it is not a Show Off stage", resolved, dir, fault);
    refuse("%s: %s %s, so it is not a Show Off stage", resolved, dir, fault);
}

// Our own connection to a guarded socket. Returns the descriptor, or -1 with errno set if nothing answers there.
static int connect_socket(const char *resolved, const char *dir) {
    struct sockaddr_un sa = {.sun_family = AF_UNIX};
    char via[sizeof sa.sun_path];
    const char *path = resolved;
    int dfd = -1;
    if (strlen(resolved) >= sizeof sa.sun_path) {  // too long for a socket address: go through its open directory
        dfd = open(dir, O_PATH | O_DIRECTORY | O_CLOEXEC);
        if (dfd < 0) refuse("%s: cannot open its directory (%s)", resolved, strerror(errno));
        if (snprintf(via, sizeof via, "/proc/self/fd/%d/%s", dfd, strrchr(resolved, '/') + 1) >= (int)sizeof via)
            refuse("%s: the socket's name is too long to connect to", resolved);
        path = via;
    }
    memcpy(sa.sun_path, path, strlen(path) + 1);
    int fd = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
    if (fd < 0) fail("cannot make a socket (%s)", strerror(errno));
    int refused = connect(fd, (const struct sockaddr *)&sa, sizeof sa);
    int why = errno;
    if (dfd >= 0) close(dfd);
    if (refused) {
        close(fd);
        errno = why;
        return -1;
    }
    return fd;
}

#endif
