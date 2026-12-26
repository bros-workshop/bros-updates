# drip/Makefile - HyprBro Drip: the window FX plugin hypr-drip.so + its offscreen harness.
#
# Component contract (core's rebuild hook and drip/hooks/install call these):
#   make build                 plugin (build/hypr-drip.so) + load-safety check against the INSTALLED Hyprland
#   make test                  offline tests (tools/run_tests.sh): safety gate, sentinel, rules, fragment, hooks,
#                              shader build, optional Burn frame comparison against DRIP_BURN_REF
#   make stage PREFIX=DIR      per-build copy DIR/hypr-drip-<sha12>.so + its DIR/builds line; DIR/current untouched
#   make swap PREFIX=DIR TO=F  DIR/current = F (a staged build), atomically; loaded at the next config reload
#   make install PREFIX=DIR    stage + swap to it + keep the KEEP newest: DIR/current (its name), DIR/builds
#                              (name<TAB>hyprland commit<TAB>version<TAB>time, read by HyprBro's loader)
#   make uninstall PREFIX=DIR
# Development:
#   make harness               offscreen renderer (harness/render.sh drives it)
#   make plugin                just the .so
#   make nested S="basic ..."  nested-Hyprland scenarios (plugin/test/nested-test.sh; a window on your screen)
#   make shots                 refresh drip/shots/ (contact sheets of every effect)
BUILD ?= build
CXX      ?= g++
CXXFLAGS ?= -O2
CXXFLAGS += -Wall -Wextra -std=c++23 -fPIC
EFFECT_SRC := effect/BurnEffect.cpp effect/Effects.cpp effect/Kinds.cpp effect/passes/surface.cpp effect/passes/flames.cpp effect/passes/particles.cpp effect/passes/silk.cpp $(BUILD)/shaders.gen.cpp
EFFECT_HDR := ../core/lib/gl_program.h effect/BurnEffect.hpp effect/Effects.hpp effect/Pass.hpp effect/PebbleMesh.hpp effect/ShatterMesh.hpp effect/Silk.hpp effect/SmokeTheme.hpp effect/Weave.hpp effect/Eclipse.hpp effect/EclipseFx.hpp
PREFIX   ?=
PLUGIN_VARS := BUILD=$(BUILD) SHADERS_GEN=$(BUILD)/shaders.gen.cpp
KEEP     ?= 4
export TMPDIR ?= $(HOME)/.cache/hyprbro/tmp/drip

# test guard (docs/TEST-GUARD.md): refuse test targets outside a disposable home, before any prerequisite builds
ifneq ($(filter test%,$(MAKECMDGOALS)),)
$(if $(shell "$(CURDIR)/../tools/testguard" check >/dev/null 2>&1 && echo ok),,$(error hyprbro test guard: refusing to run outside a disposable home; run it as: tools/testguard run make $(MAKECMDGOALS)))
endif

all: build

$(BUILD)/shaders.gen.cpp: FORCE
	@# The generator preserves mtime when its inputs are identical.
	@mkdir -p $(BUILD)
	python3 tools/embed_shaders.py effect/glsl $@

$(BUILD)/harness: harness/harness.cpp ../core/lib/offscreen_egl.h ../kickflip/plugin/shaders.hpp ../kickflip/plugin/scanlines.glsl plugin/rules.cpp plugin/rules.hpp $(EFFECT_SRC) $(EFFECT_HDR)
	$(CXX) $(CXXFLAGS) -o $@ harness/harness.cpp plugin/rules.cpp $(EFFECT_SRC) $(shell pkg-config --cflags --libs egl glesv2)

harness: $(BUILD)/harness

# The cloth of Silk and Sleeve, without a screen.
$(BUILD)/test_silk: tools/test_silk.cpp $(EFFECT_SRC) $(EFFECT_HDR)
	$(CXX) $(CXXFLAGS) -o $@ tools/test_silk.cpp $(EFFECT_SRC) $(shell pkg-config --cflags --libs egl glesv2)

$(BUILD)/test-fire-context: tools/test_fire_context.cpp ../core/lib/gl_shared_context.hpp $(EFFECT_SRC) $(EFFECT_HDR)
	$(CXX) $(CXXFLAGS) -o $@ tools/test_fire_context.cpp $(EFFECT_SRC) $(shell pkg-config --cflags --libs egl glesv2 gbm)

test-fire-context: $(BUILD)/test-fire-context
	@"$(CURDIR)/../tools/testguard" check
	@passed=0; for backend in surfaceless device gbm; do \
		if $(BUILD)/test-fire-context "$$backend"; then passed=1; \
		elif [ $$? -eq 77 ]; then echo "SKIP $$backend: unavailable EGL backend or robust context"; \
		else exit 1; fi; \
	done; test "$$passed" = 1

plugin: $(BUILD)/shaders.gen.cpp
	@mkdir -p $(TMPDIR)
	$(MAKE) $(if $(filter 1,$(REBUILD_PLUGIN)),-B) -f plugin/plugin.mk $(PLUGIN_VARS)

$(BUILD)/check-rules: tools/check_rules.cpp plugin/rules.cpp plugin/rules.hpp effect/Kinds.cpp effect/Effects.hpp
	@mkdir -p $(BUILD) "$(TMPDIR)"
	$(CXX) -std=c++23 -O2 -o $@ tools/check_rules.cpp plugin/rules.cpp effect/Kinds.cpp

