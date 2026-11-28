# peaceout - HyprBro power menu + send-off. Native C11 + EGL/GLES3 + wlr-layer-shell.
# Shares zone/src/common (wayland/EGL/screencopy/deck/text/png) and zone/proto with Zone (same owner).
#   make            build/hyprbro-peace
#   make test       offscreen render (no compositor needed)
#   make install PREFIX=$(HYPRBRO_LIB)/peaceout
#   make glyphs     regenerate assets/glyphs.png from Fit's glyphs (needs rsvg-convert)

ZONE    := ../zone
PKGS    := wayland-client wayland-egl egl glesv2 xkbcommon pangocairo cairo libsystemd json-c libpng
CC      ?= cc
CFLAGS  ?= -O2 -g
WARN    := -Wall -Wextra -Wno-unused-parameter -Wshadow -Wformat=2 -Wno-format-nonliteral -Wno-missing-field-initializers
HARDEN  := -fstack-protector-strong -D_FORTIFY_SOURCE=3 -fPIE
BASE    := -std=gnu11 $(WARN) $(HARDEN) $(shell pkg-config --cflags $(PKGS)) -Ibuild/proto -I$(ZONE)/src/common -Isrc
LDFLAGS += -pie -Wl,-z,relro,-z,now -Wl,--as-needed
LDLIBS  += $(shell pkg-config --libs $(PKGS)) -lm

PROTOS  := wlr-layer-shell-unstable-v1 wlr-screencopy-unstable-v1 ext-idle-notify-v1 hyprland-lock-notify-v1 \
           wlr-output-power-management-unstable-v1 viewporter fractional-scale-v1 cursor-shape-v1 xdg-shell tablet-v2
PROTO_H := $(PROTOS:%=build/proto/%-client-protocol.h)
COMMON  := util wl gl image
SRC     := main act ui
OBJ     := $(COMMON:%=build/common/%.o) $(SRC:%=build/peace/%.o) $(PROTOS:%=build/proto/%.o)
HDR     := $(wildcard $(ZONE)/src/common/*.h src/*.h) $(PROTO_H)
PREFIX  ?= $(HOME)/.local/lib/hyprbro/peaceout

all: build/hyprbro-peace

build/proto/%-client-protocol.h: $(ZONE)/proto/%.xml
	@mkdir -p build/proto
	wayland-scanner client-header $< $@
build/proto/%-protocol.c: $(ZONE)/proto/%.xml
	@mkdir -p build/proto
	wayland-scanner private-code $< $@
build/proto/%.o: build/proto/%-protocol.c $(PROTO_H)
	$(CC) $(CFLAGS) $(BASE) -c -o $@ $<
build/common/%.o: $(ZONE)/src/common/%.c $(HDR)
	@mkdir -p build/common
	$(CC) $(CFLAGS) $(BASE) -c -o $@ $<
build/peace/%.o: src/%.c $(HDR)
	@mkdir -p build/peace
	$(CC) $(CFLAGS) $(BASE) -c -o $@ $<
build/hyprbro-peace: $(OBJ)
	$(CC) $(CFLAGS) $(LDFLAGS) -o $@ $^ $(LDLIBS)

glyphs:
	python3 tools/glyphs.py assets/glyphs.png

test: build/hyprbro-peace
	test/render.sh

install: build/hyprbro-peace
	install -d $(PREFIX) $(PREFIX)/assets
	install -m 0644 assets/glyphs.png $(PREFIX)/assets/glyphs.png
	install -m 0755 build/hyprbro-peace $(PREFIX)/hyprbro-peace.new
	mv -f $(PREFIX)/hyprbro-peace.new $(PREFIX)/hyprbro-peace

clean:
	rm -rf build

.PHONY: all glyphs test install clean
.SECONDARY:
