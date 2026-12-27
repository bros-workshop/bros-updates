# zone - HyprBro idle screensaver. Native C11 + EGL/GLES3 + wlr-layer-shell.
#   make            $(BUILD)/hyprbro-zone
#   make test       offscreen render of every saver (no compositor needed)
#   make install PREFIX=$(HYPRBRO_LIB)/zone
# The shared code in src/common/ is also compiled into peaceout (../peaceout/Makefile).
# Be gentle with the machine: hooks call `nice -n 10 make -j3`.

BUILD ?= build
PKGS    := wayland-client wayland-egl egl glesv2 xkbcommon pangocairo cairo libsystemd json-c libpng libturbojpeg
CC      ?= cc
CFLAGS  ?= -O2
WARN    := -Wall -Wextra -Wno-unused-parameter -Wshadow -Wformat=2 -Wno-format-nonliteral -Wno-missing-field-initializers
HARDEN  := -fstack-protector-strong -D_FORTIFY_SOURCE=3 -fPIE
BASE    := -std=gnu11 $(WARN) $(HARDEN) $(shell pkg-config --cflags $(PKGS)) -I$(BUILD)/proto -Isrc/common -Isrc/zone
LDFLAGS += -pie -Wl,-z,relro,-z,now -Wl,--as-needed
LDLIBS  += $(shell pkg-config --libs $(PKGS)) -lm

PROTOS  := wlr-layer-shell-unstable-v1 wlr-screencopy-unstable-v1 ext-idle-notify-v1 hyprland-lock-notify-v1 \
           wlr-output-power-management-unstable-v1 viewporter fractional-scale-v1 cursor-shape-v1 xdg-shell tablet-v2
