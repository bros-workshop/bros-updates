BUILD ?= build
PROTOS = layer viewport idle lock power fraction xdg
layer = ../fluid/proto/wlr-layer-shell-unstable-v1.xml
viewport = ../fluid/proto/viewporter.xml
xdg = ../fluid/proto/xdg-shell.xml
idle = ../zone/proto/ext-idle-notify-v1.xml
lock = ../zone/proto/hyprland-lock-notify-v1.xml
power = ../zone/proto/wlr-output-power-management-unstable-v1.xml
fraction = ../zone/proto/fractional-scale-v1.xml
# test guard (docs/TEST-GUARD.md): refuse test targets outside a disposable home, before any prerequisite builds
ifneq ($(filter test%,$(MAKECMDGOALS)),)
$(if $(shell "$(CURDIR)/../tools/testguard" check >/dev/null 2>&1 && echo ok),,$(error hyprbro test guard: refusing to run outside a disposable home; run it as: tools/testguard run make $(MAKECMDGOALS)))
endif

.PHONY: all test
all: $(BUILD)/surface
define protocol
$(BUILD)/$(1).h: $$($(1))
	mkdir -p "$(BUILD)"
	wayland-scanner client-header $$< $$@
$(BUILD)/$(1).c: $$($(1))
	mkdir -p "$(BUILD)"
	wayland-scanner private-code $$< $$@
endef
$(foreach proto,$(PROTOS),$(eval $(call protocol,$(proto))))
$(BUILD)/%.o: $(BUILD)/%.c
	$(CC) -Wall -Wextra -c "$<" -o "$@"
$(BUILD)/surface: src/surface.c $(addprefix $(BUILD)/,$(addsuffix .h,$(PROTOS)) $(addsuffix .o,$(PROTOS)))
	$(CC) -O2 -Wall -Wextra -Werror -I"$(BUILD)" $< $(filter %.o,$^) $$(pkg-config --cflags --libs wayland-client cairo) -o "$@"
test:
	@"$(CURDIR)/../tools/testguard" check
	python3 -IB test/slice.py
	python3 -IB test/mock-session.py
