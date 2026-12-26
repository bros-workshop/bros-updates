// SPDX-License-Identifier: MIT
// Exercise the production event pump, shelf protocol, controls, renderer and shutdown.
#define main arcade_program_main
#include "../src/main.c"
#undef main

#include <assert.h>
#include <errno.h>
#include <glib.h>
#include <sys/resource.h>
#include <sys/wait.h>

static double wall(void) { return SDL_GetTicksNS() / 1e9; }

static double cpu(void) {
    struct timespec t;
    assert(!clock_gettime(CLOCK_PROCESS_CPUTIME_ID, &t));
    return t.tv_sec + t.tv_nsec / 1e9;
}

static void measure(const char *label, double start, double used, int frames) {
    struct rusage ru;
    assert(!getrusage(RUSAGE_SELF, &ru));
    double elapsed = wall() - start;
    printf("%s: %.3fs wall, %.3fs CPU, %.1f%% of one core, %d frames, %.1f fps, %ld KiB peak RSS\n",
           label, elapsed, cpu()-used, 100*(cpu()-used)/elapsed, frames, frames/elapsed, ru.ru_maxrss);
}

static char *digest(const char *path) {
    char *bytes;
    gsize size;
    assert(g_file_get_contents(path, &bytes, &size, NULL));
    char *hash = g_compute_checksum_for_data(G_CHECKSUM_SHA256, (unsigned char *)bytes, size);
    g_free(bytes);
    return hash;
}

// A minimal generated GB program changes the whole palette when A is pressed.
static void gb_test(void) {
    uint8_t cart[32768] = {0};
    const uint8_t entry[] = {0xC3, 0x50, 0x01, 0, 0xCE, 0xED, 0x66, 0x66};
    const uint8_t program[] = {
        0xF3, 0xAF, 0xE0, 0x40,          // DI, LCD off
        0x3E, 0xFF, 0xE0, 0x47,          // black
        0x3E, 0x91, 0xE0, 0x40,          // LCD on
        0x3E, 0x10, 0xE0, 0x00,          // poll buttons
        0xF0, 0x00, 0xCB, 0x47, 0x20, 0xFA,
        0xAF, 0xE0, 0x47, 0x18, 0xFE     // white, loop
    };
    memcpy(cart + 0x100, entry, sizeof entry);
    memcpy(cart + 0x150, program, sizeof program);
    assert(g_file_set_contents("palette.gb", (const char *)cart, sizeof cart, NULL));
    char *hash = digest("palette.gb");
    const char *error;
    Player *p = player_open("palette.gb", hash, "palette.sav", &error);
    assert(p && !error);
    assert(player_frame(p)->width == 160 && player_frame(p)->height == 144);
    assert(fabs(player_until_frame(p) - 70224.0 / 4194304.0) < 1e-8);
    for (int i = 0; i < 5; i++) assert(player_advance(p, player_until_frame(p), 0, NULL));
    uint32_t before = player_frame(p)->pixels[0];
    assert(player_quick_save(p));
    for (int i = 0; i < 5; i++) assert(player_advance(p, player_until_frame(p), PAD_A, NULL));
    assert(player_frame(p)->pixels[0] != before);
    assert(player_quick_load(p) && player_frame(p)->pixels[0] == before);
    player_close(p);
    g_free(hash);
    puts("PASS generated Game Boy palette, A button, timing and quick state");
}

static void mooneye(const char *root, const char *name) {
    char *game = g_build_filename(root, name, "test.gb", NULL);
    char *hash = digest(game);
    const char *error;
    Player *p = player_open(game, hash, "mooneye.sav", &error);
    assert(p && !error);
    const PlayerFrame *f = player_frame(p);
    assert(f->width == 160 && f->height == 144);
    assert(fabs(player_until_frame(p) - 70224.0 / 4194304.0) < 1e-8);
    for (int i = 0; i < 61; i++) assert(player_advance(p, player_until_frame(p), 0, NULL));
    char *path = g_strconcat(name, ".rgb", NULL);
    FILE *fp = fopen(path, "wb");
    assert(fp);
    for (unsigned y = 0; y < f->height; y++)
        for (unsigned x = 0; x < f->width; x++)
            assert(fwrite(&f->pixels[y*PLAYER_STRIDE+x], 1, 3, fp) == 3);
    assert(fclose(fp) == 0);
    assert(player_quick_save(p) && player_quick_load(p));
    player_close(p);
    g_free(path);
    g_free(hash);
    g_free(game);
}

static int samples, audible;
static void sound(const int16_t *pcm, int n) {
    samples += n;
    for (int i = 0; i < n; i++) audible += pcm[2*i] != 0 && pcm[2*i+1] != 0;
}

static uint32_t pixel(const Player *p, int x, int y) {
    return player_frame(p)->pixels[y*PLAYER_STRIDE+x] & 0xffffff;
}

