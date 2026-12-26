# bouncer — HyprBro lock screen.
#   make            build/bouncer (production) + build/bouncer-test (test password, never installed)
#   make check      static checks: production binary carries no test code, shellcheck, luac
#   make install    PREFIX=$(HYPRBRO_LIB)/bouncer  (normally done by hooks/install)
# Be gentle with the machine: the hooks call `nice -n 10 make -j3`.

PKGS     := wayland-client wayland-egl egl glesv2 xkbcommon pangocairo cairo fontconfig libsystemd pam json-c libpng libturbojpeg libwebp
CC       ?= cc
CFLAGS   ?= -O2
WARN     := -Wall -Wextra -Wno-unused-parameter -Wshadow -Wformat=2 -Wno-format-nonliteral
HARDEN   := -fstack-protector-strong -D_FORTIFY_SOURCE=3 -fPIE -fno-strict-aliasing
BUILD    ?= build
BASE_CFLAGS = -std=gnu11 $(WARN) $(HARDEN) $(shell pkg-config --cflags $(PKGS)) -I$(BUILD)/proto -Isrc
LDFLAGS  += -pie -Wl,-z,relro,-z,now -Wl,--as-needed
LDLIBS   += $(shell pkg-config --libs $(PKGS)) -lm

PROTOS   := ext-session-lock-v1 wlr-screencopy-unstable-v1 wlr-layer-shell-unstable-v1 xdg-shell viewporter \
            fractional-scale-v1 cursor-shape-v1 tablet-v2 wlr-output-power-management-unstable-v1 hyprland-lock-notify-v1
PROTO_H  := $(PROTOS:%=$(BUILD)/proto/%-client-protocol.h)
PROTO_C  := $(PROTOS:%=$(BUILD)/proto/%-protocol.c)

