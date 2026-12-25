# peaceout - HyprBro power menu + send-off. Native C11 + EGL/GLES3 + wlr-layer-shell.
# Shares zone/src/common (wayland/EGL/screencopy/deck/text/png) and zone/proto with Zone (same owner).
#   make            $(BUILD)/hyprbro-peace
#   make test       offscreen render (no compositor needed)
#   make install PREFIX=$(HYPRBRO_LIB)/peaceout
#   make glyphs     regenerate assets/glyphs.png from Fit's glyphs (needs rsvg-convert)

BUILD ?= build
ZONE    := ../zone
PKGS    := wayland-client wayland-egl egl glesv2 xkbcommon pangocairo cairo libsystemd json-c libpng libturbojpeg
CC      ?= cc
CFLAGS  ?= -O2
WARN    := -Wall -Wextra -Wno-unused-parameter -Wshadow -Wformat=2 -Wno-format-nonliteral -Wno-missing-field-initializers
HARDEN  := -fstack-protector-strong -D_FORTIFY_SOURCE=3 -fPIE
BASE    := -std=gnu11 $(WARN) $(HARDEN) $(shell pkg-config --cflags $(PKGS)) -I$(BUILD)/proto -I$(ZONE)/src/common -Isrc
LDFLAGS += -pie -Wl,-z,relro,-z,now -Wl,--as-needed
LDLIBS  += $(shell pkg-config --libs $(PKGS)) -lm

PROTOS  := wlr-layer-shell-unstable-v1 wlr-screencopy-unstable-v1 ext-idle-notify-v1 hyprland-lock-notify-v1 \
           wlr-output-power-management-unstable-v1 viewporter fractional-scale-v1 cursor-shape-v1 xdg-shell tablet-v2
PROTO_H := $(PROTOS:%=$(BUILD)/proto/%-client-protocol.h)
COMMON  := util wl gl image follow
SRC     := main act ui
OBJ     := $(COMMON:%=$(BUILD)/common/%.o) $(SRC:%=$(BUILD)/peace/%.o) $(PROTOS:%=$(BUILD)/proto/%.o)
HDR     := ../core/lib/gl_program.h ../core/lib/offscreen_egl.h $(wildcard $(ZONE)/src/common/*.h src/*.h) $(PROTO_H)
PREFIX  ?= $(HOME)/.local/lib/hyprbro/peaceout

# test guard (docs/TEST-GUARD.md): refuse test targets outside a disposable home, before any prerequisite builds
ifneq ($(filter test%,$(MAKECMDGOALS)),)
$(if $(shell "$(CURDIR)/../tools/testguard" check >/dev/null 2>&1 && echo ok),,$(error hyprbro test guard: refusing to run outside a disposable home; run it as: tools/testguard run make $(MAKECMDGOALS)))
endif

all: $(BUILD)/hyprbro-peace

$(BUILD)/proto/%-client-protocol.h: $(ZONE)/proto/%.xml
	@mkdir -p $(BUILD)/proto
	wayland-scanner client-header $< $@.tmp && mv -f $@.tmp $@
$(BUILD)/proto/%-protocol.c: $(ZONE)/proto/%.xml
	@mkdir -p $(BUILD)/proto
	wayland-scanner private-code $< $@.tmp && mv -f $@.tmp $@
$(BUILD)/proto/%.o: $(BUILD)/proto/%-protocol.c $(PROTO_H)
	$(CC) $(CFLAGS) $(BASE) -c -o $@ $<
$(BUILD)/common/%.o: $(ZONE)/src/common/%.c $(HDR)
	@mkdir -p $(BUILD)/common
	$(CC) $(CFLAGS) $(BASE) -c -o $@ $<
$(BUILD)/peace/ui.o: ../showoff/tools/film_frame.h

$(BUILD)/peace/%.o: src/%.c $(HDR)
	@mkdir -p $(BUILD)/peace
	$(CC) $(CFLAGS) $(BASE) -c -o $@ $<
$(BUILD)/hyprbro-peace: $(OBJ)
	$(CC) $(CFLAGS) $(LDFLAGS) -o $@ $^ $(LDLIBS)

glyphs:
	python3 tools/glyphs.py assets/glyphs.png

test: $(BUILD)/hyprbro-peace
	@"$(CURDIR)/../tools/testguard" check
	test/render.sh

install: $(BUILD)/hyprbro-peace
	install -d $(PREFIX) $(PREFIX)/assets
	install -m 0644 assets/glyphs.png $(PREFIX)/assets/glyphs.png
	install -m 0755 $(BUILD)/hyprbro-peace $(PREFIX)/hyprbro-peace.new
	mv -f $(PREFIX)/hyprbro-peace.new $(PREFIX)/hyprbro-peace

clean:
	rm -rf $(BUILD)

.PHONY: all glyphs test install clean
.SECONDARY:
