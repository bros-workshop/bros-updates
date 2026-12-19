// SPDX-License-Identifier: MIT
// No window, audio, controller, save data or game needed. All writes go to a private test directory.
#ifdef NDEBUG
#undef NDEBUG
#endif
#include "handheld.h"
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <math.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>

static char folder[512], path[544];

static void fixture(const char *text) {
    FILE *f = fopen(path, "w");
    assert(f && fputs(text, f) >= 0 && !fclose(f));
}

static bool contains(const char *text) {
    char buf[8192];
    FILE *f = fopen(path, "r");
    assert(f);
    size_t n = fread(buf, 1, sizeof buf - 1, f);
    assert(!ferror(f) && feof(f) && !fclose(f));
    buf[n] = 0;
    return strstr(buf, text) != NULL;
}

static void defaults(void) {
    Settings s;
    settings_load(&s);
    static const int keys[CART_COUNT][3] = {
        {SDLK_RALT, SDLK_F5}, {SDLK_RCTRL, SDLK_F9}, {SDLK_LSHIFT}, {SDLK_M}, {SDLK_P},
        {SDLK_TAB}, {SDLK_RSHIFT}, {SDLK_Q}, {SDLK_E},
        {SDLK_SPACE, SDLK_RETURN, SDLK_X}, {SDLK_BACKSPACE, SDLK_Z},
        {SDLK_UP, SDLK_W}, {SDLK_DOWN, SDLK_S}, {SDLK_LEFT, SDLK_A}, {SDLK_RIGHT, SDLK_D}
    };
    for (int a = 0; a < CART_COUNT; ++a) {
        assert(*cart_label(a));
        for (int i = 0; i < 3; ++i) {
            int k = keys[a][i];
            assert(cart_binding(&s, false, a, i) == (k ? k : -1));
            if (k) assert(cart_action(&s, false, k) == a);
        }
    }
    assert(cart_action(&s, false, SDLK_ESCAPE) == CART_PAUSE);
    assert(cart_action(&s, false, SDLK_F11) == -1);
    assert(!strcmp(cart_name(false, SDLK_RALT), "Right Alt"));
    assert(!strcmp(cart_name(false, SDLK_RCTRL), "Right Ctrl"));
    assert(!strcmp(cart_name(true, SDL_GAMEPAD_BUTTON_SOUTH), "South"));
    assert(cart_action(&s, true, SDL_GAMEPAD_BUTTON_SOUTH) == CART_A);
    assert(cart_action(&s, true, CART_RT) == CART_FAST);
    assert(cart_action(&s, true, SDL_GAMEPAD_BUTTON_NORTH) == CART_PAUSE);
    assert(!cart_bind(&s, false, CART_A, 0, SDLK_F5) && errno == EEXIST);
    assert(!cart_bind(&s, false, CART_SAVE, 0, SDLK_F5) && errno == EEXIST);
    assert(!cart_bind(&s, false, CART_LOAD, 1, SDLK_X) && errno == EEXIST);
    assert(!cart_bind(&s, true, CART_SAVE, 0, CART_RT) && errno == EEXIST);
    assert(!cart_bind(&s, true, CART_B, 0, SDL_GAMEPAD_BUTTON_SOUTH) && errno == EEXIST);
    assert(!cart_bind(&s, false, CART_START, 2, SDLK_Y) && errno == EINVAL);
    assert(!cart_bind(&s, false, CART_SAVE, 0, SDLK_ESCAPE) && errno == EINVAL);
    assert(!cart_bind(&s, false, CART_LOAD, 0, SDLK_F11) && errno == EINVAL);
    assert(!cart_bind(&s, true, CART_LOAD, 0, SDL_GAMEPAD_BUTTON_COUNT) && errno == EINVAL);
    assert(!cart_bind(&s, false, -1, 0, SDLK_B) && errno == EINVAL);
    assert(!cart_bind(&s, true, CART_COUNT, 1, CART_LT) && errno == EINVAL);
    assert(access(path, F_OK) && errno == ENOENT);
    puts("PASS default aliases, collision checks, reserved keys and invalid input");
}

