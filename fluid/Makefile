# cursor-fluid (HyprBro "fluid" component; imported from ~/.local/src/cursor-fluid, see NOTES.md).
#   make build | make test | make install [PREFIX=...] | make uninstall
# BUILD: where the outputs go (default: beside the sources, as always). The installer passes a fresh directory.
BUILD    ?= .
O        := $(if $(filter .,$(BUILD)),,$(BUILD)/)
PKGS     := wayland-client wayland-egl egl glesv2
CFLAGS   ?= -O2
CFLAGS   += -Wall -Wextra -Wno-unused-parameter -std=gnu11 $(shell pkg-config --cflags $(PKGS)) -I$(O)proto
LDLIBS   += $(shell pkg-config --libs $(PKGS)) -lm
PROTO_C  := $(O)proto/wlr-layer-shell-unstable-v1-protocol.c $(O)proto/xdg-shell-protocol.c $(O)proto/viewporter-protocol.c $(O)proto/ext-idle-notify-v1-protocol.c $(O)proto/hyprland-surface-v1-protocol.c
PROTO_H  := $(O)proto/wlr-layer-shell-unstable-v1-client-protocol.h $(O)proto/xdg-shell-client-protocol.h $(O)proto/viewporter-client-protocol.h $(O)proto/ext-idle-notify-v1-client-protocol.h $(O)proto/hyprland-surface-v1-client-protocol.h
HYPRBRO_LIB ?= $(HOME)/.local/lib/hyprbro
PREFIX   ?= $(HYPRBRO_LIB)/fluid
TESTDIR  ?= $(or $(TMPDIR),/tmp)

# test guard (docs/TEST-GUARD.md): refuse test targets outside a disposable home, before any prerequisite builds
ifneq ($(filter test%,$(MAKECMDGOALS)),)
$(if $(shell "$(CURDIR)/../tools/testguard" check >/dev/null 2>&1 && echo ok),,$(error hyprbro test guard: refusing to run outside a disposable home; run it as: tools/testguard run make $(MAKECMDGOALS)))
endif

build: $(O)cursor-fluid $(O)hackerman-glyphs.bin

# Hackerman's glyph atlas (Rain Check's glyphs, baked from the installed fonts; nothing bundled)
$(O)hackerman-glyphs.bin: tools/bake-glyphs.py
	@mkdir -p $(@D)
	python3 -I tools/bake-glyphs.py $@.tmp && mv -f $@.tmp $@

# headless renderer of the real simulation (EGL surfaceless: no compositor needed) for look previews
lookbook: $(O)tools/lookbook
$(O)tools/lookbook: tools/lookbook.c cursor-fluid.c $(wildcard effects/*.c effects/*.h) $(PROTO_C) $(PROTO_H)
	@mkdir -p $(@D)
	$(CC) $(CFLAGS) -o $@ tools/lookbook.c $(PROTO_C) $(LDLIBS) $(shell pkg-config --cflags --libs libpng)

# headless renderer of the mouse effects (EGL surfaceless) for previews, contact sheets, clips and GPU timings
fxbook: $(O)tools/fxbook
$(O)tools/fxbook: tools/fxbook.c cursor-fluid.c $(wildcard effects/*.c effects/*.h) $(wildcard ../outline/pass/*.h) $(PROTO_C) $(PROTO_H)
	@mkdir -p $(@D)
	$(CC) $(CFLAGS) -o $@ tools/fxbook.c $(PROTO_C) $(LDLIBS) $(shell pkg-config --cflags --libs libpng)

$(O)cursor-fluid: cursor-fluid.c $(wildcard effects/*.c effects/*.h) $(PROTO_C) $(PROTO_H)
	@mkdir -p $(@D)
	$(CC) $(CFLAGS) -o $@ cursor-fluid.c $(PROTO_C) $(LDLIBS)

$(O)proto/%-client-protocol.h: proto/%.xml
	@mkdir -p $(@D)
	wayland-scanner client-header $< $@.tmp && mv -f $@.tmp $@

$(O)proto/%-protocol.c: proto/%.xml
	@mkdir -p $(@D)
	wayland-scanner private-code $< $@.tmp && mv -f $@.tmp $@

test: check-install
	@"$(CURDIR)/../tools/testguard" check
	$(CC) $(CFLAGS) -o "$(TESTDIR)/cursor-fluid-pause-test" test/pause.c $(PROTO_C) $(LDLIBS)
	"$(TESTDIR)/cursor-fluid-pause-test"

# Render the production binary offscreen (EGL, no compositor) and check the frame is not empty.
check-install: $(O)cursor-fluid
	@set -e; frame=$$(mktemp "$(TESTDIR)/cursor-fluid.XXXXXXXX"); trap 'rm -f -- "$$frame"' EXIT; \
	$(if $(O),$(O)cursor-fluid,./cursor-fluid) --selftest "$$frame" 20; \
	python3 -I -c 'import sys; d = open(sys.argv[1], "rb").read(); n = sum(1 for i in range(0, len(d), 4096) if any(d[i:i+4096])); sys.exit(0 if len(d) == 1280*720*4 and n > 0 else 1)' "$$frame"
	@echo "cursor-fluid selftest: ok"

install: $(O)cursor-fluid $(O)hackerman-glyphs.bin
	install -d $(PREFIX)
	install -m 0755 $(O)cursor-fluid $(PREFIX)/cursor-fluid.new
	mv -f $(PREFIX)/cursor-fluid.new $(PREFIX)/cursor-fluid
	install -m 0644 $(O)hackerman-glyphs.bin $(PREFIX)/hackerman-glyphs.bin

uninstall:
	rm -f -- $(PREFIX)/cursor-fluid $(PREFIX)/hackerman-glyphs.bin
	-rmdir $(PREFIX) 2>/dev/null

clean:
	rm -f -- $(O)cursor-fluid $(O)hackerman-glyphs.bin $(O)tools/lookbook $(O)tools/fxbook $(PROTO_C) $(PROTO_H)

.PHONY: build lookbook fxbook check-install test install uninstall clean
