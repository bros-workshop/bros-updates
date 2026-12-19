HYPRLAND_HEADERS ?= /usr/include/hyprland
BUILD            ?= build
PREFIX           ?= $(HOME)/.local/lib/hyprbro/notices
CXX              := g++
OPT              ?= -O2 -g

DEPS := pixman-1 libdrm hyprutils aquamarine hyprlang hyprgraphics hyprcursor egl glesv2 cairo pangocairo xkbcommon libinput wayland-server lua glib-2.0
INCLUDES := -I$(HYPRLAND_HEADERS) -I$(HYPRLAND_HEADERS)/src -I$(HYPRLAND_HEADERS)/protocols
CXXFLAGS := -std=c++26 $(OPT) -fPIC -fno-gnu-unique \
            -Wall -Wextra -Wno-unused-parameter -Wno-missing-field-initializers -Wno-narrowing \
            $(INCLUDES) $(shell pkg-config --cflags $(DEPS)) \
            -DSAFETY_PLUGIN='"hypr-notices"' -DSAFETY_ENV_PREFIX='"HYPRBRO_NOTICES"' \
            -DSAFETY_BUILDINFO_TAG='"NOTICES_BUILDINFO"' -DSAFETY_ALLOWLIST='"0.57.2"'
LDFLAGS := -shared -Wl,-z,now -Wl,-z,relro -Wl,--version-script=plugin/exports.map $(shell pkg-config --libs glib-2.0 wayland-server)
SOURCES := $(wildcard plugin/*.cpp)
OBJECTS := $(patsubst plugin/%.cpp,$(BUILD)/obj/%.o,$(SOURCES))
SO := $(BUILD)/hypr-notices.so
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

test: check-install test-settings
	@"$(CURDIR)/../tools/testguard" check

test-settings:
	@"$(CURDIR)/../tools/testguard" check
	@python3 -IB test/settings.py
	@python3 -IB test/receiver.py

check-install: $(SO)
	@../kickflip/tools/check_so.sh "$(SO)"
	@for hook in hooks/*; do bash -n "$$hook" || exit 1; done
	@luac -p hyprland/notices.lua

# Keep prior builds mapped by running sessions, and record the exact headers commit for the loader.
install: check-install
	install -d "$(PREFIX)"
	@set -eu; \
	hash=$$(sha256sum "$(SO)" | cut -c1-12); file=hypr-notices-$$hash.so; \
	commit=$$(strings -a "$(SO)" | sed -n 's/^NOTICES_BUILDINFO commit=\([0-9a-f]*\).*/\1/p'); \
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
	$(RM) "$(PREFIX)"/hypr-notices-*.so "$(PREFIX)/current" "$(PREFIX)/builds" "$(PREFIX)/source"
	-rmdir "$(PREFIX)" 2>/dev/null

clean:
	$(RM) -r "$(BUILD)/obj" "$(SO)"

.PHONY: all build check-install test test-settings install source-hash uninstall clean
