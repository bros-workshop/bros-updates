HYPRLAND_HEADERS ?= /usr/include/hyprland
BUILD            ?= build
PREFIX           ?= $(HOME)/.local/lib/hyprbro/showoff
CXX              := g++
OPT              ?= -O2

DEPS := pixman-1 libdrm hyprutils aquamarine hyprlang hyprgraphics hyprcursor egl glesv2 cairo pangocairo xkbcommon libinput wayland-server lua
INCLUDES := -I$(HYPRLAND_HEADERS) -I$(HYPRLAND_HEADERS)/src -I$(HYPRLAND_HEADERS)/protocols
CXXFLAGS := -std=c++26 $(OPT) -fPIC -fno-gnu-unique \
            -Wall -Wextra -Wno-unused-parameter -Wno-missing-field-initializers -Wno-narrowing \
            $(INCLUDES) $(shell pkg-config --cflags $(DEPS)) \
            -DSAFETY_PLUGIN='"hypr-showoff-mixer"' -DSAFETY_ENV_PREFIX='"HYPRBRO_SHOWOFF"' \
            -DSAFETY_BUILDINFO_TAG='"SHOWOFF_BUILDINFO"' -DSAFETY_ALLOWLIST='"0.57.2"'
LDFLAGS := -shared -Wl,-z,now -Wl,-z,relro -Wl,--version-script=plugin/exports.map $(shell pkg-config --libs wayland-server)
SOURCES := $(wildcard plugin/*.cpp)
OBJECTS := $(patsubst plugin/%.cpp,$(BUILD)/obj/%.o,$(SOURCES))
SO := $(BUILD)/hypr-showoff-mixer.so
SOURCE_HASH = $(shell cat Makefile plugin/exports.map $(sort $(wildcard plugin/*.cpp plugin/*.hpp)) | sha256sum | cut -c1-16)

.DELETE_ON_ERROR:

# test guard (docs/TEST-GUARD.md): refuse test targets outside a disposable home, before any prerequisite builds
ifneq ($(filter test%,$(MAKECMDGOALS)),)
$(if $(shell "$(CURDIR)/../tools/testguard" check >/dev/null 2>&1 && echo ok),,$(error hyprbro test guard: refusing to run outside a disposable home; run it as: tools/testguard run make $(MAKECMDGOALS)))
endif

all: build

build: $(SO)

$(BUILD)/obj/%.o: plugin/%.cpp $(wildcard plugin/*.hpp) Makefile
	@mkdir -p "$(@D)"
	$(CXX) $(CPPFLAGS) $(CXXFLAGS) -c "$<" -o "$@"

$(SO): $(OBJECTS) plugin/exports.map
	$(CXX) $(OBJECTS) $(LDFLAGS) -o "$@"

test: check-install
	@"$(CURDIR)/../tools/testguard" check

check-install: $(SO)
	@../kickflip/tools/check_so.sh "$(SO)"

# Keep prior builds mapped by running sessions, and record the exact headers commit for the loader.
install: check-install
	install -d "$(PREFIX)"
	@set -eu; \
	hash=$$(sha256sum "$(SO)" | cut -c1-12); file=hypr-showoff-mixer-$$hash.so; \
	commit=$$(strings -a "$(SO)" | sed -n 's/^SHOWOFF_BUILDINFO commit=\([0-9a-f]*\).*/\1/p'); \
	test -n "$$commit"; \
	install -m 0644 "$(SO)" "$(PREFIX)/$$file.new"; \
	mv -f "$(PREFIX)/$$file.new" "$(PREFIX)/$$file"; \
	{ grep -v "^$$file	" "$(PREFIX)/builds" 2>/dev/null || true; printf '%s\t%s\n' "$$file" "$$commit"; } >"$(PREFIX)/builds.new"; \
	mv -f "$(PREFIX)/builds.new" "$(PREFIX)/builds"; \
	printf '%s\n' "$$file" >"$(PREFIX)/current.new"; \
	mv -f "$(PREFIX)/current.new" "$(PREFIX)/current"; \
	printf '%s\n' "$(SOURCE_HASH)" >"$(PREFIX)/source.new"; \
	mv -f "$(PREFIX)/source.new" "$(PREFIX)/source"

source-hash:
	@echo "$(SOURCE_HASH)"

uninstall:
	$(RM) "$(PREFIX)"/hypr-showoff-mixer-*.so "$(PREFIX)/current" "$(PREFIX)/builds" "$(PREFIX)/source"
	-rmdir "$(PREFIX)" 2>/dev/null

clean:
	$(RM) -r "$(BUILD)/obj" "$(SO)"

.PHONY: all build check-install test install source-hash uninstall clean

# stagehand (tools/stagehand.c): a virtual pointer for the show's own stages only. Not part of the plugin or of
# `install`: `make tools` builds $(BUILD)/stagehand, `make install-tools` puts it beside the plugin.
SCANNER     ?= wayland-scanner
TOOL_CFLAGS ?= -O2
STAGEHAND   := $(BUILD)/stagehand
VPOINTER    := wlr-virtual-pointer-unstable-v1
VPOINTER_C  := $(BUILD)/proto/$(VPOINTER)-protocol.c
VPOINTER_H  := $(BUILD)/proto/$(VPOINTER)-client-protocol.h

# The show's outer stage has no window of its own when the presenter shows it: a Hyprland with no parent display,
# its Aquamarine backend forced headless by this small preload (film/headless.cpp; the film rig uses the same one).
HEADLESS := $(BUILD)/headless.so
$(HEADLESS): film/headless.cpp
	@mkdir -p "$(@D)"
	$(CXX) -O1 -shared -fPIC -std=c++23 "$<" $(shell pkg-config --cflags --libs aquamarine pixman-1 libdrm) -o "$@.new"
	mv -f "$@.new" "$@"

ATTRACT := $(BUILD)/attract.so
$(ATTRACT): tools/attract.c
	@mkdir -p "$(@D)"
	$(CC) -std=c11 -Wall -Wextra -O2 -shared -fPIC "$<" -ldl -o "$@.new"
	mv -f "$@.new" "$@"

tools: $(STAGEHAND) $(HEADLESS) $(ATTRACT)

stagehand: $(STAGEHAND)

$(VPOINTER_H): tools/proto/$(VPOINTER).xml
	@mkdir -p "$(@D)"
	$(SCANNER) client-header "$<" "$@"

$(VPOINTER_C): tools/proto/$(VPOINTER).xml
	@mkdir -p "$(@D)"
	$(SCANNER) private-code "$<" "$@"

$(STAGEHAND): tools/stagehand.c $(VPOINTER_C) $(VPOINTER_H) Makefile
	$(CC) -std=c11 -Wall -Wextra -Wshadow -Wformat=2 $(TOOL_CFLAGS) -I"$(BUILD)/proto" \
		$(shell pkg-config --cflags wayland-client) tools/stagehand.c "$(VPOINTER_C)" -o "$@" \
		$(shell pkg-config --libs wayland-client)

install-tools: tools
	install -d "$(PREFIX)"
	install -m 0755 "$(STAGEHAND)" "$(PREFIX)/stagehand.new"
	mv -f "$(PREFIX)/stagehand.new" "$(PREFIX)/stagehand"
	install -m 0644 "$(ATTRACT)" "$(PREFIX)/attract.so.new"
	mv -f "$(PREFIX)/attract.so.new" "$(PREFIX)/attract.so"
	install -m 0644 "$(HEADLESS)" "$(PREFIX)/headless.so.new"
	mv -f "$(PREFIX)/headless.so.new" "$(PREFIX)/headless.so"
	install -m 0755 "$(PRESENTER)" "$(PREFIX)/presenter.new"
	mv -f "$(PREFIX)/presenter.new" "$(PREFIX)/presenter"

.PHONY: tools stagehand install-tools

# presenter (tools/presenter.c): the show's window on your desktop, the stage's own frames at the panel's pixels.
# Built and installed with stagehand (`make tools`, `make install-tools`); it shares stagehand's stage guard.
PRESENTER        := $(BUILD)/presenter
PRESENTER_PROTOS := xdg-shell viewporter linux-dmabuf-v1 presentation-time wlr-screencopy-unstable-v1
PRESENTER_C      := $(PRESENTER_PROTOS:%=$(BUILD)/proto/%-protocol.c)
PRESENTER_H      := $(PRESENTER_PROTOS:%=$(BUILD)/proto/%-client-protocol.h)

tools: $(PRESENTER)

presenter: $(PRESENTER)

$(PRESENTER_H): $(BUILD)/proto/%-client-protocol.h: tools/proto/%.xml
	@mkdir -p "$(@D)"
	$(SCANNER) client-header "$<" "$@"

$(PRESENTER_C): $(BUILD)/proto/%-protocol.c: tools/proto/%.xml
	@mkdir -p "$(@D)"
	$(SCANNER) private-code "$<" "$@"

$(PRESENTER): tools/presenter.c tools/stage_guard.h $(PRESENTER_C) $(PRESENTER_H) Makefile
	$(CC) -std=c11 -Wall -Wextra -Wshadow -Wformat=2 $(TOOL_CFLAGS) -I"$(BUILD)/proto" \
		$(shell pkg-config --cflags wayland-client gbm libdrm) tools/presenter.c $(PRESENTER_C) -o "$@" \
		$(shell pkg-config --libs wayland-client gbm libdrm) -lm

$(STAGEHAND): tools/stage_guard.h

.PHONY: presenter
