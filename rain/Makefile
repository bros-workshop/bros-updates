BUILD ?= build
PROTO = ../fluid/proto
LOCK = /usr/share/hyprland-protocols/protocols/hyprland-lock-notify-v1.xml
POWER = ../zone/proto/wlr-output-power-management-unstable-v1.xml
PKGS = wayland-client cairo
CXXFLAGS += -O2 -Wall -Wextra -std=c++17
# test guard (docs/TEST-GUARD.md): refuse test targets outside a disposable home, before any prerequisite builds
ifneq ($(filter test%,$(MAKECMDGOALS)),)
$(if $(shell "$(CURDIR)/../tools/testguard" check >/dev/null 2>&1 && echo ok),,$(error hyprbro test guard: refusing to run outside a disposable home; run it as: tools/testguard run make $(MAKECMDGOALS)))
endif

all: $(BUILD)/rain $(BUILD)/atlas.bin
.PHONY: all build test
build: all
test: all
	@"$(CURDIR)/../tools/testguard" check
	test/sandbox python3 -IB test/policy.py
	test/sandbox bash -ec 'frames=$$(mktemp -d "$$TMPDIR/test.XXXXXX"); trap "rm -rf -- $$frames" EXIT; $(BUILD)/rain --selftest $(BUILD)/atlas.bin "$$frames" 16; ! cmp -s "$$frames/000.png" "$$frames/015.png"'
	test/sandbox test/hooks
$(BUILD)/.dir:
	mkdir -p "$(BUILD)"
	touch "$@"
$(BUILD)/atlas.bin: atlas.py | $(BUILD)/.dir
	python3 -I $< $@
$(BUILD)/lock.xml: $(LOCK) | $(BUILD)/.dir
	cp $< $@
$(BUILD)/power.xml: $(POWER) | $(BUILD)/.dir
	cp $< $@
$(BUILD)/viewport.xml: $(PROTO)/viewporter.xml | $(BUILD)/.dir
	cp $< $@
$(BUILD)/layer.xml: $(PROTO)/wlr-layer-shell-unstable-v1.xml | $(BUILD)/.dir
	cp $< $@
$(BUILD)/xdg.xml: $(PROTO)/xdg-shell.xml | $(BUILD)/.dir
	cp $< $@
$(BUILD)/%.h: $(BUILD)/%.xml
	wayland-scanner client-header $< $@
$(BUILD)/%.c: $(BUILD)/%.xml
	wayland-scanner private-code $< $@
$(BUILD)/%.o: $(BUILD)/%.c
	$(CC) -O2 -c $< -o $@
$(BUILD)/rain: client.cpp scene.hpp blossoms.hpp $(addprefix $(BUILD)/,viewport.h viewport.o lock.h power.h layer.h lock.o power.o layer.o xdg.o)
	$(CXX) $(CXXFLAGS) $< -I$(BUILD) $(filter %.o,$^) $$(pkg-config --cflags --libs $(PKGS)) -o $@