static void roundtrip(void) {
    Settings s;
    settings_load(&s);
    // A user can promote the extra shortcut, then change it. No hidden X remains.
    assert(cart_bind(&s, false, CART_A, 0, SDLK_X));
    assert(cart_binding(&s, false, CART_A, 2) == -1);
    assert(cart_bind(&s, false, CART_A, 0, SDLK_COMMA));
    assert(cart_action(&s, false, SDLK_X) == -1);
    assert(cart_action(&s, false, SDLK_SPACE) == -1);
    assert(cart_action(&s, false, SDLK_RETURN) == CART_A);
    assert(cart_bind(&s, false, CART_MUTE, 0, SDLK_HASH));
    assert(cart_bind(&s, false, CART_MUTE, 1, SDLK_EQUALS));
    assert(cart_bind(&s, true, CART_SAVE, 0, CART_LT));
    assert(cart_bind(&s, true, CART_LOAD, 0, SDL_GAMEPAD_BUTTON_WEST));
    assert(cart_bind(&s, true, CART_LOAD, 1, SDL_GAMEPAD_BUTTON_RIGHT_STICK));
    assert(!cart_bind(&s, true, CART_SAVE, 1, SDL_GAMEPAD_BUTTON_RIGHT_STICK) && errno == EEXIST);
    settings_load(&s);
    assert(cart_action(&s, false, SDLK_COMMA) == CART_A);
    assert(cart_action(&s, false, SDLK_HASH) == CART_MUTE);
    assert(cart_action(&s, false, SDLK_EQUALS) == CART_MUTE);
    assert(cart_action(&s, false, SDLK_M) == -1);
    assert(cart_action(&s, true, CART_LT) == CART_SAVE);
    assert(cart_action(&s, true, SDL_GAMEPAD_BUTTON_WEST) == CART_LOAD);
    assert(cart_action(&s, true, SDL_GAMEPAD_BUTTON_RIGHT_STICK) == CART_LOAD);
    assert(cart_bind(&s, false, CART_SAVE, 0, -1));
    assert(cart_action(&s, false, SDLK_RALT) == -1);
    assert(cart_action(&s, false, SDLK_F5) == CART_SAVE);
    assert(cart_bind(&s, false, CART_SAVE, 1, -1));
    settings_load(&s);
    assert(cart_action(&s, false, SDLK_F5) == -1);
    assert(cart_action(&s, false, SDLK_RALT) == -1);
    for (int a = 0; a < CART_COUNT; ++a)
        for (int i = 0; i < CART_SLOTS; ++i)
            assert(cart_bind(&s, false, a, i, 0x3b1 + 2 * a + i));
    settings_load(&s);
    for (int a = 0; a < CART_COUNT; ++a) {
        assert(cart_binding(&s, false, a, 2) == -1);
        for (int i = 0; i < CART_SLOTS; ++i) {
            int k = 0x3b1 + 2 * a + i;
            assert(cart_binding(&s, false, a, i) == k);
            assert(cart_action(&s, false, k) == a);
        }
    }
    assert(cart_action(&s, false, SDLK_ESCAPE) == CART_PAUSE);
    assert(cart_reset(&s, false));
    assert(cart_action(&s, true, CART_LT) == CART_SAVE);
    assert(cart_action(&s, false, SDLK_RALT) == CART_SAVE);
    assert(cart_action(&s, false, SDLK_X) == CART_A);
    assert(cart_reset(&s, true));
    assert(cart_action(&s, true, CART_LT) == -1);
    for (int a = 0; a < CART_COUNT; ++a)
        for (int i = 0; i < CART_SLOTS; ++i)
            assert(cart_bind(&s, true, a, i, -1));
    for (int a = 0; a < CART_COUNT; ++a)
        for (int i = 0; i < CART_SLOTS; ++i) {
            int n = 2 * a + i;
            int code = n < SDL_GAMEPAD_BUTTON_COUNT ? n : CART_LT + n - SDL_GAMEPAD_BUTTON_COUNT;
            if (code < CART_AXIS_END) assert(cart_bind(&s, true, a, i, code));
        }
    settings_load(&s);
    for (int a = 0; a < CART_COUNT; ++a)
        for (int i = 0; i < CART_SLOTS; ++i) {
            int n = 2 * a + i;
            int code = n < SDL_GAMEPAD_BUTTON_COUNT ? n : CART_LT + n - SDL_GAMEPAD_BUTTON_COUNT;
            if (code < CART_AXIS_END) assert(cart_action(&s, true, code) == a);
        }
    assert(cart_reset(&s, true));
    assert(!contains("key.cart.") && !contains("key.pad."));
    puts("PASS reset by device, both slots for 15 actions, punctuation, Unicode and unbinding");
}

