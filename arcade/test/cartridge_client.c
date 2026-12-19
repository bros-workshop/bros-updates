// SPDX-License-Identifier: MIT
#include "cartridge.h"
#include <assert.h>
#include <string.h>

static void poll_until(Shelf *s, int stage) {
    Uint64 start = SDL_GetTicks();
    do {
        SDL_Delay(5);
        cartridge_poll(s);
        assert(s->stage != CART_ERROR);
        assert(SDL_GetTicks()-start < 5000);
    } while (!s->count || s->stage != stage);
}

int main(int argc, char **argv) {
    assert(argc == 3 && SDL_Init(0));
    Shelf s;
    assert(cartridge_open(&s, argv[1]));
    cartridge_play(&s);
    assert(s.stage == CART_BROWSE && !s.count);
    cartridge_scan(&s);
    cartridge_drop(&s, argv[2]);
    poll_until(&s, CART_BROWSE);
    assert(s.count == 1 && !strcmp(s.items[0].id, "generated"));
    cartridge_play(&s);
    poll_until(&s, CART_LAUNCH);
    assert(strstr(s.game,"generated.gba") && strstr(s.save,"generated.sav"));
    cartridge_close(&s);
    assert(!s.worker);
    SDL_Quit();
}
