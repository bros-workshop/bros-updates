# zone - HyprBro idle screensaver. Native C11 + EGL/GLES3 + wlr-layer-shell.
#   make            build/hyprbro-zone
#   make test       offscreen render of every saver (no compositor needed)
#   make install PREFIX=$(HYPRBRO_LIB)/zone
# The shared code in src/common/ is also compiled into peaceout (../peaceout/Makefile).
# Be gentle with the machine: hooks call `nice -n 10 make -j3`.

PKGS    := wayland-client wayland-egl egl glesv2 xkbcommon pangocairo cairo libsystemd json-c libpng
CC      ?= cc
CFLAGS  ?= -O2 -g
WARN    := -Wall -Wextra -Wno-unused-parameter -Wshadow -Wformat=2 -Wno-format-nonliteral -Wno-missing-field-initializers
HARDEN  := -fstack-protector-strong -D_FORTIFY_SOURCE=3 -fPIE
BASE    := -std=gnu11 $(WARN) $(HARDEN) $(shell pkg-config --cflags $(PKGS)) -Ibuild/proto -Isrc/common -Isrc/zone
LDFLAGS += -pie -Wl,-z,relro,-z,now -Wl,--as-needed
LDLIBS  += $(shell pkg-config --libs $(PKGS)) -lm

PROTOS  := wlr-layer-shell-unstable-v1 wlr-screencopy-unstable-v1 ext-idle-notify-v1 hyprland-lock-notify-v1 \
           wlr-output-power-management-unstable-v1 viewporter fractional-scale-v1 cursor-shape-v1 xdg-shell tablet-v2
PROTO_H := $(PROTOS:%=build/proto/%-client-protocol.h)
COMMON  := util wl gl image
ZONE    := $(basename $(notdir $(wildcard src/zone/*.c)))
OBJ     := $(COMMON:%=build/common/%.o) $(ZONE:%=build/zone/%.o) $(PROTOS:%=build/proto/%.o)
HDR     := $(wildcard src/common/*.h src/zone/*.h) $(PROTO_H)
PREFIX  ?= $(HOME)/.local/lib/hyprbro/zone

all: build/hyprbro-zone

build/proto/%-client-protocol.h: proto/%.xml
	@mkdir -p build/proto
	wayland-scanner client-header $< $@
build/proto/%-protocol.c: proto/%.xml
	@mkdir -p build/proto
	wayland-scanner private-code $< $@
build/proto/%.o: build/proto/%-protocol.c $(PROTO_H)
	$(CC) $(CFLAGS) $(BASE) -c -o $@ $<
build/common/%.o: src/common/%.c $(HDR)
	@mkdir -p build/common
	$(CC) $(CFLAGS) $(BASE) -c -o $@ $<
build/zone/%.o: src/zone/%.c $(HDR)
	@mkdir -p build/zone
	$(CC) $(CFLAGS) $(BASE) -c -o $@ $<
build/hyprbro-zone: $(OBJ)
	$(CC) $(CFLAGS) $(LDFLAGS) -o $@ $^ $(LDLIBS)

test: build/hyprbro-zone
	bash test/timings.sh
	python3 -I test/locker.py
	test/render-all.sh

install: build/hyprbro-zone
	install -d $(PREFIX)
	install -m 0755 build/hyprbro-zone $(PREFIX)/hyprbro-zone.new
	mv -f $(PREFIX)/hyprbro-zone.new $(PREFIX)/hyprbro-zone

clean:
	rm -rf build

.PHONY: all test install clean
.SECONDARY:

# test tools (never installed): virtual keyboard/pointer for nested tests (copied from bouncer/test)
TEST_PROTOS := virtual-keyboard-unstable-v1 wlr-virtual-pointer-unstable-v1
build/test/proto/%-client-protocol.h: test/proto/%.xml
	@mkdir -p build/test/proto
	wayland-scanner client-header $< $@
build/test/proto/%-protocol.c: test/proto/%.xml
	@mkdir -p build/test/proto
	wayland-scanner private-code $< $@
build/test/vinput: test/vinput.c $(TEST_PROTOS:%=build/test/proto/%-protocol.c) $(TEST_PROTOS:%=build/test/proto/%-client-protocol.h)
	$(CC) -O1 -g -std=gnu11 -Wall -Ibuild/test/proto $(shell pkg-config --cflags wayland-client xkbcommon) -o $@ test/vinput.c \
		$(TEST_PROTOS:%=build/test/proto/%-protocol.c) $(shell pkg-config --libs wayland-client xkbcommon)
build/test/proto/ext-session-lock-v1-client-protocol.h: test/proto/ext-session-lock-v1.xml
	@mkdir -p build/test/proto
	wayland-scanner client-header $< $@
build/test/testlock: test/testlock.c build/test/proto/ext-session-lock-v1-protocol.c build/test/proto/ext-session-lock-v1-client-protocol.h
	$(CC) -O1 -g -std=gnu11 -Wall -Ibuild/test/proto -o $@ test/testlock.c build/test/proto/ext-session-lock-v1-protocol.c -lwayland-client
test-tools: build/test/vinput build/test/testlock
.PHONY: test-tools