static void inherited(void) {
    fixture("key.up = I,W\nkey.b = Q,Backspace\nkey.pause = J\nkey.cart.save = 0,1\n"
            "key.cart.start = 27,-1\nkey.cart.mute = 88,88\nkey.pad.fast = 1000000,-1\n"
            "key.cart.a = 8888888888888888888888888,-1\nkey.cart.down = 113,-1oops\n");
    Settings s;
    settings_load(&s);
    assert(!s.cart[0].custom && !s.cart[1].custom);
    assert(cart_action(&s, false, SDLK_I) == CART_UP && cart_action(&s, false, SDLK_UP) == -1);
    assert(cart_action(&s, false, SDLK_Q) == CART_B && cart_binding(&s, false, CART_L, 0) == -1);
    assert(cart_action(&s, false, SDLK_J) == CART_PAUSE && cart_action(&s, false, SDLK_P) == -1);
    assert(cart_action(&s, false, SDLK_ESCAPE) == CART_PAUSE);
    assert(cart_bind(&s, false, CART_UP, 0, SDLK_H));
    assert(cart_action(&s, false, SDLK_I) == -1 && s.keys[ACT_UP][0] == SDLK_I);
    assert(cart_action(&s, false, SDLK_W) == CART_UP);
    assert(cart_bind(&s, false, CART_UP, 1, -1));
    assert(cart_action(&s, false, SDLK_W) == -1);
    assert(cart_reset(&s, false));
    assert(cart_action(&s, false, SDLK_I) == CART_UP && cart_action(&s, false, SDLK_W) == CART_UP);
    assert(contains("key.up = I,W"));
    puts("PASS inherited global keys, remapping isolation and malformed setting refusal");
}

