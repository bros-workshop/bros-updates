# kickflip: hypr-kickflip.so for Hyprland 0.57 (headers of the INSTALLED hyprland package).
#
#   make build                 build/hypr-kickflip.so (+ symbol check against the installed Hyprland)
#   make test                  physics unit test, fragment/hook tests in a sandbox HOME, Lua syntax, shellcheck
#   make nested                nested-Hyprland scenarios (test/nested-test.sh; a window appears on your screen)
#   make install [PREFIX=DIR]  install into DIR (default $HYPRBRO_LIB/kickflip = ~/.local/lib/hyprbro/kickflip)
#   make uninstall [PREFIX=DIR]
#
# Same build rules as hypr-burn/hypr-pacer/drip: GCC (Hyprland's compiler), -fno-gnu-unique (dlclose really
# unloads), -Wl,-z,now (a missing Hyprland symbol fails dlopen cleanly), headers from /usr/include/hyprland
# (not hyprland.pc, which hyprpm may rewrite), only GLESv2/EGL linked (everything else from the process).
# plugin/safety.{hpp,cpp} is drip's shared HyprBro safety module, configured here with -DSAFETY_*.

HYPRLAND_HEADERS ?= /usr/include/hyprland
CXX              := g++
OPT              ?= -O2
BUILD            ?= build
HYPRBRO_LIB      ?= $(HOME)/.local/lib/hyprbro
PREFIX           ?= $(HYPRBRO_LIB)/kickflip
VERSION          := 0.1.0
GIT_REV          := $(shell git -C $(CURDIR) rev-parse --short=10 HEAD 2>/dev/null || echo nogit)

DEPS       := pixman-1 libdrm hyprutils aquamarine hyprlang hyprgraphics hyprcursor egl glesv2 cairo pangocairo xkbcommon libinput wayland-server lua
DEP_CFLAGS := $(shell pkg-config --cflags $(DEPS))
HL_INC     := -I$(HYPRLAND_HEADERS) -I$(HYPRLAND_HEADERS)/src -I$(HYPRLAND_HEADERS)/protocols -I/usr/include

CXXFLAGS := -std=c++26 $(OPT) -fPIC -fno-gnu-unique -Wall -Wextra -Wno-unused-parameter -Wno-missing-field-initializers -Wno-narrowing \
            -DWLR_USE_UNSTABLE -DKICKFLIP_VERSION='"$(VERSION)+$(GIT_REV)"' $(HL_INC) $(DEP_CFLAGS) \
            -DSAFETY_PLUGIN='"hypr-kickflip"' -DSAFETY_ENV_PREFIX='"HYPRBRO_KICKFLIP"' -DSAFETY_BUILDINFO_TAG='"KICKFLIP_BUILDINFO"' \
            -DSAFETY_ALLOWLIST='"0.57"'
LDFLAGS  := -shared -Wl,-z,now -Wl,-z,relro $(shell pkg-config --libs glesv2 egl)

