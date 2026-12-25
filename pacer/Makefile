# hypr-pacer (HyprBro "pacer" component; imported from ~/.local/src/hypr-pacer, see NOTES.md).
# Builds against the *package* headers in /usr/include/hyprland.
#
# HyprBro plugin contract:  make build | make test | make install [PREFIX=...] | make uninstall
#
# Note: /usr/share/pkgconfig/hyprland.pc may have been rewritten by hyprpm to point at
# /var/cache/hyprpm/<user>/headersRoot, so the Hyprland include dirs are given explicitly
# here and pkg-config is only used for the dependencies.

BUILD ?= build
HYPRLAND_INCLUDE ?= /usr/include/hyprland
CXX              ?= g++
HYPRBRO_LIB      ?= $(HOME)/.local/lib/hyprbro
PREFIX           ?= $(HYPRBRO_LIB)/pacer
CHECK            ?= ../core/lib/check_plugin.sh

DEPS     := aquamarine hyprutils hyprlang hyprgraphics hyprcursor pixman-1 libdrm wayland-server xkbcommon libinput cairo egl
COMMENT  := \#
ALLOWED  := $(shell grep -v '^[[:space:]]*$(COMMENT)' install/tested-minors | xargs)

CXXFLAGS ?= -O2
CXXFLAGS += -std=c++26 -fPIC -fno-lto -frtti -Wall -Wextra -Wno-unused-parameter -Wno-missing-field-initializers -Wno-narrowing -Wno-pointer-arith
CXXFLAGS += -I$(HYPRLAND_INCLUDE)/.. -I$(HYPRLAND_INCLUDE) -I$(HYPRLAND_INCLUDE)/protocols -I$(HYPRLAND_INCLUDE)/src
CXXFLAGS += $(shell pkg-config --cflags $(DEPS))
CXXFLAGS += -DPACER_ALLOWED_MINORS='"$(ALLOWED)"'
CXXFLAGS += $(EXTRA_CXXFLAGS)
LDFLAGS  += -shared -Wl,--no-undefined-version

SRC := $(wildcard src/*.cpp)
OBJ := $(patsubst src/%.cpp,$(BUILD)/%.o,$(SRC))
SO  := $(BUILD)/hypr-pacer.so

# test guard (docs/TEST-GUARD.md): refuse test targets outside a disposable home, before any prerequisite builds
ifneq ($(filter test%,$(MAKECMDGOALS)),)
$(if $(shell "$(CURDIR)/../tools/testguard" check >/dev/null 2>&1 && echo ok),,$(error hyprbro test guard: refusing to run outside a disposable home; run it as: tools/testguard run make $(MAKECMDGOALS)))
endif

all: $(SO)
build: $(SO)

test: check-install
	@"$(CURDIR)/../tools/testguard" check

# safe to dlopen into the installed Hyprland? (exports, headers == binary, every symbol resolves)
check-install: $(SO)
	$(CHECK) $(SO)

$(BUILD)/%.o: src/%.cpp src/Pacer.hpp src/Access.hpp src/PassElements.hpp install/tested-minors
	@mkdir -p $(BUILD)
	$(CXX) $(CXXFLAGS) -c $< -o $@

$(SO): $(OBJ)
	$(CXX) $(LDFLAGS) $(OBJ) -o $@

# Installs the .so under a per-build name + `current`, the Lua loader and the tested-minors list to
# $(PREFIX). Every file is written next to its target and renamed over it, so a running Hyprland that
# has the old .so mapped keeps working and a config parse never reads a half-written loader.
# A running Hyprland can never load a new build from a path it already dlopen()ed (C++ plugins stay
# mapped after unload), hence the per-build file names. The 4 newest builds are kept.
install: check-install
	install -d $(PREFIX)
	install -m 0644 install/pacer-loader.lua $(PREFIX)/loader.lua.new
	install -m 0644 install/tested-minors $(PREFIX)/tested-minors.new
	mv -f $(PREFIX)/tested-minors.new $(PREFIX)/tested-minors
	mv -f $(PREFIX)/loader.lua.new $(PREFIX)/loader.lua
	V=$$(sha256sum $(SO) | cut -c1-12); \
	install -m 0644 $(SO) $(PREFIX)/hypr-pacer-$$V.so && \
	echo "hypr-pacer-$$V.so" > $(PREFIX)/current.new && mv -f $(PREFIX)/current.new $(PREFIX)/current
	rm -f -- $(PREFIX)/current.off
	@ls -1t $(PREFIX)/hypr-pacer-*.so 2>/dev/null | tail -n +5 | xargs -r rm -f --

uninstall:
	rm -f -- $(PREFIX)/loader.lua $(PREFIX)/tested-minors $(PREFIX)/current $(PREFIX)/current.off $(PREFIX)/builds $(PREFIX)/hypr-pacer-*.so
	-rmdir $(PREFIX) 2>/dev/null

clean:
	rm -rf -- $(BUILD)

.PHONY: all build check-install test install uninstall clean