static void core_test(void) {
    char *hash = digest("beacon.gba");
    const char *error;
    assert(!player_open("beacon.gba", "wrong", "test.sav", &error) && error);
    assert(!symlink("beacon.gba", "bad.sav"));
    assert(!player_open("beacon.gba", hash, "bad.sav", &error) && error);
    Player *p = player_open("beacon.gba", hash, "test.sav", &error);
    assert(p && !error);
    assert(!player_open("beacon.gba", hash, "test.sav", &error) && error);
    assert(!player_quick_load(p));
    double period = player_until_frame(p);
    assert(fabs(period - 280896.0/16777216.0) < 1e-8);
    double t = wall(), u = cpu();
    for (int i = 0; i < 600; i++) assert(player_advance(p, period, 0, sound));
    measure("GBA unthrottled core", t, u, 600);
    printf("Stereo samples %d, audible %d, expected %.1f\n", samples, audible, PLAYER_RATE*600*period);
    assert(abs(samples - (int)(PLAYER_RATE*600*period)) < 1000 && audible > 100);
    const PlayerFrame *f = player_frame(p);
    assert(f->width == 240 && f->height == 160);
    assert(player_quick_save(p));
    PlayerFrame saved = *f;
    for (int i = 0; i < 75; i++) assert(player_advance(p, period, PAD_RIGHT, NULL));
    assert(memcmp(f, &saved, sizeof saved));
    assert(player_quick_load(p) && !memcmp(f, &saved, sizeof saved));
    assert(player_advance(p, period, 0, NULL));
    assert(!memcmp(f, &saved, sizeof saved));
    FILE *file = fopen("test.sav.quick", "r+b");
    assert(file && !fseek(file, -1, SEEK_END));
    int byte = fgetc(file);
    assert(!fseek(file, -1, SEEK_END) && fputc(byte ^ 1, file) != EOF && !fclose(file));
    assert(!player_quick_load(p));
    assert(!memcmp(f, &saved, sizeof saved));
    assert(!truncate("test.sav.quick", 7) && !player_quick_load(p));
    player_close(p);
    g_free(hash);
    puts("PASS sound, timing, save lock, checksum mismatch, quick save and corruption checks");
}

static void clock_test(void) {
    const char *error;
    char *hash = digest("clock.gba");
    Player *p = player_open("clock.gba", hash, "clock.sav", &error);
    assert(p && !error);
    for (int i = 0; i < 260; i++)
        assert(player_advance(p, player_until_frame(p), PAD_RIGHT | PAD_A, NULL));
    assert(pixel(p, 31, 52) == 0x311010);
    assert(player_quick_save(p));
    player_close(p);
    char *data;
    gsize size;
    assert(g_file_get_contents("clock.sav", &data, &size, NULL));
    printf("Clock save %zu bytes, first byte %02x\n", size, (unsigned char)data[0]);
    assert(size == 131072+16 && data[0] == 0x42);
    g_free(data);
    p = player_open("clock.gba", hash, "clock.sav", &error);
    assert(p && !error);
    for (int i = 0; i < 6; i++) assert(player_advance(p, player_until_frame(p), 0, NULL));
    assert(pixel(p, 0, 0) == 0x7bff00);
    player_close(p);
    g_free(hash);
    assert(!rename("clock.sav.quick", "test.sav.quick"));
    hash = digest("beacon.gba");
    p = player_open("beacon.gba", hash, "test.sav", &error);
    assert(p && !error && !player_quick_load(p));
    player_close(p);
    g_free(hash);
    puts("PASS flash, clock footer, relaunch and wrong-edition rejection");
}

static void key(SDL_Keycode k, bool down) {
    SDL_Event e = {.key = {.type = down ? SDL_EVENT_KEY_DOWN : SDL_EVENT_KEY_UP,
                           .key = k, .scancode = SDL_GetScancodeFromKey(k, NULL), .down = down}};
    assert(SDL_PushEvent(&e));
}

static void tap(SDL_Keycode k) { key(k, true); key(k, false); }

static void button(int b, bool down) {
    SDL_Event e = {.gbutton = {.type = down ? SDL_EVENT_GAMEPAD_BUTTON_DOWN : SDL_EVENT_GAMEPAD_BUTTON_UP,
                               .button = b, .down = down}};
    assert(SDL_PushEvent(&e));
}

static void post_event(Uint32 type) {
    SDL_Event e = {.type = type};
    assert(SDL_PushEvent(&e));
}

static void capture(App *a, const char *name) {
    if (!getenv("CAPTURE_DIR")) return;
    char *path = g_build_filename(getenv("CAPTURE_DIR"), name, NULL);
    render(a);
    assert(gfx_save_png(a->g, path));
    g_free(path);
}

static void ready(App *a, double *last) {
    double t = wall();
    while (!a->shelf.count) {
        app_frame(a, last, false, false);
        assert(wall() - t < 8 && a->shelf.stage != CART_ERROR);
    }
    assert(a->shelf.count == 1 && a->shelf.items[0].local);
}

static void finger(SDL_EventType type, int id, float x) {
    SDL_Event e = {.tfinger = {.type=type, .touchID=7, .fingerID=id, .x=x, .y=.5f}};
    assert(SDL_PushEvent(&e));
}

static void pointer(SDL_EventType type, float x, float y) {
    SDL_Event e = {.type=type};
    if (type == SDL_EVENT_MOUSE_MOTION) {
        e.motion.x=x;
        e.motion.y=y;
    } else {
        e.button.button=SDL_BUTTON_LEFT;
        e.button.down=type == SDL_EVENT_MOUSE_BUTTON_DOWN;
        e.button.x=x;
        e.button.y=y;
    }
    assert(SDL_PushEvent(&e));
}

static void click_at(float x, float y) {
    pointer(SDL_EVENT_MOUSE_BUTTON_DOWN,x,y);
    pointer(SDL_EVENT_MOUSE_BUTTON_UP,x,y);
}