SRC := $(sort $(wildcard plugin/*.cpp))
OBJ := $(patsubst plugin/%.cpp,$(BUILD)/obj/%.o,$(SRC))
# fingerprint of everything that goes into the .so: hooks/install rebuilds when it differs from $(PREFIX)/source
SRC_HASH = $(shell cat $(sort $(wildcard $(CURDIR)/plugin/*.cpp $(CURDIR)/plugin/*.hpp $(CURDIR)/plugin/*.glsl)) $(CURDIR)/Makefile $(CURDIR)/../core/lib/gl_program.h $(CURDIR)/../core/lib/gl_shared_context.hpp | sha256sum | cut -c1-16)
SO  := $(BUILD)/hypr-kickflip.so

# test guard (docs/TEST-GUARD.md): refuse test targets outside a disposable home, before any prerequisite builds
ifneq ($(filter test%,$(MAKECMDGOALS)),)
$(if $(shell "$(CURDIR)/../tools/testguard" check >/dev/null 2>&1 && echo ok),,$(error hyprbro test guard: refusing to run outside a disposable home; run it as: tools/testguard run make $(MAKECMDGOALS)))
endif

all: build

build: check-install

check-install: check

$(BUILD)/obj/cube_renderer.o: ../core/lib/gl_program.h ../core/lib/gl_shared_context.hpp

$(BUILD)/obj/%.o: plugin/%.cpp $(wildcard plugin/*.hpp) plugin/scanlines.glsl
	@mkdir -p $(dir $@)
	$(CXX) $(CXXFLAGS) -c $< -o $@

$(SO): $(OBJ)
	$(CXX) $(OBJ) $(LDFLAGS) -o $@.tmp && mv -f $@.tmp $@
	@echo "built $@"

# every undefined symbol must be provided by Hyprland or a library it already loaded
check: $(SO)
	@tools/check_so.sh $(SO)

test: $(BUILD)/physics_test $(BUILD)/hand_test
	@"$(CURDIR)/../tools/testguard" check
	$(BUILD)/physics_test
	$(BUILD)/hand_test
	luac -p test/nested.lua
	@for f in hooks/*; do bash -n "$$f" || exit 1; done
	@test/hooks-test.sh
	@if command -v shellcheck >/dev/null; then shellcheck -S warning -x hooks/* test/*.sh tools/*.sh; fi
	@if [ -f ../bouncer/shaders/scanlines.glsl ] && ! cmp -s plugin/scanlines.glsl ../bouncer/shaders/scanlines.glsl; then \
		echo "warning: plugin/scanlines.glsl differs from bouncer/shaders/scanlines.glsl (house-style source): re-copy it"; fi
	@echo "kickflip tests OK"

$(BUILD)/physics_test: test/physics_test.cpp plugin/physics.hpp
	@mkdir -p $(BUILD)
	$(CXX) -std=c++26 -O1 -g -Wall -Wextra -fsanitize=address,undefined -Iplugin -o $@ test/physics_test.cpp

$(BUILD)/hand_test: test/hand_test.cpp plugin/hand.hpp plugin/physics.hpp
	@mkdir -p $(BUILD)
	$(CXX) -std=c++26 -O1 -g -Wall -Wextra -fsanitize=address,undefined -Iplugin -o $@ test/hand_test.cpp

nested: build
	test/nested-test.sh suite

# Installs the .so under a per-build name, points `current` at it and records "<file>\t<hyprland commit>"
# in `builds` (HyprBro's loader picks the build made for the running Hyprland from it; `bro pin` maintains
# it). A running Hyprland never re-dlopens a path it already mapped, so every build gets its own file.
# Old builds stay (a session may still have one mapped); `make uninstall` removes them all.
install: check-install
	install -d "$(PREFIX)"
	@V=$$(sha256sum $(SO) | cut -c1-12); F=hypr-kickflip-$$V.so; \
	C=$$(strings -a $(SO) | sed -n 's/^KICKFLIP_BUILDINFO commit=\([0-9a-f]*\).*/\1/p' | head -n1); \
	install -m 0644 $(SO) "$(PREFIX)/$$F.new" && mv -f "$(PREFIX)/$$F.new" "$(PREFIX)/$$F" && \
	{ grep -v "^$$F	" "$(PREFIX)/builds" 2>/dev/null; printf '%s\t%s\n' "$$F" "$$C"; } >"$(PREFIX)/builds.new" && \
	mv -f "$(PREFIX)/builds.new" "$(PREFIX)/builds" && \
	echo "$$F" >"$(PREFIX)/current.new" && mv -f "$(PREFIX)/current.new" "$(PREFIX)/current" && \
	echo "$(SRC_HASH)" >"$(PREFIX)/source.new" && mv -f "$(PREFIX)/source.new" "$(PREFIX)/source" && \
	echo "installed $(PREFIX)/$$F (Hyprland commit $${C:0:12}, sources $(SRC_HASH))"

source-hash:
	@echo "$(SRC_HASH)"

uninstall:
	@test -n "$(PREFIX)" || { echo "make uninstall: PREFIX=<dir> required" >&2; exit 2; }
	$(RM) "$(PREFIX)"/hypr-kickflip-*.so "$(PREFIX)/current" "$(PREFIX)/builds" "$(PREFIX)/source"
	-rmdir "$(PREFIX)" 2>/dev/null

clean:
	$(RM) -r $(BUILD)/obj $(SO) $(BUILD)/physics_test $(BUILD)/hand_test

.PHONY: all build check check-install test nested install uninstall clean source-hash
