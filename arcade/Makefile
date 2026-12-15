# BrOS Arcade - native C11 + SDL3 + GLES3 + pangocairo.
#   make            $(BUILD)/hyprbro-arcade
#   make test       logic unit tests + a headless render smoke test (SDL offscreen + EGL)
#   make shots      re-render the stills/animations in shots/ (needs ffmpeg + img2webp/magick)
#   make install PREFIX=$(HYPRBRO_LIB)/arcade
BUILD ?= build
PKGS    := sdl3 glesv2 egl pangocairo fontconfig json-c
CC      ?= cc
CFLAGS  ?= -O2 -g
WARN    := -Wall -Wextra -Wno-unused-parameter -Wshadow -Wformat=2 -Wno-format-nonliteral -Wno-missing-field-initializers
HARDEN  := -fstack-protector-strong -D_FORTIFY_SOURCE=3 -fPIE
VERSION := $(shell git -C . log -1 --format=%h -- . 2>/dev/null || echo dev)
BASE    := -std=gnu11 $(WARN) $(HARDEN) -DARCADE_VERSION='"1.0-$(VERSION)"' -Isrc
LDFLAGS += -pie -Wl,-z,relro,-z,now -Wl,--as-needed
PREFIX  ?= $(HOME)/.local/lib/hyprbro/arcade

LOGIC   := grind_logic night_logic shatter_logic skate_logic
APP     := main gfx store fx sfx icons grind night shatter skate
LOBJ    := $(LOGIC:%=$(BUILD)/obj/%.o)
AOBJ    := $(APP:%=$(BUILD)/obj/%.o)
HDR     := $(wildcard src/*.h)

# test guard (docs/TEST-GUARD.md): refuse test targets outside a disposable home, before any prerequisite builds
ifneq ($(filter test%,$(MAKECMDGOALS)),)
$(if $(shell "$(CURDIR)/../tools/testguard" check >/dev/null 2>&1 && echo ok),,$(error hyprbro test guard: refusing to run outside a disposable home; run it as: tools/testguard run make $(MAKECMDGOALS)))
endif

all: $(BUILD)/hyprbro-arcade

# Older builds wrote directly to these paths and could leave a newer, empty target.
empty_outputs := $(shell for f in $(AOBJ) $(LOBJ) $(BUILD)/hyprbro-arcade $(BUILD)/test_logic; do \
    if test -f "$$f" && ! test -s "$$f"; then echo "$$f"; fi; done)
ifneq ($(strip $(empty_outputs)),)
$(empty_outputs): force-rebuild
.PHONY: force-rebuild
endif

# Keep the previous object or executable until its replacement is complete.
define build_output
@set -e; tmp="$@.tmp.$$$$"; trap 'rm -f "$$tmp"' EXIT; trap 'exit 1' HUP INT TERM; \
    $(CC) $(CFLAGS) $(1) -o "$$tmp"; test -s "$$tmp"; mv -f "$$tmp" "$@"
endef

$(BUILD)/obj/%.o: src/%.c $(HDR)
	@mkdir -p $(BUILD)/obj
	$(call build_output,$(BASE) $(shell pkg-config --cflags $(PKGS)) -c $<)

$(BUILD)/hyprbro-arcade: $(AOBJ) $(LOBJ)
	$(call build_output,$(LDFLAGS) $(AOBJ) $(LOBJ) $(shell pkg-config --libs $(PKGS)) -lm)

$(BUILD)/test_logic: test/test_logic.c $(LOBJ) $(HDR)
	$(call build_output,$(BASE) test/test_logic.c $(LOBJ) -lm)

test: $(BUILD)/test_logic $(BUILD)/hyprbro-arcade
	@"$(CURDIR)/../tools/testguard" check
	./build/test_logic
	python3 -I test/test_send_rules.py
	./test/test_icons.sh
	./test/render_smoke.sh

install: $(BUILD)/hyprbro-arcade
	install -Dm755 $(BUILD)/hyprbro-arcade $(PREFIX)/hyprbro-arcade
	for f in fonts/*/*; do install -Dm644 "$$f" "$(PREFIX)/$$f"; done

clean:
	rm -rf $(BUILD)

.PHONY: all test install clean
