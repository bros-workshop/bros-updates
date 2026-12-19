// SPDX-License-Identifier: MIT
#pragma once
#include "store.h"

// Store internals. Only Settings' explicit cartridge rows are persisted.
// All other rows follow the Arcade bindings, then any unused handheld shortcuts.
const char *cart_field(bool pad, int action);
void cart_parse(Settings *s, const char *field, const char *value);
bool cart_assign(Settings *s, bool pad, int action, int slot, int code);
// Returns the previous owner to persist alongside action, or -1 on failure.
int cart_exchange(Settings *fresh, const Settings *shown, bool pad, int action, int slot, int code);
