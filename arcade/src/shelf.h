// SPDX-License-Identifier: MIT
#pragma once
#include "gfx.h"
#include "cartridge.h"
void shelf_glyph(Gfx *g, float cx, float cy, float size);
void shelf_draw(Gfx *g, const Shelf *s, Post post);
int shelf_hit(const Shelf *s, float x, float y);
