# bouncer — HyprBro lock screen.
#   make            build/bouncer (production) + build/bouncer-test (test password, never installed)
#   make check      static checks: production binary carries no test code, shellcheck, luac
#   make install    PREFIX=$(HYPRBRO_LIB)/bouncer  (normally done by hooks/install)
# Be gentle with the machine: the hooks call `nice -n 10 make -j3`.

PKGS     := wayland-client wayland-egl egl glesv2 xkbcommon pangocairo cairo fontconfig libsystemd pam json-c libpng libturbojpeg libwebp
CC       ?= cc
CFLAGS   ?= -O2 -g
WARN     := -Wall -Wextra -Wno-unused-parameter -Wshadow -Wformat=2 -Wno-format-nonliteral
HARDEN   := -fstack-protector-strong -D_FORTIFY_SOURCE=3 -fPIE -fno-strict-aliasing
BASE_CFLAGS = -std=gnu11 $(WARN) $(HARDEN) $(shell pkg-config --cflags $(PKGS)) -Ibuild/proto -Isrc
LDFLAGS  += -pie -Wl,-z,relro,-z,now -Wl,--as-needed
LDLIBS   += $(shell pkg-config --libs $(PKGS)) -lm

PROTOS   := ext-session-lock-v1 wlr-screencopy-unstable-v1 wlr-layer-shell-unstable-v1 xdg-shell viewporter \
            fractional-scale-v1 cursor-shape-v1 tablet-v2 wlr-output-power-management-unstable-v1 hyprland-lock-notify-v1
PROTO_H  := $(PROTOS:%=build/proto/%-client-protocol.h)
PROTO_C  := $(PROTOS:%=build/proto/%-protocol.c)

