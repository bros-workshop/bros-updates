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
all: $(BUILD)/figure.so $(BUILD)/surface $(BUILD)/hypr-bruddy.so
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
	$(MAKE) "$(BUILD)/world-sampler-test"
	python3 -B test/chat_page.py "$(BUILD)/world-sampler-test"
	@"$(CURDIR)/../tools/testguard" check
	python3 -IB test/slice.py
	python3 -IB test/mock-session.py
	python3 -IB test/turn.py
	$(MAKE) "$(BUILD)/ride-test"
	"$(BUILD)/ride-test"
	python3 -IB test/speech.py

$(BUILD)/world-sampler-test: test/world-sampler.cpp src/world-map.hpp src/world-sampler.hpp src/world-interior.hpp
	mkdir -p "$(BUILD)"
	$(CXX) -std=c++20 -O2 -Wall -Wextra "$<" $$(pkg-config --cflags --libs egl glesv2) -o "$@"

$(BUILD)/ride-test: test/ride.cpp src/world-ride.hpp ../kickflip/plugin/turn.hpp
	@mkdir -p "$(BUILD)"
	$(CXX) -std=c++23 -O1 -g -Wall -Wextra -fsanitize=address,undefined $< -o $@

$(BUILD)/workspace-client: test/workspace-client.c $(BUILD)/xdg.h $(BUILD)/xdg.o
	$(CC) -O2 -Wall -Wextra -Wno-unused-parameter -I"$(BUILD)" $< $(BUILD)/xdg.o $$(pkg-config --cflags --libs wayland-client cairo) -o "$@"

HYPRLAND_HEADERS ?= /usr/include/hyprland
PLUGIN_LIBS = pixman-1 libdrm hyprutils aquamarine hyprlang hyprgraphics hyprcursor egl glesv2 cairo pangocairo xkbcommon libinput wayland-server lua
$(BUILD)/hypr-bruddy.so: src/terrain-feed.cpp $(wildcard src/world-*.hpp) $(wildcard ../kickflip/plugin/*.hpp) ../core/lib/gl_program.h ../drip/plugin/safety.cpp ../drip/plugin/safety.hpp Makefile
	mkdir -p "$(BUILD)"
	$(CXX) -std=c++26 -O2 -fPIC -fno-gnu-unique -shared -Wall -Wextra -Wno-unused-parameter -Wno-missing-field-initializers \
	  -I"$(HYPRLAND_HEADERS)/.." -I"$(HYPRLAND_HEADERS)" -I"$(HYPRLAND_HEADERS)/src" -I"$(HYPRLAND_HEADERS)/protocols" \
	  -DSAFETY_PLUGIN='"hypr-bruddy"' -DSAFETY_ENV_PREFIX='"HYPRBRO_BRUDDY"' \
	  -DSAFETY_BUILDINFO_TAG='"BRUDDY_BUILDINFO"' -DSAFETY_ALLOWLIST='"0.57"' \
	  $$(pkg-config --cflags $(PLUGIN_LIBS)) "$<" ../drip/plugin/safety.cpp $$(pkg-config --libs glesv2) -o "$@"

$(BUILD)/figure.so: src/figure/offscreen.c src/figure/cloth.h ../core/lib/gl_program.h ../core/lib/offscreen_egl.h
	mkdir -p "$(BUILD)"
	$(CC) -std=c11 -O2 -Wall -Wextra -Werror -fPIC -shared "$<" -o "$@" -lEGL -lGL -lpng -lm

.PHONY: test-character
# Keep the native GL checks independent of the optional Cairo fallback test.
test-character:
	@"$(CURDIR)/../tools/testguard" check
	@mkdir -p "$(HOME)/.local/lib/hyprbro/bruddy"
	$(MAKE) BUILD="$(HOME)/.local/lib/hyprbro/bruddy" "$(HOME)/.local/lib/hyprbro/bruddy/figure.so"
	HYPRBRO_LIB="$(HOME)/.local/lib/hyprbro" LIBGL_ALWAYS_SOFTWARE=1 LP_NUM_THREADS=2 python3 -IB test/character.py
	HYPRBRO_LIB="$(HOME)/.local/lib/hyprbro" LIBGL_ALWAYS_SOFTWARE=1 LP_NUM_THREADS=2 python3 -IB test/stage.py
	HYPRBRO_LIB="$(HOME)/.local/lib/hyprbro" LIBGL_ALWAYS_SOFTWARE=1 LP_NUM_THREADS=2 python3 -IB test/clearance.py
	HYPRBRO_LIB="$(HOME)/.local/lib/hyprbro" LIBGL_ALWAYS_SOFTWARE=1 LP_NUM_THREADS=2 python3 -IB test/hangout.py