static void settle(App *a, double *last, int page) {
    double start=wall();
    do {
        app_frame(a,last,false,false);
        assert(wall()-start < 8 && a->scr == SCR_LAUNCH && a->chan_t0 < 0);
    } while (a->pages.held || a->pages.position != page || a->counting);
    assert(!a->shelf.worker && a->pages.target == page);
    if (page) assert(a->counted && a->ready_games == 1);
}

static void shelf_back(App *a, double *last) {
    app_frame(a,last,false,false);
    assert(a->scr==SCR_CARTRIDGES);
    ready(a,last);
    SDL_KeyboardEvent repeat = {.down=true, .repeat=true, .key=SDLK_RETURN};
    on_key(a,&repeat);
    assert(a->shelf.stage==CART_BROWSE);
    // Fill a second page without loading or launching any other cartridges.
    a->shelf.count=9;
    SDL_KeyboardEvent page = {.down=true, .key=SDLK_PAGEDOWN};
    on_key(a,&page);
    assert(a->shelf.selected==6 && shelf_hit(&a->shelf,320,340)==6);
    on_mouse(a,1400*U(a),170*U(a),true);
    assert(!a->shelf.selected && a->shelf.stage==CART_BROWSE);
    a->shelf.count=1;
    a->shelf.stage=CART_ERROR;
    a->shelf.retry=true;
    SDL_strlcpy(a->shelf.requested,"a-different-game",sizeof a->shelf.requested);
    act(a,ACT_A);
    assert(a->shelf.stage==CART_ERROR);
    act(a,ACT_B);
    assert(a->shelf.stage==CART_BROWSE && !a->shelf.retry && !a->shelf.requested[0]);
    tap(SDLK_ESCAPE);
    app_frame(a,last,false,false);
    assert(a->scr==SCR_LAUNCH && a->pages.target==1 && a->pages.position==1);
    assert(!a->shelf.worker && a->ready_games==1 && !a->saved_game);
}

static void launcher_test(App *a, double *last) {
    Pages p={0};
    pages_begin(&p,.9f,1);
    pages_drag(&p,.72f,1.06);
    assert(pages_offset(&p,false) > .17f && pages_offset(&p,true)==0);
    assert(!pages_release(&p,1.07,true) && p.target==1); // a quick, short flick
    pages_tick(&p,1./15,1.14,true);
    assert(pages_fade(&p,true)>.99f && pages_offset(&p,true)==1);
    pages_tick(&p,.1,1.24,true);
    assert(p.position==1 && pages_fade(&p,true)==0);
    pages_begin(&p,.1f,2);
    pages_drag(&p,.35f,2.1);
    assert(!pages_release(&p,2.4,false) && p.target==1); // paused before letting go
    pages_tick(&p,.05,2.45,false);
    assert(p.position>.75f && p.position<1);

    render(a);
    int w,h;
    SDL_GetWindowSize(a->win,&w,&h);
    float u=U(a)/SDL_GetWindowPixelDensity(a->win), y=h/2.f+40*u;
    // A drag that starts and ends on different game cards must not play either game.
    pointer(SDL_EVENT_MOUSE_BUTTON_DOWN,w*.87f,y);
    pointer(SDL_EVENT_MOUSE_MOTION,w*.46f,y);
    app_frame(a,last,false,false);
    assert(a->pages.held && fabsf(pages_offset(&a->pages,false)-.41f)<.001f);
    pointer(SDL_EVENT_MOUSE_BUTTON_UP,w*.46f,y);
    settle(a,last,1);
    click_at(w/2.f,y);
    shelf_back(a,last);
    click_at(29*u,y);
    settle(a,last,0);

    finger(SDL_EVENT_FINGER_DOWN,11,.8f);
    finger(SDL_EVENT_FINGER_DOWN,12,.9f);
    finger(SDL_EVENT_FINGER_MOTION,11,.4f);
    finger(SDL_EVENT_FINGER_MOTION,12,.42f);
    app_frame(a,last,false,false);
    assert(a->nfingers==2 && fabsf(pages_offset(&a->pages,false)-.44f)<.001f);
    finger(SDL_EVENT_FINGER_UP,11,.4f);
    finger(SDL_EVENT_FINGER_UP,12,.42f);
    settle(a,last,1);
    click_at(w/2.f-17*u,dots_y(a)/SDL_GetWindowPixelDensity(a->win));
    settle(a,last,0);
    click_at(w/2.f+17*u,dots_y(a)/SDL_GetWindowPixelDensity(a->win));
    settle(a,last,1);
    SDL_Event wheel={.wheel={.type=SDL_EVENT_MOUSE_WHEEL,.x=-w*.6f/40}};
    assert(SDL_PushEvent(&wheel));
    settle(a,last,0);

    a->reduced=true;
    click_at(w-29*u,y);
    settle(a,last,1);
    tap(SDLK_RETURN);
    shelf_back(a,last);
    tap(SDLK_LEFT);
    settle(a,last,0);
    assert(a->sel == NGAMES-1 && GAMES[a->sel] == &GAME_SURVIVORS);
    tap(SDLK_RIGHT);
    settle(a,last,1);
    button(SDL_GAMEPAD_BUTTON_DPAD_LEFT,true);
    button(SDL_GAMEPAD_BUTTON_DPAD_LEFT,false);
    settle(a,last,0);
    button(SDL_GAMEPAD_BUTTON_DPAD_RIGHT,true);
    button(SDL_GAMEPAD_BUTTON_DPAD_RIGHT,false);
    settle(a,last,1);
    button(SDL_GAMEPAD_BUTTON_SOUTH,true);
    button(SDL_GAMEPAD_BUTTON_SOUTH,false);
    shelf_back(a,last);
    a->reduced=false;
    a->scr_t0=a->pages.changed=a->now-5;
    a->preview_until=0;
    assert(!app_frame(a,last,false,false)); // the settled page sleeps without a swap
    tap(SDLK_LEFT);
    settle(a,last,0);
    assert(!a->game && !a->shelf.worker);
    assert(SDL_ScreenSaverEnabled()); // an open launcher does not keep the computer awake
    printf("PASS one-to-one drag and two-finger swipe, flick, wheel, dots, arrows, fade, keyboard, gamepad, one ready, Esc and idle\n");
}

