BUILD ?= build
PREFIX ?= /usr/local/lib/hyprbro
CFLAGS ?= -O2
CFLAGS += -Wall -Wextra -Werror -std=gnu11
LAYER := ../../../bouncer/proto/wlr-layer-shell-unstable-v1.xml
XDG := $(shell pkg-config --variable=pkgdatadir wayland-protocols)/stable/xdg-shell/xdg-shell.xml

all: $(BUILD)/bros-notices-surface

$(BUILD):
	mkdir -p "$@"

$(BUILD)/layer-shell.h: $(LAYER) | $(BUILD)
	wayland-scanner client-header $< $@

$(BUILD)/layer-shell.c: $(LAYER) | $(BUILD)
	wayland-scanner private-code $< $@

$(BUILD)/xdg-shell.c: $(XDG) | $(BUILD)
	wayland-scanner private-code $< $@

$(BUILD)/bros-notices-surface: surface.c $(BUILD)/layer-shell.h $(BUILD)/layer-shell.c $(BUILD)/xdg-shell.c
	$(CC) $(CPPFLAGS) $(CFLAGS) -I"$(BUILD)" -o "$@" $(filter %.c,$^) $(LDFLAGS) $(shell pkg-config --cflags --libs wayland-client)

install: all
	install -Dm755 "$(BUILD)/bros-notices-surface" "$(DESTDIR)$(PREFIX)/bros-notices-surface"

.PHONY: all install
