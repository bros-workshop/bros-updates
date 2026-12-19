// SPDX-License-Identifier: MIT
#pragma once
#include <SDL3/SDL.h>
#include <stdbool.h>

enum { CART_BROWSE, CART_WAIT, CART_DOWNLOAD, CART_LAUNCH, CART_ERROR, CART_PREPARE };
typedef struct {
    char id[64], title[80], author[64], line[96], version[48], size[32];
    bool local;
} Cartridge;

typedef struct {
    SDL_Process *worker;
    char input[32768];
    size_t used;
    Cartridge items[32];
    int count, selected, stage, percent;
    bool listed, counted, saved;
    char summary[96], need[100], found[100], game[4096], save[4096], hash[65];
    char requested[64], progress[80];
    bool retry;
    const char *error;
} Shelf;

bool cartridge_open(Shelf *s, const char *worker);
void cartridge_close(Shelf *s);
void cartridge_poll(Shelf *s);
void cartridge_drop(Shelf *s, const char *path);
void cartridge_play(Shelf *s);
void cartridge_scan(Shelf *s);
void cartridge_count(Shelf *s);