PROTO_H := $(PROTOS:%=$(BUILD)/proto/%-client-protocol.h)
COMMON  := util wl gl image follow
ZONE    := $(basename $(notdir $(wildcard src/zone/*.c)))
OBJ     := $(COMMON:%=$(BUILD)/common/%.o) $(ZONE:%=$(BUILD)/zone/%.o) $(PROTOS:%=$(BUILD)/proto/%.o)
HDR     := ../core/lib/gl_program.h ../core/lib/offscreen_egl.h $(wildcard src/common/*.h src/zone/*.h) $(PROTO_H)
PREFIX  ?= $(HOME)/.local/lib/hyprbro/zone

# The Night Market saver is the lock screen's own renderer, "show only" (../bouncer/src/show.h): Bouncer's
# scene engine, shaders and settings reader compiled from its sources into one object that exports nothing but
# bouncer_show_* (both sides have their own log, state-dir and deck code under overlapping names).
BOUNCER := ../bouncer
LOCKSRC := show scene config toml prism_mesh util
LOCKOBJ := $(LOCKSRC:%=$(BUILD)/lock/%.o)
LOCKGEN := $(BUILD)/lockproto/scanlines_glsl.h $(BUILD)/lockproto/scenes_gen.h $(BUILD)/lockproto/prism_digits.h
LOCKCC   = $(CC) $(CFLAGS) -fno-lto -std=gnu11 $(WARN) $(HARDEN) -fno-strict-aliasing \
           $(shell pkg-config --cflags $(PKGS)) -I$(BOUNCER)/src -I$(BUILD)/lockproto
SCENES  := $(sort $(filter-out $(BOUNCER)/shaders/scene_prelude.glsl,$(wildcard $(BOUNCER)/shaders/scene_*.glsl)))

# test guard (docs/TEST-GUARD.md): refuse test targets outside a disposable home, before any prerequisite builds
ifneq ($(filter test%,$(MAKECMDGOALS)),)
$(if $(shell "$(CURDIR)/../tools/testguard" check >/dev/null 2>&1 && echo ok),,$(error hyprbro test guard: refusing to run outside a disposable home; run it as: tools/testguard run make $(MAKECMDGOALS)))
endif

all: $(BUILD)/hyprbro-zone

$(BUILD)/proto/%-client-protocol.h: proto/%.xml
	@mkdir -p $(BUILD)/proto
	wayland-scanner client-header $< $@.tmp && mv -f $@.tmp $@
$(BUILD)/proto/%-protocol.c: proto/%.xml
	@mkdir -p $(BUILD)/proto
	wayland-scanner private-code $< $@.tmp && mv -f $@.tmp $@
$(BUILD)/proto/%.o: $(BUILD)/proto/%-protocol.c $(PROTO_H)
	$(CC) $(CFLAGS) $(BASE) -c -o $@ $<
$(BUILD)/common/%.o: src/common/%.c $(HDR)
	@mkdir -p $(BUILD)/common
	$(CC) $(CFLAGS) $(BASE) -c -o $@ $<
$(BUILD)/zone/render.o: ../showoff/tools/film_frame.h

$(BUILD)/zone/%.o: src/zone/%.c $(HDR)
	@mkdir -p $(BUILD)/zone
	$(CC) $(CFLAGS) $(BASE) -c -o $@ $<
$(BUILD)/lockproto/scanlines_glsl.h: $(BOUNCER)/shaders/scanlines.glsl
	@mkdir -p $(@D)
	sed -e 's/\\/\\\\/g' -e 's/"/\\"/g' -e 's/^/"/' -e 's/$$/\\n"/' $< > $@.tmp && mv -f $@.tmp $@
$(BUILD)/lockproto/scenes_gen.h: $(SCENES) $(BOUNCER)/shaders/scene_prelude.glsl $(BOUNCER)/shaders/scanlines.glsl $(BOUNCER)/tools/glsl2c.sh
	@mkdir -p $(@D)
	sh $(BOUNCER)/tools/glsl2c.sh $(BOUNCER)/shaders/scanlines.glsl $(BOUNCER)/shaders/scene_prelude.glsl $(SCENES) > $@.tmp && mv -f $@.tmp $@
$(BUILD)/lockproto/prism_digits.h: $(BOUNCER)/shaders/prism_digits.png
	@mkdir -p $(@D)
	{ echo 'static const unsigned char prism_digits_png[] = {'; \
	  od -An -v -tu1 $< | awk '{ for (i=1;i<=NF;i++) printf "%s,", $$i; print "" }'; \
	  echo '};'; } > $@.tmp && mv -f $@.tmp $@
$(BUILD)/lock/scene.o: ../core/lib/gl_program.h
$(BUILD)/lock/%.o: $(BOUNCER)/src/%.c $(wildcard $(BOUNCER)/src/*.h) $(LOCKGEN)
	@mkdir -p $(@D)
	$(LOCKCC) -c -o $@ $<
$(BUILD)/lock.o: $(LOCKOBJ)
	$(CC) -r -nostdlib -o $@.tmp $^
	objcopy --wildcard --keep-global-symbol='bouncer_show_*' $@.tmp $@
	@rm -f $@.tmp
$(BUILD)/zone/nightmarket.o: BASE += -I$(BOUNCER)/src
$(BUILD)/zone/nightmarket.o: $(BOUNCER)/src/show.h

$(BUILD)/hyprbro-zone: $(OBJ) $(BUILD)/lock.o
	$(CC) $(CFLAGS) $(LDFLAGS) -o $@ $^ $(LDLIBS)

$(BUILD)/test/lid: test/lid.c src/zone/watch.c $(HDR) $(BUILD)/common/util.o $(BUILD)/zone/conf.o $(PROTOS:%=$(BUILD)/proto/%.o)
	@mkdir -p $(@D)
	$(CC) $(CFLAGS) $(BASE) -ffunction-sections -Wl,--gc-sections -o $@ $< $(filter %.o,$^) $(LDLIBS)

test-lid: $(BUILD)/test/lid
	@"$(CURDIR)/../tools/testguard" check
	timeout 15 dbus-run-session -- python3 -I test/lid.py $<

.PHONY: test-lid

test: $(BUILD)/hyprbro-zone test-lid
	@"$(CURDIR)/../tools/testguard" check
	bash test/timings.sh
	python3 -I test/locker.py
	ZONE_BIN="$(abspath $(BUILD)/hyprbro-zone)" test/render-all.sh

install: $(BUILD)/hyprbro-zone
	install -d $(PREFIX)
	install -m 0755 $(BUILD)/hyprbro-zone $(PREFIX)/hyprbro-zone.new
	mv -f $(PREFIX)/hyprbro-zone.new $(PREFIX)/hyprbro-zone

clean:
	rm -rf $(BUILD)

.PHONY: all test install clean
.SECONDARY:

# test tools (never installed): virtual keyboard/pointer for nested tests (copied from bouncer/test)
TEST_PROTOS := virtual-keyboard-unstable-v1 wlr-virtual-pointer-unstable-v1
$(BUILD)/test/proto/%-client-protocol.h: test/proto/%.xml
	@mkdir -p $(BUILD)/test/proto
	wayland-scanner client-header $< $@.tmp && mv -f $@.tmp $@
$(BUILD)/test/proto/%-protocol.c: test/proto/%.xml
	@mkdir -p $(BUILD)/test/proto
	wayland-scanner private-code $< $@.tmp && mv -f $@.tmp $@
$(BUILD)/test/vinput: test/vinput.c $(TEST_PROTOS:%=$(BUILD)/test/proto/%-protocol.c) $(TEST_PROTOS:%=$(BUILD)/test/proto/%-client-protocol.h)
	$(CC) -O1 -g -std=gnu11 -Wall -I$(BUILD)/test/proto $(shell pkg-config --cflags wayland-client xkbcommon) -o $@ test/vinput.c \
		$(TEST_PROTOS:%=$(BUILD)/test/proto/%-protocol.c) $(shell pkg-config --libs wayland-client xkbcommon)
$(BUILD)/test/proto/ext-session-lock-v1-client-protocol.h: test/proto/ext-session-lock-v1.xml
	@mkdir -p $(BUILD)/test/proto
	wayland-scanner client-header $< $@.tmp && mv -f $@.tmp $@
$(BUILD)/test/testlock: test/testlock.c $(BUILD)/test/proto/ext-session-lock-v1-protocol.c $(BUILD)/test/proto/ext-session-lock-v1-client-protocol.h
	$(CC) -O1 -g -std=gnu11 -Wall -I$(BUILD)/test/proto -o $@ test/testlock.c $(BUILD)/test/proto/ext-session-lock-v1-protocol.c -lwayland-client
test-tools: $(BUILD)/test/vinput $(BUILD)/test/testlock
	@"$(CURDIR)/../tools/testguard" check
.PHONY: test-tools