static void launch(App *a, double *last) {
    ready(a, last);
    // Click the first tile using its actual window coordinates. No preparation prompt.
    float u = U(a) / SDL_GetWindowPixelDensity(a->win);
    SDL_Event click = {.button = {.type = SDL_EVENT_MOUSE_BUTTON_DOWN, .button = SDL_BUTTON_LEFT,
                                  .x = 320*u, .y = 340*u, .down = true}};
    assert(SDL_PushEvent(&click));
    double t = wall();
    while (a->scr != SCR_HANDHELD) {
        app_frame(a, last, false, false);
        assert(wall() - t < 8 && a->shelf.stage != CART_ERROR);
    }
    assert(!a->shelf.worker && a->hh.player);
    for (int i = 0; i < 6; i++) app_frame(a, last, false, false);
    assert(!SDL_ScreenSaverEnabled()); // a game being played does, also with a gamepad
    assert(glGetError() == GL_NO_ERROR);
}

static void display_test(App *a) {
    int w, h;
    // SDL offscreen creates a fixed-size EGL surface. Start at an odd size.
    render(a);
    assert(SDL_GetWindowSizeInPixels(a->win, &w, &h) && w == 1001 && h == 677);
    uint32_t *screen = calloc((size_t)w*h, 4);
    assert(screen);
    glReadPixels(0, 0, w, h, GL_RGBA, GL_UNSIGNED_BYTE, screen);
    assert(glGetError() == GL_NO_ERROR);
    const PlayerFrame *f = player_frame(a->hh.player);
    int left = (w-240*4)/2, top = (h-160*4)/2;
    for (int y = 0; y < h; y++) {
        for (int x = 0; x < w; x++) {
            uint32_t expected = 0;
            if (x >= left && x < left+960 && y >= top && y < top+640)
                expected = f->pixels[(y-top)/4*PLAYER_STRIDE + (x-left)/4];
            uint32_t actual = screen[(h-1-y)*w+x] & 0xffffff;
            if (actual != (expected & 0xffffff)) {
                fprintf(stderr, "pixel %d,%d expected %06x got %06x\n", x, y, expected & 0xffffff, actual);
                abort();
            }
        }
    }
    a->set.crt = CRT_FULL;
    render(a);
    uint32_t *crt = calloc((size_t)w*h, 4);
    assert(crt);
    glReadPixels(0, 0, w, h, GL_RGBA, GL_UNSIGNED_BYTE, crt);
    assert(glGetError() == GL_NO_ERROR && memcmp(crt, screen, (size_t)w*h*4));
    free(crt);
    free(screen);
    a->set.crt = CRT_OFF;
    SDL_KeyboardEvent toggle = {.down=true, .key=SDLK_F11};
    on_key(a, &toggle);
    SDL_SyncWindow(a->win);
    assert(a->set.fullscreen && (SDL_GetWindowFlags(a->win) & SDL_WINDOW_FULLSCREEN));
    on_key(a, &toggle);
    SDL_SyncWindow(a->win);
    assert(!a->set.fullscreen && !(SDL_GetWindowFlags(a->win) & SDL_WINDOW_FULLSCREEN));
    assert(SDL_GetWindowSizeInPixels(a->win, &w, &h) && w == 1001 && h == 677);
    puts("PASS exact 4x scaling, odd letterbox, CRT and F11 fullscreen round trip");
}

static int ship_x(const Player *p) {
    // The 6-pixel cockpit is the only object on this row with this color.
    for (int x = 0; x < 240; x++) if (pixel(p, x, 83) == 0x632108) return x;
    return -1;
}

static void speed_test(App *a) {
    double dt = 280896.0 / 16777216.0;
    int x = ship_x(a->hh.player);
    assert(x >= 0);
    SDL_KeyboardEvent shift = {.down=true, .key=SDLK_LSHIFT, .scancode=SDL_SCANCODE_LSHIFT};
    on_pad_button(a, 0, SDL_GAMEPAD_BUTTON_DPAD_RIGHT, true);
    on_key(a, &shift);
    assert(a->hh.input.fast);
    update(a, dt, false);
    assert(ship_x(a->hh.player) == x + 3);
    on_pad_axis(a, 1, SDL_GAMEPAD_AXIS_RIGHT_TRIGGER, .9f);
    shift.down = false;
    on_key(a, &shift);
    assert(a->hh.input.fast);
    update(a, dt, false);
    assert(ship_x(a->hh.player) == x + 6);
    on_pad_axis(a, 1, SDL_GAMEPAD_AXIS_RIGHT_TRIGGER, .1f);
    assert(!a->hh.input.fast);
    update(a, dt, false);
    assert(ship_x(a->hh.player) == x + 7);
    on_pad_button(a, 0, SDL_GAMEPAD_BUTTON_DPAD_RIGHT, false);
    on_pad_axis(a, 0, SDL_GAMEPAD_AXIS_LEFTX, -.8f);
    on_pad_axis(a, 0, SDL_GAMEPAD_AXIS_LEFTY, -.7f);
    assert(handheld_keys(&a->hh.input) == (PAD_LEFT | PAD_UP));
    on_pad_axis(a, 0, SDL_GAMEPAD_AXIS_LEFTX, 0);
    on_pad_axis(a, 0, SDL_GAMEPAD_AXIS_LEFTY, 0);
    update(a, dt, false);
    assert(!handheld_keys(&a->hh.input));
    puts("PASS exact 3x Shift and trigger speed, release to 1x, diagonal stick");
}