static void edges(void) {
    Settings s;
    settings_default(&s);
    store_set_readonly(true);
    assert(cart_bind(&s, true, CART_SAVE, 0, CART_LT));
    assert(cart_bind(&s, true, CART_FAST, 1, SDL_GAMEPAD_BUTTON_WEST));
    assert(cart_bind(&s, true, CART_A, 1, SDL_GAMEPAD_BUTTON_LEFT_STICK));
    assert(!contains("key.pad.save"));
    HandheldInput in = {0};
    assert(handheld_axis(&in, 0, SDL_GAMEPAD_AXIS_LEFT_TRIGGER, .55, &s) == CART_SAVE);
    assert(handheld_axis(&in, 0, SDL_GAMEPAD_AXIS_LEFT_TRIGGER, .45, &s) == -1);
    assert(handheld_axis(&in, 0, SDL_GAMEPAD_AXIS_LEFT_TRIGGER, .95, &s) == -1);
    assert(handheld_axis(&in, 0, SDL_GAMEPAD_AXIS_LEFT_TRIGGER, .35, &s) == -1);
    assert(handheld_axis(&in, 0, SDL_GAMEPAD_AXIS_LEFT_TRIGGER, .8, &s) == CART_SAVE);
    assert(!handheld_keys(&in));
    SDL_KeyboardEvent e = {.scancode = SDL_SCANCODE_LSHIFT, .down = true};
    handheld_key(&in, &e, CART_FAST);
    assert(in.fast == 1);
    handheld_axis(&in, 1, SDL_GAMEPAD_AXIS_RIGHT_TRIGGER, .9, &s);
    handheld_button(&in, 1, SDL_GAMEPAD_BUTTON_WEST, true, CART_FAST);
    handheld_axis(&in, 1, SDL_GAMEPAD_AXIS_RIGHT_TRIGGER, .1, &s);
    assert(in.fast == 5 && !handheld_keys(&in));
    e.down = false;
    handheld_key(&in, &e, -1);
    assert(in.fast == 4);
    handheld_unplug(&in, 1);
    assert(!in.fast);
    handheld_button(&in, 0, SDL_GAMEPAD_BUTTON_SOUTH, true, CART_A);
    handheld_button(&in, 0, SDL_GAMEPAD_BUTTON_LEFT_STICK, true, CART_A);
    handheld_button(&in, 0, SDL_GAMEPAD_BUTTON_SOUTH, false, -1);
    in.taps = 0;
    assert(handheld_keys(&in) == PAD_A);
    handheld_button(&in, 0, SDL_GAMEPAD_BUTTON_LEFT_STICK, false, -1);
    assert(!handheld_keys(&in));
    e.scancode = SDL_SCANCODE_SPACE;
    e.down = true;
    handheld_key(&in, &e, CART_A);
    e.down = false;
    handheld_key(&in, &e, -1);
    assert(handheld_keys(&in) == PAD_A);
    in.taps = 0;
    assert(!handheld_keys(&in));
    handheld_axis(&in, 0, SDL_GAMEPAD_AXIS_LEFTX, -.8, &s);
    handheld_axis(&in, 1, SDL_GAMEPAD_AXIS_LEFTY, -.9, &s);
    in.taps = 0;
    handheld_unplug(&in, 1);
    assert(handheld_keys(&in) == PAD_LEFT);
    handheld_axis(&in, -1, SDL_GAMEPAD_AXIS_LEFTX, 1, &s);
    handheld_axis(&in, 0, SDL_GAMEPAD_AXIS_LEFTX, NAN, &s);
    handheld_unplug(&in, 0);
    assert(!handheld_keys(&in));
    // Independent directions are ordinary secondary bindings. Moving the left
    // stick to another action must also retire its previous direction.
    assert(cart_binding(&s, true, CART_LEFT, 1) == CART_STICK_LEFT);
    assert(cart_axis_code(SDL_GAMEPAD_AXIS_LEFTX, -.9) == CART_STICK_LEFT);
    assert(cart_axis_code(SDL_GAMEPAD_AXIS_LEFT_TRIGGER, -.99) == -1);
    assert(cart_axis_code(SDL_GAMEPAD_AXIS_LEFTY, .4) == -1);
    assert(!cart_bind(&s, true, CART_LOAD, 0, CART_STICK_LEFT) && errno == EEXIST);
    assert(cart_bind(&s, true, CART_LEFT, 1, -1));
    assert(cart_bind(&s, true, CART_LOAD, 0, CART_STICK_LEFT));
    assert(handheld_axis(&in, 0, SDL_GAMEPAD_AXIS_LEFTX, -.9, &s) == CART_LOAD);
    assert(!handheld_keys(&in));
    assert(handheld_axis(&in, 0, SDL_GAMEPAD_AXIS_LEFTX, -.7, &s) == -1);
    assert(handheld_axis(&in, 0, SDL_GAMEPAD_AXIS_LEFTX, .9, &s) == -1);
    assert(handheld_keys(&in) == PAD_RIGHT);
    in.taps = 0;
    assert(handheld_axis(&in, 0, SDL_GAMEPAD_AXIS_LEFTX, -.9, &s) == CART_LOAD);
    assert(!handheld_keys(&in));
    handheld_unplug(&in, 0);
    store_set_readonly(false);
    puts("PASS taps, overlapping holds, trigger hysteresis, disconnects and read-only mode");
}

static void finished(pid_t child) {
    int status;
    assert(waitpid(child, &status, 0) == child && WIFEXITED(status) && !WEXITSTATUS(status));
}

