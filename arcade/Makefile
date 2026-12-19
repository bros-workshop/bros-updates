# BrOS Arcade - native C11 + SDL3 + GLES3 + pangocairo.
#   make            $(BUILD)/hyprbro-arcade
#   make test       logic unit tests + a headless render smoke test (SDL offscreen + EGL)
#   make shots      re-render the stills/animations in shots/ (needs ffmpeg + img2webp/magick)
#   make install PREFIX=$(HYPRBRO_LIB)/arcade
BUILD ?= build
.DEFAULT_GOAL := all
PKGS    := sdl3 glesv2 egl pangocairo fontconfig json-c glib-2.0
CC      ?= cc
CFLAGS  ?= -O2 -g
WARN    := -Wall -Wextra -Wno-unused-parameter -Wshadow -Wformat=2 -Wno-format-nonliteral -Wno-missing-field-initializers
HARDEN  := -fstack-protector-strong -D_FORTIFY_SOURCE=3 -fPIE
VERSION := $(shell git -C . log -1 --format=%h -- . 2>/dev/null || echo dev)
BASE    := -std=gnu11 $(WARN) $(HARDEN) -DARCADE_VERSION='"1.0-$(VERSION)"' -Isrc -I$(BUILD)/obj
LDFLAGS += -pie -Wl,-z,relro,-z,now -Wl,--as-needed