// Exercise the same events as a real cartridge, including a layout where
// the physical Right Alt key produces the AltGr keysym.
static void quick_tap_test(App *a) {
    SDL_KeyboardEvent alt = {.key=SDLK_MODE, .scancode=SDL_SCANCODE_RALT, .down=true, .mod=SDL_KMOD_MODE};
    SDL_KeyboardEvent ctrl = {.key=SDLK_RCTRL, .scancode=SDL_SCANCODE_RCTRL, .down=true, .mod=SDL_KMOD_RCTRL};
    SDL_KeyboardEvent letter = {.key=SDLK_C, .scancode=SDL_SCANCODE_C, .down=true};
    a->hh.notice=NULL;
    on_key(a,&alt);
    assert(!a->hh.notice);
    alt.down=false;
    on_key(a,&alt);
    assert(!strcmp(a->hh.notice,"Quick save ready"));
    a->hh.notice=NULL;
    on_key(a,&ctrl);
    ctrl.repeat=true;
    on_key(a,&ctrl);
    ctrl.repeat=false;
    assert(!a->hh.notice);
    on_key(a,&letter);
    letter.down=false;
    on_key(a,&letter);
    ctrl.down=false;
    on_key(a,&ctrl);
    assert(!a->hh.notice);
    ctrl.down=true;
    on_key(a,&ctrl);
    ctrl.down=false;
    on_key(a,&ctrl);
    assert(!strcmp(a->hh.notice,"Quick save loaded"));
    assert(cart_bind(&a->set,true,CART_LOAD,0,CART_LT));
    on_pad_axis(a,0,SDL_GAMEPAD_AXIS_LEFT_TRIGGER,.7f);
    assert(!strcmp(a->hh.notice,"Quick save loaded"));
    a->hh.notice=NULL;
    for (int i=0;i<12;i++) on_pad_axis(a,0,SDL_GAMEPAD_AXIS_LEFT_TRIGGER,.8f+i*.01f);
    assert(!a->hh.notice);
    on_pad_axis(a,0,SDL_GAMEPAD_AXIS_LEFT_TRIGGER,.1f);
    on_pad_axis(a,0,SDL_GAMEPAD_AXIS_LEFT_TRIGGER,.9f);
    assert(a->hh.notice && !strcmp(a->hh.notice,"Quick save loaded"));
    on_pad_axis(a,0,SDL_GAMEPAD_AXIS_LEFT_TRIGGER,0);
    assert(cart_reset(&a->set,true));
    a->hh.notice=NULL;
    puts("PASS physical AltGr tap, Right Ctrl tap, Ctrl+C cancellation and held load trigger");
}