static void studio(const char *name, const char *value) {
    pid_t child = fork();
    assert(child >= 0);
    if (!child) {
        assert(!setenv("HYPRBRO_NO_LIVE", "1", 1));
        execl("/bin/bash", "bash", "bin/bro-arcade", "set", name, value, (char *)NULL);
        _exit(127);
    }
    finished(child);
}

static void concurrent(void) {
    fixture("# retained\nfuture-option = untouched\nkey.up = Up,W\nkey.cart.future = 90,-1");
    Settings game;
    settings_load(&game);
    studio("sound", "off");
    studio("cartridges.volume", "5");
    assert(game.cartridges_sound && game.cartridges_volume == 3);
    assert(cart_bind(&game, false, CART_MUTE, 0, SDLK_Y));
    assert(!game.cartridges_sound && game.cartridges_volume == 5 && !game.survivors_sound);
    assert(contains("cartridges.volume = 5\n") && contains("cartridges.sound = off\n"));
    assert(contains("# retained\nfuture-option = untouched\nkey.up = Up,W\nkey.cart.future = 90,-1\n"));
    studio("cartridges.volume", "2");
    studio("shake", "off");
    game.fullscreen = true; // Transient unrelated option must not leak on mute.
    game.cartridges_sound = true;
    assert(settings_save_audio(&game));
    assert(!game.shake && game.cartridges_sound && game.cartridges_volume == 2);
    assert(!contains("fullscreen") && contains("survivors.sound = off") && contains("key.cart.mute"));
    Settings second;
    settings_load(&second);
    assert(cart_bind(&second, true, CART_LOAD, 0, SDL_GAMEPAD_BUTTON_WEST));
    studio("cartridges.volume", "4");
    game.numbers = false;
    assert(settings_save(&game));
    assert(game.cartridges_volume == 4 && !game.numbers && !game.shake);
    assert(cart_action(&game, true, SDL_GAMEPAD_BUTTON_WEST) == CART_LOAD);
    assert(cart_reset(&game, false));
    assert(contains("key.cart.future = 90,-1") && !contains("key.cart.mute"));
    assert(contains("key.pad.load") && contains("numbers = off"));

    // Another stale window must see the conflict under the same directory lock.
    settings_load(&second);
    assert(cart_bind(&game, false, CART_SELECT, 1, SDLK_J));
    assert(!cart_bind(&second, false, CART_START, 0, SDLK_J) && errno == EEXIST);
    assert(!contains("key.cart.start"));
    assert(cart_bind(&second, false, CART_START, 0, SDLK_H));
    assert(cart_action(&second, false, SDLK_J) == CART_SELECT);
    assert(cart_action(&second, false, SDLK_H) == CART_START);
    puts("PASS stale Studio updates, narrow mute, concurrent row edits and unrelated settings");
}

static void serialized(bool swap) {
    fixture("cartridges.volume = 1\n");
    Settings game;
    settings_load(&game);
    int pipefd[2];
    assert(!pipe(pipefd));
    int dir = open(folder, O_RDONLY | O_DIRECTORY);
    assert(dir >= 0 && !flock(dir, LOCK_EX));
    pid_t child = fork();
    assert(child >= 0);
    if (!child) {
        close(dir);
        close(pipefd[0]);
        assert(write(pipefd[1], "x", 1) == 1);
        close(pipefd[1]);
        if (swap) {
            assert(!cart_swap(&game, false, CART_SAVE, 0, SDLK_RCTRL) && errno == ESTALE);
            assert(cart_action(&game, false, SDLK_RCTRL) == CART_LOAD);
        } else {
            assert(cart_bind(&game, false, CART_FAST, 0, SDLK_Y));
            assert(game.cartridges_volume == 5);
        }
        _exit(0);
    }
    close(pipefd[1]);
    char ch;
    assert(read(pipefd[0], &ch, 1) == 1);
    close(pipefd[0]);
    usleep(40000);
    int status;
    assert(waitpid(child, &status, WNOHANG) == 0);
    fixture(swap ? "key.cart.load = 107,-1\n" : "cartridges.volume = 5\n");
    assert(!flock(dir, LOCK_UN) && !close(dir));
    finished(child);
    settings_load(&game);
    if (swap) {
        assert(cart_action(&game, false, SDLK_K) == CART_LOAD && !contains("key.cart.save"));
        puts("PASS swap rechecks the owner after acquiring Studio's directory lock");
    } else {
        assert(game.cartridges_volume == 5 && cart_action(&game, false, SDLK_Y) == CART_FAST);
        puts("PASS a writer waits for Studio's directory lock and merges after release");
    }
}