build: check-install

# Check the real binary before staging it. The mock desktop, crash simulations
# and shader regression suite belong to the developer target below.
check-install: plugin $(BUILD)/check-rules
	$(MAKE) -f plugin/plugin.mk $(PLUGIN_VARS) check
	@marker=$$(python3 -I tools/embed_shaders.py --source-id) && test -n "$$marker" && \
	    LC_ALL=C grep -aFq -- "$$marker" "$(BUILD)/hypr-drip.so"

test: $(BUILD)/check-rules
	@"$(CURDIR)/../tools/testguard" check
	@mkdir -p $(TMPDIR)
	BUILD=$(BUILD) tools/run_tests.sh

# stage: the per-build copy + its builds line (file, Hyprland commit, version, time), next to whatever is live;
# `current` (what HyprBro's loader loads) is NOT touched, so nothing changes in a running session.
stage: check-install
	@test -n "$(PREFIX)" || { echo "make stage/install: PREFIX=<dir> required (hooks/install passes \$$HYPRBRO_LIB/drip)" >&2; exit 2; }
	@install -d "$(PREFIX)"
	@V=$$(sha256sum $(BUILD)/hypr-drip.so | cut -c1-12); F=hypr-drip-$$V.so; \
	C=$$(strings -a $(BUILD)/hypr-drip.so | sed -n 's/^HYPRDRIP_BUILDINFO commit=\([0-9a-f]*\).*/\1/p' | head -n1); \
	T=$$(strings -a $(BUILD)/hypr-drip.so | sed -n 's/^HYPRDRIP_BUILDINFO .* tag=v\{0,1\}\([^ ]*\).*/\1/p' | head -n1); \
	install -m 0644 $(BUILD)/hypr-drip.so "$(PREFIX)/$$F.new" && mv -f "$(PREFIX)/$$F.new" "$(PREFIX)/$$F" && \
	{ awk -F'\t' -v f="$$F" '$$1 != f' "$(PREFIX)/builds" 2>/dev/null; printf '%s\t%s\t%s\t%s\n' "$$F" "$$C" "$$T" "$$(date +%s)"; } >"$(PREFIX)/builds.new" && \
	mv -f "$(PREFIX)/builds.new" "$(PREFIX)/builds" && \
	echo "staged $(PREFIX)/$$F (Hyprland commit $${C:0:12})"

# swap TO=hypr-drip-<sha12>.so: point `current` at a staged build, atomically. The next Hyprland config reload
# (bro hooks reload) unloads the old build and loads this one. Also the rollback: TO=<the previous file>.
swap:
	@test -n "$(PREFIX)" && test -n "$(TO)" || { echo "make swap: PREFIX=<dir> TO=hypr-drip-<sha12>.so required" >&2; exit 2; }
	@case "$(TO)" in */* | .*) echo "make swap: TO is a file name in PREFIX, not a path" >&2; exit 2 ;; esac
	@test -f "$(PREFIX)/$(TO)" || { echo "make swap: $(PREFIX)/$(TO) does not exist" >&2; exit 1; }
	@awk -F'\t' -v f="$(TO)" '$$1 == f { ok = 1 } END { exit !ok }' "$(PREFIX)/builds" 2>/dev/null || { echo "make swap: $(TO) has no line in builds (stage it first)" >&2; exit 1; }
	@echo "$(TO)" >"$(PREFIX)/current.new" && mv -f "$(PREFIX)/current.new" "$(PREFIX)/current" && \
	echo "current = $(TO): loaded at the next Hyprland config reload (bro hooks reload)"

# install = stage + swap to it + prune (hooks/install and Pin use this)
install: stage
	@V=$$(sha256sum $(BUILD)/hypr-drip.so | cut -c1-12); $(MAKE) -s swap PREFIX="$(PREFIX)" TO=hypr-drip-$$V.so >/dev/null && \
	echo "installed $(PREFIX)/hypr-drip-$$V.so (current)"
	@# keep the $(KEEP) newest builds (a running Hyprland keeps its mapped copy even if a file goes away)
	@cur=$$(cat "$(PREFIX)/current"); ls -1t "$(PREFIX)"/hypr-drip-*.so 2>/dev/null | grep -v "/$$cur$$" | tail -n +$(KEEP) | xargs -r rm -f --
	@awk -F'\t' -v d="$(PREFIX)" '{ if ((getline line < (d "/" $$1)) >= 0) print; close(d "/" $$1) }' "$(PREFIX)/builds" >"$(PREFIX)/builds.new" 2>/dev/null && \
	mv -f "$(PREFIX)/builds.new" "$(PREFIX)/builds" || rm -f "$(PREFIX)/builds.new"

uninstall:
	@test -n "$(PREFIX)" || { echo "make uninstall: PREFIX=<dir> required" >&2; exit 2; }
	rm -f "$(PREFIX)"/hypr-drip-*.so "$(PREFIX)/current" "$(PREFIX)/builds"
	-rmdir "$(PREFIX)" 2>/dev/null

$(BUILD)/hypr-drip.so: plugin

nested: plugin
	plugin/test/nested-test.sh $(S)

shots: harness
	tools/make_shots.sh

clean:
	rm -rf $(BUILD)

.PHONY: FORCE all harness plugin build check-install test test-fire-context stage swap install uninstall nested shots clean