COMMON   := main util config toml supervisor watch locker wl gl ui plain auth homebase dbus image ctl rendertest gems scene stage customize prism_mesh glint
PROD_OBJ := $(COMMON:%=$(BUILD)/prod/%.o) $(BUILD)/prod/auth_helper_pam.o $(PROTOS:%=$(BUILD)/prod/proto-%.o)
TEST_OBJ := $(COMMON:%=$(BUILD)/test/%.o) $(BUILD)/test/auth_helper_test.o $(PROTOS:%=$(BUILD)/test/proto-%.o)
HEADERS  := ../core/lib/gl_program.h ../core/lib/offscreen_egl.h $(wildcard src/*.h) $(PROTO_H) $(BUILD)/proto/scanlines_glsl.h $(BUILD)/proto/scenes_gen.h
# every shaders/scene_*.glsl is a background scene (see shaders/scene_prelude.glsl for the contract)
SCENE_GLSL := $(sort $(filter-out shaders/scene_prelude.glsl,$(wildcard shaders/scene_*.glsl)))

# The marker exists only in test builds (auth_helper_test.c). `make check` and hooks/install refuse a
# production binary that contains it.
TEST_MARKER := BOUNCER-TEST-BUILD-DO-NOT-INSTALL

# test guard (docs/TEST-GUARD.md): refuse test targets outside a disposable home, before any prerequisite builds
ifneq ($(filter test%,$(MAKECMDGOALS)),)
$(if $(shell "$(CURDIR)/../tools/testguard" check >/dev/null 2>&1 && echo ok),,$(error hyprbro test guard: refusing to run outside a disposable home; run it as: tools/testguard run make $(MAKECMDGOALS)))
endif

all: $(BUILD)/bouncer $(BUILD)/bouncer-test

# Older recipes compiled directly to the final path. An interruption can
# leave a newer, empty object that make would otherwise pass to the linker.
empty_objects := $(shell find $(BUILD)/prod $(BUILD)/test -maxdepth 1 -type f -name '*.o' -empty -print 2>/dev/null)
ifneq ($(strip $(empty_objects)),)
$(empty_objects): force-object-rebuild
.PHONY: force-object-rebuild
endif

# Compile beside the target so rename publishes only finished objects.
define compile_object
@mkdir -p $(@D)
@set -e; tmp="$@.tmp.$$$$"; trap 'rm -f "$$tmp"' EXIT; \
    $(CC) $(CFLAGS) $(BASE_CFLAGS) $(1) -c -o "$$tmp" $<; \
    mv -f "$$tmp" "$@"
endef

$(BUILD)/proto/%-client-protocol.h: proto/%.xml
	@mkdir -p $(BUILD)/proto
	wayland-scanner client-header $< $@.tmp && mv -f $@.tmp $@
$(BUILD)/proto/%-protocol.c: proto/%.xml
	@mkdir -p $(BUILD)/proto
	wayland-scanner private-code $< $@.tmp && mv -f $@.tmp $@

# the house-style scanline snippet is the single source: shaders.h includes it as a C string
$(BUILD)/proto/scanlines_glsl.h: shaders/scanlines.glsl
	@mkdir -p $(BUILD)/proto
	sed -e 's/\\/\\\\/g' -e 's/"/\\"/g' -e 's/^/"/' -e 's/$$/\\n"/' $< > $@.tmp && mv -f $@.tmp $@

# scenes: the house scanline snippet, the prelude and every scene, as C strings (scene.c)
$(BUILD)/proto/scenes_gen.h: $(SCENE_GLSL) shaders/scene_prelude.glsl shaders/scanlines.glsl tools/glsl2c.sh Makefile
	@mkdir -p $(BUILD)/proto
	sh tools/glsl2c.sh shaders/scanlines.glsl shaders/scene_prelude.glsl $(SCENE_GLSL) > $@.tmp && mv -f $@.tmp $@

# Embed the SDF already generated from the bundled font (tools/prism-digits.py).
$(BUILD)/proto/prism_digits.h: shaders/prism_digits.png
	@mkdir -p $(BUILD)/proto
	{ echo 'static const unsigned char prism_digits_png[] = {'; \
	  od -An -v -tu1 $< | awk '{ for (i=1;i<=NF;i++) printf "%s,", $$i; print "" }'; \
	  echo '};'; } > $@.tmp && mv -f $@.tmp $@

$(BUILD)/prod/scene.o $(BUILD)/test/scene.o: $(BUILD)/proto/prism_digits.h

$(BUILD)/prod/proto-%.o: $(BUILD)/proto/%-protocol.c $(PROTO_H)
	$(call compile_object)
$(BUILD)/test/proto-%.o: $(BUILD)/proto/%-protocol.c $(PROTO_H)
	$(call compile_object)

$(BUILD)/prod/rendertest.o $(BUILD)/test/rendertest.o: ../showoff/tools/film_frame.h

$(BUILD)/prod/%.o: src/%.c $(HEADERS)
	$(call compile_object)
$(BUILD)/test/%.o: src/%.c $(HEADERS)
	$(call compile_object,-DBOUNCER_TEST_BUILD=1)

$(BUILD)/bouncer: $(PROD_OBJ)
	$(CC) $(CFLAGS) $(LDFLAGS) -o $@ $^ $(LDLIBS)
	@if grep -q -a '$(TEST_MARKER)' $@; then echo "FATAL: test code linked into the production binary"; rm -f $@; exit 1; fi

$(BUILD)/bouncer-test: $(TEST_OBJ)
	$(CC) $(CFLAGS) $(LDFLAGS) -o $@ $^ $(LDLIBS)

# Test tools (never installed): virtual keyboard/pointer driver for nested tests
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
$(BUILD)/test/fakelogind: test/fakelogind.c
	$(CC) -O1 -g -std=gnu11 -Wall $(shell pkg-config --cflags libsystemd) -o $@ $< $(shell pkg-config --libs libsystemd)
$(BUILD)/test/toml_fuzz: test/toml_fuzz.c src/toml.c src/toml.h
	@mkdir -p $(BUILD)/test
	$(CC) -O1 -g -fsanitize=address,undefined -fno-sanitize-recover=undefined -std=gnu11 -Wall -Isrc -o $@ test/toml_fuzz.c src/toml.c
# the glint privacy test: every test-build object but main (renamed away), plus the test's own main
$(BUILD)/test/main-lib.o: $(BUILD)/test/main.o
	objcopy --redefine-sym main=bouncer_cli_main $< $@
$(BUILD)/test/glint_privacy: test/glint_privacy.c $(filter-out $(BUILD)/test/main.o,$(TEST_OBJ)) $(BUILD)/test/main-lib.o $(HEADERS)
	$(CC) $(CFLAGS) $(BASE_CFLAGS) -DBOUNCER_TEST_BUILD=1 $(LDFLAGS) -o $@ test/glint_privacy.c \
		$(filter-out $(BUILD)/test/main.o,$(TEST_OBJ)) $(BUILD)/test/main-lib.o $(LDLIBS)
# Drive the real resume IPC through a private logind and step the tally's wall clock.
RESUME_OBJ := $(filter-out $(BUILD)/test/main.o $(BUILD)/test/locker.o,$(TEST_OBJ)) $(BUILD)/test/main-lib.o
$(BUILD)/test/resume: test/resume.c src/locker.c $(RESUME_OBJ) $(HEADERS)
	$(CC) $(CFLAGS) $(BASE_CFLAGS) -DBOUNCER_TEST_BUILD=1 $(LDFLAGS) -Wl,--wrap=time,--wrap=fstat \
		-o $@ test/resume.c $(RESUME_OBJ) $(LDLIBS)
resume-test: $(BUILD)/bouncer $(BUILD)/test/resume $(BUILD)/bouncer-test $(BUILD)/test/fakelogind
	dbus-run-session -- python3 -I test/resume.py $(BUILD)/test/fakelogind $(BUILD)/bouncer-test $(BUILD)/test/resume $(BUILD)/bouncer

# Home Base: the real gestures and the real question, answered by a pretend NetworkManager on a private bus.
$(BUILD)/test/homebase: test/homebase.c src/locker.c $(RESUME_OBJ) $(HEADERS)
	$(CC) $(CFLAGS) $(BASE_CFLAGS) -DBOUNCER_TEST_BUILD=1 $(LDFLAGS) -Wl,--wrap=clock_gettime \
		-o $@ test/homebase.c $(RESUME_OBJ) $(LDLIBS)
homebase-test: $(BUILD)/bouncer $(BUILD)/bouncer-test $(BUILD)/test/homebase
	dbus-run-session -- python3 -B test/homebase.py $(BUILD)/test/homebase $(BUILD)/bouncer-test $(BUILD)/bouncer

# The moments Studio asks the preview for: the real locker refuses each one, and the preview unlocks nothing.
$(BUILD)/test/moments: test/moments.c src/locker.c $(RESUME_OBJ) $(HEADERS)
	$(CC) $(CFLAGS) $(BASE_CFLAGS) -DBOUNCER_TEST_BUILD=1 $(LDFLAGS) -Wl,--wrap=wl_unlock,--wrap=auth_start \
		-o $@ test/moments.c $(RESUME_OBJ) $(LDLIBS)
moments-test: $(BUILD)/bouncer $(BUILD)/test/moments
	python3 -B test/moments.py $(BUILD)/test/moments $(BUILD)/bouncer

# LockedHint must reach logind even when the locker exits at once (private D-Bus, no compositor)
$(BUILD)/test/hint: test/hint.c src/hint.h
	@mkdir -p $(BUILD)/test
	$(CC) -O1 -g -std=gnu11 -Wall -Wextra -Isrc $(shell pkg-config --cflags libsystemd) -o $@ $< $(shell pkg-config --libs libsystemd)
hint-test: $(BUILD)/test/hint
	env -u DBUS_SYSTEM_BUS_ADDRESS dbus-run-session -- env BOUNCER_HINT_PRIVATE_BUS=1 python3 -I test/hint.py $(BUILD)/test/hint
glint-test: $(BUILD)/test/glint_privacy
	B=$(BUILD) test/glint.sh
fuzz: $(BUILD)/test/toml_fuzz
	./build/test/toml_fuzz 60000
test-tools: $(BUILD)/test/vinput $(BUILD)/test/fakelogind
	@"$(CURDIR)/../tools/testguard" check

# Sanitizer build of the test binary (ASan + UBSan), in its own tree: build-asan/bouncer-test
asan:
	@mkdir -p build-asan
	$(MAKE) -C . BUILD=build-asan CFLAGS="-O1 -g -fsanitize=address,undefined -fno-omit-frame-pointer -fno-sanitize-recover=undefined" \
		LDFLAGS="-fsanitize=address,undefined" build-asan/bouncer-test

check: $(BUILD)/bouncer
	@! grep -q -a '$(TEST_MARKER)' $(BUILD)/bouncer || { echo "FAIL: production binary contains test code"; exit 1; }
	@! nm -C $(BUILD)/bouncer 2>/dev/null | grep -q 'auth_test_' || { echo "FAIL: test symbols in production binary"; exit 1; }
	@echo "ok: production binary has no test auth"
	@! grep -q -a -iE '(Ctrl|Control) ?\+ ?Enter' $(BUILD)/bouncer || { echo "FAIL: the lock screen must not show a Ctrl+Enter hint"; exit 1; }
	@command -v shellcheck >/dev/null && shellcheck -x bin/bro-lock hooks/* test/*.sh || true
	@for l in hypr/*.lua; do luac5.5 -p "$$l" 2>/dev/null || luac -p "$$l"; done && echo "ok: lua fragments compile"

$(BUILD)/test/faillock: test/faillock.c src/auth.c src/config.c $(HEADERS)
	@mkdir -p $(@D)
	$(CC) $(CFLAGS) $(BASE_CFLAGS) -ffunction-sections -fdata-sections $(LDFLAGS) -Wl,--gc-sections \
	    -o $@ test/faillock.c src/config.c $(LDLIBS)

faillock-test: $(BUILD)/test/faillock
	$(BUILD)/test/faillock

test: all check hint-test faillock-test resume-test homebase-test moments-test
	@"$(CURDIR)/../tools/testguard" check
	python3 -I test/slide-word.py
	test/render.sh
	test/hooks.sh
	BOUNCER_PAM_BIN=$(abspath $(BUILD)/bouncer) test/pam.sh
	test/glint.sh

PREFIX ?= $(HOME)/.local/lib/hyprbro/bouncer
install: $(BUILD)/bouncer check
	install -Dm755 $(BUILD)/bouncer $(PREFIX)/bouncer

clean:
	rm -rf $(BUILD) build-asan

.PHONY: all test check install clean asan test-tools fuzz glint-test hint-test resume-test homebase-test moments-test
.SECONDARY: $(PROTO_C) $(PROTO_H)