static void failures(void) {
    Settings s;
    settings_load(&s);
    char temp[592];
    snprintf(temp, sizeof temp, "%s/.arcade-%ld-0.tmp", folder, (long)getpid());
    int fd = open(temp, O_WRONLY | O_CREAT | O_EXCL, 0600);
    assert(fd >= 0 && write(fd, "x", 1) == 1 && !close(fd));
    assert(cart_bind(&s, false, CART_SAVE, 0, SDLK_V));
    struct stat st;
    assert(!stat(temp, &st) && st.st_size == 1 && !unlink(temp));
    assert(!stat(path, &st) && (st.st_mode & 0777) == 0600);
    // Force a short write on the new inode. The old inode and bindings must survive.
    pid_t child = fork();
    assert(child >= 0);
    if (!child) {
        struct rlimit small = {8, 8};
        assert(signal(SIGXFSZ, SIG_IGN) != SIG_ERR && !setrlimit(RLIMIT_FSIZE, &small));
        assert(!cart_bind(&s, false, CART_SAVE, 0, SDLK_B));
        assert(cart_action(&s, false, SDLK_V) == CART_SAVE);
        _exit(0);
    }
    finished(child);
    struct stat after;
    assert(!stat(path, &after) && st.st_ino == after.st_ino && st.st_size == after.st_size);
    settings_load(&s);
    assert(cart_action(&s, false, SDLK_V) == CART_SAVE && cart_action(&s, false, SDLK_B) == -1);
    assert(!rename(path, temp) && !symlink(temp, path));
    assert(!cart_bind(&s, false, CART_SAVE, 0, SDLK_B));
    assert(!unlink(path) && !rename(temp, path));
    assert(cart_action(&s, false, SDLK_V) == CART_SAVE);
    puts("PASS collision, failed write, old binding retained and symbolic link refused");
}

static void swap_matrix(void) {
    Settings base;
    settings_default(&base);
    store_set_readonly(true);
    int cases = 0;
    for (int device = 0; device < 2; ++device) {
        for (int src = 0; src < CART_COUNT * CART_SLOTS; ++src) {
            int incoming = cart_binding(&base, device, src / 2, src % 2);
            if (incoming < 0) continue;
            for (int dst = 0; dst < CART_COUNT * CART_SLOTS; ++dst) {
                Settings s = base;
                if (src == dst) {
                    assert(!cart_swap(&s, device, dst / 2, dst % 2, incoming) && errno == EINVAL);
                    continue;
                }
                int outgoing = cart_binding(&s, device, dst / 2, dst % 2);
                assert(cart_swap(&s, device, dst / 2, dst % 2, incoming));
                for (int i = 0; i < CART_COUNT * CART_SLOTS; ++i) {
                    int expected = i == src ? outgoing : i == dst ? incoming :
                                   cart_binding(&base, device, i / 2, i % 2);
                    assert(cart_binding(&s, device, i / 2, i % 2) == expected);
                }
                assert(!memcmp(&s.cart[!device], &base.cart[!device], sizeof s.cart[0]));
                ++cases;
            }
        }
    }
    store_set_readonly(false);
    printf("PASS %d visible binding swaps including alternates, same row and empty destinations\n", cases);
}