static void controls_test(App *a, double *last) {
    assert(a->scr==SCR_KEYS);
    PlayerFrame frozen=*player_frame(a->hh.player);
    int oldkeys[ACT_COUNT][KEYS_PER_ACT];
    memcpy(oldkeys,a->set.keys,sizeof oldkeys);
    controls_device(a,false);
    capture(a,"keyboard.png");
    tap(SDLK_RETURN);
    app_frame(a,last,false,false);
    assert(a->keys_capture && a->menu_sel==CART_SAVE);
    capture(a,"capture.png");
    tap(SDLK_RCTRL);
    app_frame(a,last,false,false);
    assert(!a->keys_capture && strstr(a->controls_note,"Quick load"));
    assert(cart_action(&a->set,false,SDLK_RCTRL)==CART_LOAD);
    capture(a,"conflict.png");
    assert(a->swap_pending && a->controls_error && strstr(a->controls_note,"Right Ctrl"));
    tap(SDLK_ESCAPE);
    app_frame(a,last,false,false);
    assert(!a->swap_pending && !a->keys_capture && cart_action(&a->set,false,SDLK_RALT)==CART_SAVE);
    tap(SDLK_RETURN);
    tap(SDLK_RCTRL);
    tap(SDLK_RETURN);
    app_frame(a,last,false,false);
    assert(!a->controls_error && !a->swap_pending && cart_action(&a->set,false,SDLK_RALT)==CART_LOAD);
    assert(cart_action(&a->set,false,SDLK_RCTRL)==CART_SAVE);
    capture(a,"swapped.png");
    tap(SDLK_RETURN);
    tap(SDLK_RALT);
    tap(SDLK_RETURN);
    app_frame(a,last,false,false);
    assert(cart_action(&a->set,false,SDLK_RCTRL)==CART_LOAD);
    assert(cart_action(&a->set,false,SDLK_RALT)==CART_SAVE);
    tap(SDLK_RETURN);
    tap(SDLK_F6);
    app_frame(a,last,false,false);
    assert(cart_action(&a->set,false,SDLK_F6)==CART_SAVE);
    assert(cart_action(&a->set,false,SDLK_RALT)<0);
    assert(cart_action(&a->set,false,SDLK_F5)==CART_SAVE);
    tap(SDLK_RIGHT);
    tap(SDLK_DELETE);
    app_frame(a,last,false,false);
    assert(cart_action(&a->set,false,SDLK_F5)<0);
    tap(SDLK_TAB);
    app_frame(a,last,false,false);
    assert(a->controls_pad && !a->keys_capture);
    button(SDL_GAMEPAD_BUTTON_SOUTH,true);
    button(SDL_GAMEPAD_BUTTON_SOUTH,false);
    button(SDL_GAMEPAD_BUTTON_WEST,true);
    button(SDL_GAMEPAD_BUTTON_WEST,false);
    app_frame(a,last,false,false);
    assert(cart_action(&a->set,true,SDL_GAMEPAD_BUTTON_WEST)==CART_SAVE);
    capture(a,"controller.png");
    float u=U(a), ox=(gfx_w(a->g)-CT_W*u)/2, oy=(gfx_h(a->g)-CT_H*u)/2;
    click_at(ox+(CT_LEFT+CT_COL+30)*u,oy+(CT_FIRST+CT_STEP+10)*u);
    app_frame(a,last,false,false);
    assert(a->menu_sel==CART_LOAD && a->controls_slot==1 && a->keys_capture);
    on_pad_axis(a,1,SDL_GAMEPAD_AXIS_LEFT_TRIGGER,.75f);
    assert(!a->keys_capture && cart_binding(&a->set,true,CART_LOAD,1)==CART_LT);
    controls_choose(a,CT_RESET,0);
    act(a,ACT_A);
    assert(a->reset_pending);
    capture(a,"reset.png");
    act(a,ACT_B);
    assert(!a->reset_pending && cart_action(&a->set,true,CART_LT)==CART_LOAD);
    act(a,ACT_A);
    act(a,ACT_A);
    assert(cart_action(&a->set,true,CART_LT)<0 && cart_action(&a->set,false,SDLK_F6)==CART_SAVE);
    controls_device(a,false);
    controls_choose(a,CT_RESET,0);
    act(a,ACT_A);
    act(a,ACT_A);
    assert(cart_action(&a->set,false,SDLK_RALT)==CART_SAVE);
    assert(cart_action(&a->set,false,SDLK_F5)==CART_SAVE);
    assert(!memcmp(oldkeys,a->set.keys,sizeof oldkeys));
    assert(!memcmp(&frozen,player_frame(a->hh.player),sizeof frozen));
    puts("PASS control editor, duplicate refusal, cancel, clear, alternate, pad, mouse, reset and frozen game");
}

