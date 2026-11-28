// services.h - D-Bus side of the lock screen: now playing (MPRIS), battery (UPower), notification
// count (session bus monitor, count only), logind LockedHint.
// SPDX-License-Identifier: MIT
#pragma once
#include <poll.h>
#include <stdbool.h>

struct locker;
struct services;

struct services *services_start(struct locker *L);
int services_pollfds(struct services *s, struct pollfd *pfds, int max);   // returns count used
int services_timeout_ms(struct services *s);                                // -1 = none
void services_dispatch(struct services *s);
void services_stop(struct services *s);
void services_media_action(struct services *s, int action);                // 0 prev, 1 play/pause, 2 next
void services_set_locked_hint(struct services *s, bool locked);