# In-process GB and GBA cores. Keep mGBA's build flags and headers private.
MGBA := vendor/mgba
MGBA_C := $(wildcard $(MGBA)/src/*/*.c $(MGBA)/src/*/*/*.c)
CORE := $(patsubst $(MGBA)/src/%.c,$(BUILD)/mgba/%.o,$(MGBA_C))
MGBA_FLAGS := -DMINIMAL_CORE=2 -DDISABLE_THREADING -DMGBA_STANDALONE -DM_CORE_GB -DM_CORE_GBA \
    -DBUILD_STATIC -I$(MGBA)/include
$(BUILD)/obj/player.o: BASE += $(MGBA_FLAGS)
LDFLAGS += -Wl,--gc-sections
WORKER := $(addprefix $(BUILD)/cartridges/,session.py library.py patch.py catalog.json)
PREFIX  ?= $(HOME)/.local/lib/hyprbro/arcade

LOGIC   := grind_logic night_logic shatter_logic skate_logic survivors_logic
APP     := main pages shelf cartridge player handheld cart_keys gfx store fx sfx icons grind night shatter skate survivors survivors_art
LOBJ    := $(LOGIC:%=$(BUILD)/obj/%.o)
AOBJ    := $(APP:%=$(BUILD)/obj/%.o)
HDR     := $(wildcard src/*.h)

# test guard (docs/TEST-GUARD.md): refuse test targets outside a disposable home, before any prerequisite builds
ifneq ($(filter test%,$(MAKECMDGOALS)),)
$(if $(shell "$(CURDIR)/../tools/testguard" check >/dev/null 2>&1 && echo ok),,$(error hyprbro test guard: refusing to run outside a disposable home; run it as: tools/testguard run make $(MAKECMDGOALS)))
endif

all: $(BUILD)/hyprbro-arcade

$(BUILD)/cartridges/%: cartridges/%
	install -Dm644 "$<" "$@"

# Older builds wrote directly to these paths and could leave a newer, empty target.
empty_outputs := $(shell for f in $(AOBJ) $(LOBJ) $(CORE) $(BUILD)/hyprbro-arcade $(BUILD)/test_logic; do \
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

# The game keeps its attack IDs. The independent artwork follows Studio.
FIGURE := ../bruddy/src/figure
$(BUILD)/obj/gfx.o: $(BUILD)/obj/shader.inc
$(BUILD)/obj/store.o: $(BUILD)/obj/styles.inc
$(BUILD)/obj/shader.inc: $(FIGURE)/source.py $(FIGURE)/bro.frag $(wildcard $(FIGURE)/*.glsl $(FIGURE)/heads/*.glsl)
$(BUILD)/obj/shader.inc $(BUILD)/obj/styles.inc: tools/embed-heads.py $(FIGURE)/heads/__init__.py
	@mkdir -p $(@D)
	@set -e; tmp="$@.tmp.$$$$"; trap 'rm -f "$$tmp"' EXIT; \
	    python3 -IB tools/embed-heads.py $(@F:.inc=) > "$$tmp"; mv -f "$$tmp" "$@"

# Embed the same registry the actor reads. Arcade still runs with the desktop pet uninstalled.
$(BUILD)/obj/store.o: $(BUILD)/obj/outfits.inc
$(BUILD)/obj/outfits.inc: ../bruddy/heads/heads.json
	@mkdir -p $(@D)
	@set -e; tmp="$@.tmp.$$$$"; trap 'rm -f "$$tmp"' EXIT; \
	    jq -er '("decks","by_motif") as $$k | "static const Outfit \($$k)[] = {", (.[$$k] | to_entries[] | "    {\(.key|@json), \(.value.style|@json)},"), "    {NULL, NULL}};"' $< > "$$tmp"; \
	    mv -f "$$tmp" "$@"

$(BUILD)/obj/main.o: ../showoff/tools/film_frame.h
# File dependencies also cover changes to the vendored headers when relinking.
-include $(CORE:.o=.d) $(BUILD)/obj/player.d
$(BUILD)/mgba/%.o: $(MGBA)/src/%.c Makefile
	@mkdir -p $(@D)
	$(call build_output,$(MGBA_FLAGS) $(HARDEN) -std=c11 -DNDEBUG -D_GNU_SOURCE \
	    -DHAVE_LOCALE -DHAVE_USELOCALE -DHAVE_LOCALTIME_R -DHAVE_STRTOF_L \
	    -DHAVE_STRDUP -DHAVE_STRNDUP -DHAVE_STRLCPY -I$(MGBA)/src \
	    -ffunction-sections -fdata-sections -MMD -MP -MF $(@:.o=.d) -MT $@ -c $<)

$(BUILD)/obj/player.o: BASE += -MMD -MP -MF $(BUILD)/obj/player.d -MT $(BUILD)/obj/player.o
$(BUILD)/obj/%.o: src/%.c $(HDR) Makefile
	@mkdir -p $(BUILD)/obj
	$(call build_output,$(BASE) $(shell pkg-config --cflags $(PKGS)) -c $<)

$(BUILD)/hyprbro-arcade: $(AOBJ) $(LOBJ) $(CORE) | $(WORKER)
	$(call build_output,$(LDFLAGS) $(AOBJ) $(LOBJ) $(CORE) $(shell pkg-config --libs $(PKGS)) -lm)

PLAYER_OBJS := $(filter-out $(BUILD)/obj/main.o,$(AOBJ)) $(LOBJ)
$(BUILD)/test_player: test/test_player.c src/main.c $(HDR) $(PLAYER_OBJS) $(CORE)
	$(call build_output,$(BASE) -DARCADE_TEST_WORKER='"$(CURDIR)/test/beacon.py"' $(shell pkg-config --cflags $(PKGS)) test/test_player.c $(LDFLAGS) $(PLAYER_OBJS) $(CORE) $(shell pkg-config --libs $(PKGS)) -lm)

CART_KEYS_SRC := test/test_cart_keys.c src/cart_keys.c src/store.c src/handheld.c
$(BUILD)/test_cart_keys: $(CART_KEYS_SRC) $(HDR) $(BUILD)/obj/styles.inc $(BUILD)/obj/outfits.inc Makefile
	$(call build_output,$(BASE) -ffunction-sections -fdata-sections $(shell pkg-config --cflags sdl3 json-c) $(CART_KEYS_SRC) $(LDFLAGS) $(shell pkg-config --libs sdl3 json-c) -lm)

.PHONY: test-cart-keys
test-cart-keys: $(BUILD)/test_cart_keys
	@"$(CURDIR)/../tools/testguard" check
	HYPRBRO_NO_LIVE=1 timeout 30 "$(abspath $(BUILD))/test_cart_keys"

.PHONY: test-player
test-player: $(BUILD)/test_player
	@"$(CURDIR)/../tools/testguard" check
	cd "$$HOME" && python3 -IB "$(CURDIR)/test/beacon.py" build
	SDL_AUDIO_DRIVER=dummy SDL_VIDEO_DRIVER=offscreen LIBGL_ALWAYS_SOFTWARE=1 LP_NUM_THREADS=2 \
	    ARCADE_FONTS="$(CURDIR)/fonts" timeout 60 "$(abspath $(BUILD))/test_player"

$(BUILD)/test_logic: test/test_logic.c $(LOBJ) $(HDR)
	$(call build_output,$(BASE) test/test_logic.c $(LOBJ) -lm)

test: test-cart-keys $(BUILD)/test_logic $(BUILD)/hyprbro-arcade
	@"$(CURDIR)/../tools/testguard" check
	$(BUILD)/test_logic
	python3 -I test/test_send_rules.py
	ARCADE_TEST_BIN="$(abspath $(BUILD))/hyprbro-arcade" python3 -IB test/test_survivors.py
	python3 -IB test/test_cartridges.py
	./test/test_icons.sh
	ARCADE_TEST_BIN="$(abspath $(BUILD))/hyprbro-arcade" ./test/render_smoke.sh

install: $(BUILD)/hyprbro-arcade
	install -Dm755 $(BUILD)/hyprbro-arcade $(PREFIX)/hyprbro-arcade
	for f in fonts/*/*; do install -Dm644 "$$f" "$(PREFIX)/$$f"; done
	for f in $(WORKER); do install -Dm644 "$$f" "$(PREFIX)/cartridges/$${f##*/}"; done
	install -Dm644 LICENSES.md "$(PREFIX)/licenses/Arcade.md"
	install -Dm644 "$(MGBA)/LICENSE" "$(PREFIX)/licenses/mGBA-MPL-2.0.txt"
	install -Dm644 "$(MGBA)/res/licenses/blip_buf.txt" "$(PREFIX)/licenses/blip_buf-LGPL-2.1.txt"

clean:
	rm -rf $(BUILD)

.PHONY: all test install clean