static void window_test(void) {
    App state = {.chan_t0=-1, .chan_target=-1, .running=true, .focused=true, .visible=true};
    App *a = &state;
    store_set_readonly(true);
    settings_default(&a->set);
    a->set.sound = true;
    a->set.volume = 3;
    a->set.crt = CRT_OFF;
    assert(SDL_SetHintWithPriority(SDL_HINT_AUDIO_DRIVER, "dummy", SDL_HINT_OVERRIDE));
    assert(init_gl_window(a, 1001, 677, true));
    assert(!strcmp(SDL_GetCurrentVideoDriver(), "offscreen"));
    char fb[1100];
    a->g = gfx_create(font_dir(fb, sizeof fb));
    assert(a->g);
    apply_palette(a);
    game_audio(a, false);
    assert(!strcmp(SDL_GetCurrentAudioDriver(), "dummy"));
    printf("Offscreen graphics: %s\n", glGetString(GL_RENDERER));
    double last = wall();
    a->now = last;
    launcher_test(a, &last);
    tap(SDLK_C);
    launch(a, &last);
    assert(a->scr == SCR_HANDHELD);
    a->set.crt = CRT_OFF;
    a->set.sound = true;
    game_audio(a, false);
    a->hh.notice = NULL;
    capture(a, "start.png");
    display_test(a);
    speed_test(a);
    quick_tap_test(a);
    uint32_t initial = pixel(a->hh.player, 31, 52);
    assert(initial && initial != 0x311010);
    a->set.keys[ACT_RIGHT][0] = SDLK_J;
    key(SDLK_J, true);
    double t = wall(), u = cpu();
    int frames = 0;
    while (wall() - t < 2.1) frames += app_frame(a, &last, false, false);
    measure("Window 1001x677 CRT off", t, u, frames);
    key(SDLK_J, false);
    tap(SDLK_F5);
    app_frame(a, &last, false, false);
    assert(!strcmp(a->hh.notice, "Quick save ready"));
    button(SDL_GAMEPAD_BUTTON_NORTH, true);
    button(SDL_GAMEPAD_BUTTON_NORTH, false);
    app_frame(a, &last, false, false);
    assert(a->scr == SCR_HANDHELD_PAUSE);
    capture(a, "pause.png");
    PlayerFrame frozen = *player_frame(a->hh.player);
    frames = 0;
    t = wall(); u = cpu();
    while (wall() - t < 1.9) frames += app_frame(a, &last, false, false);
    measure("Window paused", t, u, frames);
    assert(SDL_ScreenSaverEnabled());
    assert(!memcmp(&frozen, player_frame(a->hh.player), sizeof frozen));
    tap(SDLK_UP);
    tap(SDLK_UP);
    tap(SDLK_RETURN);
    app_frame(a, &last, false, false);
    assert(a->scr == SCR_SETTINGS && a->back_scr == SCR_HANDHELD_PAUSE);
    assert(a->audio_on);
    assert(settings_count(a) == CART_NSET && a->menu_sel == CART_SOUND_ROW);
    Row rows[NSET];
    settings_rows(a, rows);
    for (int i = 0; i < settings_count(a); i++) {
        assert(!strstr(rows[i].label, "Survivors") && !strstr(rows[i].label, "Damage"));
        assert(!rows[i].help || !strstr(rows[i].help, "Survivors"));
    }
    assert(!strcmp(rows[CART_SOUND_ROW].label, "Cartridge sound"));
    assert(!strcmp(rows[CART_VOLUME_ROW].label, "Cartridge volume"));
    a->scr_t0 = a->now - 2;
    capture(a, "cartridge-settings.png");
    char *settings_dir = g_dir_make_tmp("arcade-sound-XXXXXX",NULL);
    assert(settings_dir);
    char *sound_config = g_build_filename(settings_dir,"arcade.conf",NULL);
    assert(g_setenv("ARCADE_CONFIG",sound_config,TRUE));
    store_set_readonly(false);
    a->menu_sel=CART_VOLUME_ROW;
    settings_change(a,CART_VOLUME_ROW,1);
    settings_change(a,CART_VOLUME_ROW,1);
    Settings saved;
    settings_load(&saved);
    assert(a->set.cartridges_volume==5 && saved.cartridges_volume==5 && a->audio_on);
    capture(a, "volume-five.png");
    settings_change(a,CART_VOLUME_ROW,-1);
    settings_change(a,CART_VOLUME_ROW,-1);
    store_set_readonly(true);
    assert(!unlink(sound_config) && !rmdir(settings_dir));
    g_unsetenv("ARCADE_CONFIG");
    g_free(sound_config);
    g_free(settings_dir);
    a->menu_sel=CART_SOUND_ROW;
    bool old_sound = a->set.sound, old_survivors = a->set.survivors_sound;
    settings_change(a, 2, 1);
    assert(!a->audio_on && !a->set.cartridges_sound);
    assert(a->set.sound == old_sound && a->set.survivors_sound == old_survivors);
    settings_change(a, 2, 1);
    assert(a->audio_on);
    int old_volume = a->set.volume;
    a->set.cartridges_volume = 3;
    settings_change(a, 3, -1);
    assert(a->set.cartridges_volume == 2 && a->set.volume == old_volume);
    settings_change(a,CART_VOLUME_ROW,-1);
    settings_change(a,CART_VOLUME_ROW,-1);
    assert(!a->audio_on && !a->set.cartridges_volume && !cartridge_audio_error(a));
    settings_change(a,CART_SOUND_ROW,1);
    assert(a->audio_on && a->set.cartridges_volume==3);
    a->menu_sel = CART_NSET-2;
    act(a, ACT_A);
    assert(a->scr == SCR_KEYS);
    controls_test(a,&last);
    act(a, ACT_B);
    assert(a->scr == SCR_SETTINGS && a->menu_sel == CART_NSET-2);
    act(a, ACT_DOWN);
    act(a, ACT_DOWN);
    assert(a->menu_sel == 0);
    act(a, ACT_UP);
    assert(a->menu_sel == CART_NSET-1);
    tap(SDLK_ESCAPE);
    app_frame(a, &last, false, false);
    assert(a->scr == SCR_HANDHELD_PAUSE);
    tap(SDLK_ESCAPE);
    app_frame(a, &last, false, false);
    assert(a->scr == SCR_HANDHELD);
    button(SDL_GAMEPAD_BUTTON_DPAD_RIGHT, true);
    button(SDL_GAMEPAD_BUTTON_SOUTH, true);
    t = wall();
    while (pixel(a->hh.player, 31, 52) != 0x311010) {
        app_frame(a, &last, false, false);
        assert(wall() - t < 7);
    }
    button(SDL_GAMEPAD_BUTTON_DPAD_RIGHT, false);
    button(SDL_GAMEPAD_BUTTON_SOUTH, false);
    app_frame(a, &last, false, false);
    a->hh.notice = NULL;
    capture(a, "finish.png");
    printf("PASS Beacon Run reached finish in the Arcade window\n");
    a->set.crt = CRT_MEDIUM;
    capture(a, "crt.png");
    tap(SDLK_F9);
    app_frame(a, &last, false, false);
    assert(!strcmp(a->hh.notice, "Quick save loaded") && pixel(a->hh.player, 31, 52) == initial);
    key(SDLK_RCTRL,true);
    post_event(SDL_EVENT_WINDOW_FOCUS_LOST);
    app_frame(a, &last, false, false);
    assert(!a->quick_tap);
    assert(a->scr == SCR_HANDHELD_PAUSE && !a->focused);
    post_event(SDL_EVENT_WINDOW_FOCUS_GAINED);
    key(SDLK_RCTRL,false);
    app_frame(a, &last, false, false);
    assert(!a->hh.notice);
    assert(a->scr == SCR_HANDHELD_PAUSE && a->focused);
    tap(SDLK_UP);
    tap(SDLK_RETURN);
    app_frame(a, &last, false, false);
    assert(a->scr == SCR_CARTRIDGES && !a->hh.player);
    char *path = g_build_filename(g_get_home_dir(), "Documents/BrOS Arcade/Saves/beacon.sav", NULL);
    char *data;
    gsize size;
    assert(g_file_get_contents(path, &data, &size, NULL) && size == 32768 && data[0] == 0x42);
    g_free(data);
    g_free(path);
    ready(a, &last);
    assert(a->shelf.saved);
    launch(a, &last);
    assert(pixel(a->hh.player, 0, 0) == 0x7bff00); // The cartridge read its saved win flag.
    tap(SDLK_F9);
    app_frame(a, &last, false, false);
    assert(!strcmp(a->hh.notice, "Quick save loaded") && pixel(a->hh.player, 31, 52) == initial);
    puts("PASS one-click local ZIP import, patch, launch and quick load after relaunch");
    post_event(SDL_EVENT_QUIT);
    app_frame(a, &last, false, false);
    assert(!a->running);
    app_close(a);
    assert(waitpid(-1, NULL, WNOHANG) == -1 && errno == ECHILD);
    puts("PASS focus, resume, gamepad, persistent save, relaunch and shutdown");
}