static void rejected_swaps(void) {
    Settings s;
    fixture("# keep\n");
    settings_load(&s);
    struct stat before, after;
    assert(!stat(path, &before));
    assert(!cart_swap(NULL, false, CART_SAVE, 0, SDLK_RCTRL) && errno == EINVAL);
    assert(!cart_swap(&s, false, CART_SAVE, 0, -1) && errno == EINVAL);
    assert(!cart_swap(&s, false, CART_SAVE, 0, SDLK_ESCAPE) && errno == EINVAL);
    assert(!cart_swap(&s, false, CART_SAVE, 0, SDLK_F11) && errno == EINVAL);
    assert(!cart_swap(&s, false, CART_SAVE, 0, SDLK_K) && errno == EINVAL);
    assert(!cart_swap(&s, false, CART_A, 0, SDLK_X) && errno == EINVAL);
    assert(!cart_swap(&s, false, -1, 0, SDLK_RALT) && errno == EINVAL);
    assert(!cart_swap(&s, false, CART_COUNT, 0, SDLK_RCTRL) && errno == EINVAL);
    assert(!cart_swap(&s, false, CART_SAVE, -1, SDLK_RCTRL) && errno == EINVAL);
    assert(!cart_swap(&s, true, CART_SAVE, 2, CART_RT) && errno == EINVAL);
    assert(!cart_swap(&s, true, CART_SAVE, 1, CART_AXIS_END) && errno == EINVAL);
    assert(!stat(path, &after) && after.st_ino == before.st_ino && contains("# keep\n"));
    static const char *const bad[] = {
        "key.cart.save = 0,99\n",
        "key.cart.save = 111,111\n",
        "key.cart.load = -1,113x\n",
        "key.cart.save = 106,-1\nkey.cart.save = 107,-1\n",
        "key.cart.save = 106,-1\nkey.cart.load = 106,107\n",
    };
    for (int i = 0; i < (int)(sizeof bad / sizeof bad[0]); ++i) {
        fixture(bad[i]);
        settings_load(&s);
        assert(!cart_swap(&s, false, CART_SAVE, 0, SDLK_LSHIFT) && errno == EINVAL);
        assert(contains(bad[i]));
    }
    assert(cart_swap(&s, true, CART_LOAD, 0, CART_RT)); // Other device remains independent.
    puts("PASS hidden aliases, invalid input, reserved keys and malformed or ambiguous rows refused");
}

static void fresh_swaps(void) {
    Settings edited, shown;
    for (int action = CART_SAVE; action <= CART_LOAD; ++action) {
        for (int slot = 0; slot < CART_SLOTS; ++slot) {
            fixture("cartridges.volume = 1\n");
            settings_load(&shown);
            edited = shown;
            assert(cart_bind(&edited, false, action, slot, SDLK_K));
            assert(!cart_swap(&shown, false, CART_SAVE, 0, SDLK_RCTRL) && errno == ESTALE);
            assert(cart_action(&shown, false, SDLK_RALT) == CART_SAVE);
            assert(cart_action(&shown, false, SDLK_RCTRL) == CART_LOAD);
            settings_load(&edited);
            assert(cart_binding(&edited, false, action, slot) == SDLK_K);
        }
    }
    fixture("key.up = I,W\n");
    settings_load(&shown);
    fixture("key.up = I,H\n");
    assert(!cart_swap(&shown, false, CART_SAVE, 1, SDLK_I) && errno == ESTALE);
    settings_load(&shown);
    edited = shown;
    assert(cart_bind(&edited, true, CART_SAVE, 0, CART_LT));
    assert(cart_bind(&edited, false, CART_FAST, 0, SDLK_J));
    studio("cartridges.volume", "5");
    assert(cart_swap(&shown, false, CART_SAVE, 1, SDLK_I));
    settings_load(&edited);
    assert(cart_binding(&edited, false, CART_UP, 0) == SDLK_F5);
    assert(cart_binding(&edited, false, CART_UP, 1) == SDLK_H);
    assert(edited.keys[ACT_UP][0] == SDLK_I && edited.cartridges_volume == 5);
    assert(cart_action(&edited, false, SDLK_J) == CART_FAST && cart_action(&edited, true, CART_LT) == CART_SAVE);
    puts("PASS stale source, target and alternate rejected while fresh unrelated Studio edits survived");
}