COMMON   := main util config toml supervisor watch locker wl gl ui plain auth dbus image ctl rendertest gems scene stage customize prism_mesh glint
PROD_OBJ := $(COMMON:%=build/prod/%.o) build/prod/auth_helper_pam.o $(PROTOS:%=build/prod/proto-%.o)
B        ?= build
TEST_OBJ := $(COMMON:%=$(B)/test/%.o) $(B)/test/auth_helper_test.o $(PROTOS:%=$(B)/test/proto-%.o)
HEADERS  := $(wildcard src/*.h) $(PROTO_H) build/proto/scanlines_glsl.h build/proto/scenes_gen.h
# every shaders/scene_*.glsl is a background scene (see shaders/scene_prelude.glsl for the contract)
SCENE_GLSL := $(sort $(filter-out shaders/scene_prelude.glsl,$(wildcard shaders/scene_*.glsl)))

# The marker exists only in test builds (auth_helper_test.c). `make check` and hooks/install refuse a
# production binary that contains it.
TEST_MARKER := BOUNCER-TEST-BUILD-DO-NOT-INSTALL

all: build/bouncer build/bouncer-test

# Older recipes compiled directly to the final path. An interruption can
# leave a newer, empty object that make would otherwise pass to the linker.
empty_objects := $(shell find build/prod $(B)/test -maxdepth 1 -type f -name '*.o' -empty -print 2>/dev/null)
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

build/proto/%-client-protocol.h: proto/%.xml
	@mkdir -p build/proto
	wayland-scanner client-header $< $@
build/proto/%-protocol.c: proto/%.xml
	@mkdir -p build/proto
	wayland-scanner private-code $< $@

# the house-style scanline snippet is the single source: shaders.h includes it as a C string
build/proto/scanlines_glsl.h: shaders/scanlines.glsl
	@mkdir -p build/proto
	sed -e 's/\\/\\\\/g' -e 's/"/\\"/g' -e 's/^/"/' -e 's/$$/\\n"/' $< > $@

# scenes: the house scanline snippet, the prelude and every scene, as C strings (scene.c)
build/proto/scenes_gen.h: $(SCENE_GLSL) shaders/scene_prelude.glsl shaders/scanlines.glsl tools/glsl2c.sh Makefile
	@mkdir -p build/proto
	sh tools/glsl2c.sh shaders/scanlines.glsl shaders/scene_prelude.glsl $(SCENE_GLSL) > $@

# Embed the SDF already generated from the bundled font (tools/prism-digits.py).
build/proto/prism_digits.h: shaders/prism_digits.png
	@mkdir -p build/proto
	{ echo 'static const unsigned char prism_digits_png[] = {'; \
	  od -An -v -tu1 $< | awk '{ for (i=1;i<=NF;i++) printf "%s,", $$i; print "" }'; \
	  echo '};'; } > $@

build/prod/scene.o $(B)/test/scene.o: build/proto/prism_digits.h

build/prod/proto-%.o: build/proto/%-protocol.c $(PROTO_H)
	$(call compile_object)
$(B)/test/proto-%.o: build/proto/%-protocol.c $(PROTO_H)
	$(call compile_object)

build/prod/%.o: src/%.c $(HEADERS)
	$(call compile_object)
$(B)/test/%.o: src/%.c $(HEADERS)
	$(call compile_object,-DBOUNCER_TEST_BUILD=1)

build/bouncer: $(PROD_OBJ)
	$(CC) $(CFLAGS) $(LDFLAGS) -o $@ $^ $(LDLIBS)
	@if grep -q -a '$(TEST_MARKER)' $@; then echo "FATAL: test code linked into the production binary"; rm -f $@; exit 1; fi

$(B)/bouncer-test: $(TEST_OBJ)
	$(CC) $(CFLAGS) $(LDFLAGS) -o $@ $^ $(LDLIBS)

# Test tools (never installed): virtual keyboard/pointer driver for nested tests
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
build/test/fakelogind: test/fakelogind.c
	$(CC) -O1 -g -std=gnu11 -Wall $(shell pkg-config --cflags libsystemd) -o $@ $< $(shell pkg-config --libs libsystemd)
build/test/toml_fuzz: test/toml_fuzz.c src/toml.c src/toml.h
	@mkdir -p build/test
	$(CC) -O1 -g -fsanitize=address,undefined -fno-sanitize-recover=undefined -std=gnu11 -Wall -Isrc -o $@ test/toml_fuzz.c src/toml.c
# the glint privacy test: every test-build object but main (renamed away), plus the test's own main
$(B)/test/main-lib.o: $(B)/test/main.o
	objcopy --redefine-sym main=bouncer_cli_main $< $@
$(B)/test/glint_privacy: test/glint_privacy.c $(filter-out $(B)/test/main.o,$(TEST_OBJ)) $(B)/test/main-lib.o $(HEADERS)
	$(CC) $(CFLAGS) $(BASE_CFLAGS) -DBOUNCER_TEST_BUILD=1 $(LDFLAGS) -o $@ test/glint_privacy.c \
		$(filter-out $(B)/test/main.o,$(TEST_OBJ)) $(B)/test/main-lib.o $(LDLIBS)
# Drive the real resume IPC through a private logind and step the tally's wall clock.
RESUME_OBJ := $(filter-out $(B)/test/main.o $(B)/test/locker.o,$(TEST_OBJ)) $(B)/test/main-lib.o
$(B)/test/resume: test/resume.c src/locker.c $(RESUME_OBJ) $(HEADERS)
	$(CC) $(CFLAGS) $(BASE_CFLAGS) -DBOUNCER_TEST_BUILD=1 $(LDFLAGS) -Wl,--wrap=time \
		-o $@ test/resume.c $(RESUME_OBJ) $(LDLIBS)
resume-test: $(B)/test/resume $(B)/bouncer-test build/test/fakelogind
	dbus-run-session -- python3 -I test/resume.py build/test/fakelogind $(B)/bouncer-test $(B)/test/resume

# LockedHint must reach logind even when the locker exits at once (private D-Bus, no compositor)
build/test/hint: test/hint.c src/hint.h
	@mkdir -p build/test
	$(CC) -O1 -g -std=gnu11 -Wall -Wextra -Isrc $(shell pkg-config --cflags libsystemd) -o $@ $< $(shell pkg-config --libs libsystemd)
hint-test: build/test/hint
	env -u DBUS_SYSTEM_BUS_ADDRESS dbus-run-session -- env BOUNCER_HINT_PRIVATE_BUS=1 python3 -I test/hint.py build/test/hint
glint-test: $(B)/test/glint_privacy
	B=$(B) test/glint.sh
fuzz: build/test/toml_fuzz
	./build/test/toml_fuzz 60000
test-tools: build/test/vinput build/test/fakelogind

# Sanitizer build of the test binary (ASan + UBSan), in its own tree: build-asan/bouncer-test
asan:
	@mkdir -p build-asan
	$(MAKE) -C . B=build-asan CFLAGS="-O1 -g -fsanitize=address,undefined -fno-omit-frame-pointer -fno-sanitize-recover=undefined" \
		LDFLAGS="-fsanitize=address,undefined" build-asan/bouncer-test

check: build/bouncer
	@! grep -q -a '$(TEST_MARKER)' build/bouncer || { echo "FAIL: production binary contains test code"; exit 1; }
	@! nm -C build/bouncer 2>/dev/null | grep -q 'auth_test_' || { echo "FAIL: test symbols in production binary"; exit 1; }
	@echo "ok: production binary has no test auth"
	@command -v shellcheck >/dev/null && shellcheck -x bin/bro-lock hooks/* test/*.sh || true
	@for l in hypr/*.lua; do luac5.5 -p "$$l" 2>/dev/null || luac -p "$$l"; done && echo "ok: lua fragments compile"

$(B)/test/faillock: test/faillock.c src/auth.c src/config.c $(HEADERS)
	@mkdir -p $(@D)
	$(CC) $(CFLAGS) $(BASE_CFLAGS) -ffunction-sections -fdata-sections $(LDFLAGS) -Wl,--gc-sections \
	    -o $@ test/faillock.c src/config.c $(LDLIBS)

faillock-test: $(B)/test/faillock
	$(B)/test/faillock

test: all check hint-test faillock-test resume-test
	python3 -I test/slide-word.py
	test/render.sh
	test/hooks.sh
	BOUNCER_PAM_BIN=$(abspath build/bouncer) test/pam.sh
	test/glint.sh

PREFIX ?= $(HOME)/.local/lib/hyprbro/bouncer
install: build/bouncer check
	install -Dm755 build/bouncer $(PREFIX)/bouncer

clean:
	rm -rf build build-asan

.PHONY: all test check install clean asan test-tools fuzz glint-test hint-test resume-test
.SECONDARY: $(PROTO_C) $(PROTO_H)