static void attract_test(void) {
    App a = {.attract=true, .attract_seed=7, .running=true, .focused=true, .visible=true,
             .chan_t0=-1, .chan_target=-1};
    store_set_readonly(true);
    settings_default(&a.set);
    assert(g_file_set_contents("deck.json", "{\"name\":\"hackerman\"}", -1, NULL));
    g_setenv("HYPRBRO_DECK", "deck.json", TRUE);
    assert(init_gl_window(&a, 640, 680, false));
    char fb[1100];
    a.g = gfx_create(font_dir(fb, sizeof fb));
    reload_env(&a);
    start_game(&a, find_game("survivors"));
    Survivors *s = a.game;
    assert(s->world == SV_CODE && s->foes && s->clock);
    assert(dctx(&a, false).exhibit && !dctx(&a, true).exhibit);
    SvPoint start = s->pos;
    int score = s->score, xp = s->xp, level = s->level;
    game_ticks(&a, 480, true);
    assert(s->score > score && (s->xp != xp || s->level > level));
    printf("Hackerman 4s: score %d -> %d, XP %d -> %d, foes %d\n", score, s->score, xp, s->xp, s->foes);
    s->outcome = -1;
    s->ending = 100;
    update(&a, 0, false);
    s = a.game;
    assert(s->pos.x == start.x && s->pos.y == start.y && s->score == score);
    int ticks = s->clock;
    post_event(SDL_EVENT_WINDOW_FOCUS_LOST);
    tap(SDLK_F11);
    tap(SDLK_M);
    double last = wall() - .05;
    assert(app_frame(&a, &last, false, false));
    assert(!a.focused && !a.set.fullscreen && a.scr == SCR_PLAY && s->clock > ticks);
    assert(!a.audio_on && !SDL_WasInit(SDL_INIT_AUDIO | SDL_INIT_GAMEPAD));
    tap(SDLK_ESCAPE);
    app_frame(&a, &last, false, false);
    assert(!a.running);
    app_close(&a);
    puts("PASS seeded, silent, unfocused Survivors window and automatic replay");
}

// A wireless controller that dies mid-run must not cost the run. One nobody is playing with changes nothing.
static void pad_drop_test(void) {
    App a = {.running=true, .focused=true, .visible=true, .chan_t0=-1, .chan_target=-1};
    store_set_readonly(true);
    settings_default(&a.set);
    assert(init_gl_window(&a, 640, 480, true));
    assert(SDL_InitSubSystem(SDL_INIT_GAMEPAD));
    char fb[1100];
    a.g = gfx_create(font_dir(fb, sizeof fb));
    apply_palette(&a);
    SDL_VirtualJoystickDesc desc;
    SDL_INIT_INTERFACE(&desc);
    desc.type = SDL_JOYSTICK_TYPE_GAMEPAD;
    desc.naxes = SDL_GAMEPAD_AXIS_COUNT;
    desc.nbuttons = SDL_GAMEPAD_BUTTON_COUNT;
    double last = wall();
    for (int keyboard = 0; keyboard < 2; keyboard++) {
        SDL_JoystickID id = SDL_AttachVirtualJoystick(&desc);
        assert(id);
        app_frame(&a, &last, false, false);
        assert(a.pads[0]);
        start_game(&a, find_game("grind"));
        assert(a.scr == SCR_PLAY);
        SDL_Joystick *stick = SDL_GetGamepadJoystick(a.pads[0]);
        assert(SDL_SetJoystickVirtualButton(stick, SDL_GAMEPAD_BUTTON_DPAD_UP, true));
        app_frame(&a, &last, false, false);
        if (keyboard) { tap(SDLK_UP); app_frame(&a, &last, false, false); }
        assert(a.scr == SCR_PLAY);
        assert(SDL_DetachVirtualJoystick(id));
        app_frame(&a, &last, false, false);
        assert(!a.pads[0]);
        assert(a.scr == (keyboard ? SCR_PLAY : SCR_PAUSE));
    }
    app_close(&a);
    puts("PASS a controller that drops out pauses the run it was steering");
}

int main(int argc, char **argv) {
    assert(argc == 1 || argc == 2);
    shelf_worker = ARCADE_TEST_WORKER;
    setbuf(stdout, NULL);
    assert(!chdir(g_get_home_dir()));
    assert(SDL_Init(0));
    core_test();
    gb_test();
    clock_test();
    if (argc == 2) {
        mooneye(argv[1], "add_sp_e_timing");
        mooneye(argv[1], "call_timing");
        mooneye(argv[1], "jp_timing");
        mooneye(argv[1], "ret_timing");
    }
    SDL_Quit();
    window_test();
    attract_test();
    pad_drop_test();
    return 0;
}