static void interrupted_swap(void) {
    fixture("# keep before save\n");
    Settings s;
    settings_load(&s);
    struct stat before, after;
    assert(!stat(path, &before));
    pid_t child = fork();
    assert(child >= 0);
    if (!child) {
        struct rlimit cut = {60, 60};
        assert(signal(SIGXFSZ, SIG_IGN) != SIG_ERR && !setrlimit(RLIMIT_FSIZE, &cut));
        assert(!cart_swap(&s, false, CART_SAVE, 0, SDLK_RCTRL));
        assert(cart_action(&s, false, SDLK_RALT) == CART_SAVE);
        assert(cart_action(&s, false, SDLK_RCTRL) == CART_LOAD);
        _exit(0);
    }
    finished(child);
    assert(!stat(path, &after) && before.st_ino == after.st_ino && before.st_size == after.st_size);
    assert(contains("# keep before save\n") && !contains("key.cart."));
    assert(cart_swap(&s, false, CART_SAVE, 0, SDLK_RCTRL));
    assert(contains("key.cart.save") && contains("key.cart.load"));
    puts("PASS interrupted second binding write kept both old shortcuts and the original inode");
}

static void swaps(void) {
    fixture("# unrelated\ncartridges.volume = 2\n");
    Settings s;
    settings_load(&s);
    assert(cart_swap(&s, false, CART_SAVE, 0, SDLK_RCTRL));
    settings_load(&s);
    assert(cart_action(&s, false, SDLK_RCTRL) == CART_SAVE);
    assert(cart_action(&s, false, SDLK_RALT) == CART_LOAD);
    assert(cart_binding(&s, false, CART_SAVE, 1) == SDLK_F5);
    assert(cart_binding(&s, false, CART_LOAD, 1) == SDLK_F9);
    Settings old = s;
    assert(cart_swap(&s, false, CART_SAVE, 1, SDLK_F9));
    assert(!cart_swap(&old, false, CART_LOAD, 0, SDLK_RCTRL) && errno == ESTALE);
    assert(cart_swap(&s, false, CART_LOAD, 0, SDLK_F5));
    assert(cart_swap(&s, true, CART_SAVE, 1, SDL_GAMEPAD_BUTTON_SOUTH));
    settings_load(&s);
    assert(cart_binding(&s, false, CART_LOAD, 1) == SDLK_RALT);
    assert(cart_binding(&s, true, CART_SAVE, 1) == SDL_GAMEPAD_BUTTON_SOUTH);
    assert(cart_binding(&s, true, CART_A, 0) == -1);
    assert(!cart_swap(&s, false, CART_LOAD, 0, SDLK_X) && errno == EINVAL);
    assert(!cart_swap(&s, false, CART_LOAD, 0, SDLK_F5) && errno == EINVAL);
    assert(contains("# unrelated\ncartridges.volume = 2\n"));
    swap_matrix();
    rejected_swaps();
    fresh_swaps();
    interrupted_swap();
    puts("PASS atomic keyboard and gamepad swaps, alternate, same-row, empty-slot and stale edits");
}

int main(void) {
    const char *home = getenv("HOME");
    assert(home && getenv("HYPRBRO_TEST_SANDBOX") && getenv("HYPRBRO_NO_LIVE"));
    assert(snprintf(folder, sizeof folder, "%s/cart-XXXXXX", home) < (int)sizeof folder);
    assert(mkdtemp(folder));
    snprintf(path, sizeof path, "%s/arcade.conf", folder);
    assert(!setenv("ARCADE_CONFIG", path, 1) && SDL_Init(0));
    defaults();
    roundtrip();
    inherited();
    edges();
    concurrent();
    serialized(false);
    serialized(true);
    failures();
    swaps();
    SDL_Quit();
    assert(!unlink(path) && !rmdir(folder));
    return 0;
}
