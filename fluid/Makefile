# cursor-fluid (HyprBro "fluid" component; imported from ~/.local/src/cursor-fluid, see NOTES.md).
#   make build | make test | make install [PREFIX=...] | make uninstall
PKGS     := wayland-client wayland-egl egl glesv2
CFLAGS   ?= -O2 -g
CFLAGS   += -Wall -Wextra -Wno-unused-parameter -std=gnu11 $(shell pkg-config --cflags $(PKGS)) -Iproto
LDLIBS   += $(shell pkg-config --libs $(PKGS)) -lm
PROTO_C  := proto/wlr-layer-shell-unstable-v1-protocol.c proto/xdg-shell-protocol.c proto/viewporter-protocol.c
PROTO_H  := proto/wlr-layer-shell-unstable-v1-client-protocol.h proto/xdg-shell-client-protocol.h proto/viewporter-client-protocol.h
HYPRBRO_LIB ?= $(HOME)/.local/lib/hyprbro
PREFIX   ?= $(HYPRBRO_LIB)/fluid
TESTDIR  ?= $(or $(TMPDIR),/tmp)

build: cursor-fluid hackerman-glyphs.bin

# Hackerman's glyph atlas (Rain Check's glyphs, baked from the installed fonts; nothing bundled)
hackerman-glyphs.bin: tools/bake-glyphs.py
	python3 -I tools/bake-glyphs.py $@

# headless renderer of the real simulation (EGL surfaceless: no compositor needed) for look previews
lookbook: tools/lookbook
tools/lookbook: tools/lookbook.c cursor-fluid.c $(wildcard effects/*.c effects/*.h) $(PROTO_C) $(PROTO_H)
	$(CC) $(CFLAGS) -o $@ tools/lookbook.c $(PROTO_C) $(LDLIBS) $(shell pkg-config --cflags --libs libpng)

# headless renderer of the mouse effects (EGL surfaceless) for previews, contact sheets, clips and GPU timings
fxbook: tools/fxbook
tools/fxbook: tools/fxbook.c cursor-fluid.c $(wildcard effects/*.c effects/*.h) $(PROTO_C) $(PROTO_H)
	$(CC) $(CFLAGS) -o $@ tools/fxbook.c $(PROTO_C) $(LDLIBS) $(shell pkg-config --cflags --libs libpng)

cursor-fluid: cursor-fluid.c $(wildcard effects/*.c effects/*.h) $(PROTO_C) $(PROTO_H)
	$(CC) $(CFLAGS) -o $@ cursor-fluid.c $(PROTO_C) $(LDLIBS)

proto/%-client-protocol.h: proto/%.xml
	wayland-scanner client-header $< $@

proto/%-protocol.c: proto/%.xml
	wayland-scanner private-code $< $@

# offscreen self-test (EGL, no compositor): renders 1280x720 and checks the frame is not empty
test: cursor-fluid
	$(CC) $(CFLAGS) -o "$(TESTDIR)/cursor-fluid-pause-test" test/pause.c $(PROTO_C) $(LDLIBS)
	"$(TESTDIR)/cursor-fluid-pause-test"
	./cursor-fluid --selftest $(TESTDIR)/cursor-fluid-selftest.rgba 20
	@python3 -I -c 'import sys; d = open(sys.argv[1], "rb").read(); n = sum(1 for i in range(0, len(d), 4096) if any(d[i:i+4096])); sys.exit(0 if len(d) == 1280*720*4 and n > 0 else 1)' $(TESTDIR)/cursor-fluid-selftest.rgba
	@echo "cursor-fluid selftest: ok"

install: cursor-fluid hackerman-glyphs.bin
	install -d $(PREFIX)
	install -m 0755 cursor-fluid $(PREFIX)/cursor-fluid.new
	mv -f $(PREFIX)/cursor-fluid.new $(PREFIX)/cursor-fluid
	install -m 0644 hackerman-glyphs.bin $(PREFIX)/hackerman-glyphs.bin

uninstall:
	rm -f -- $(PREFIX)/cursor-fluid $(PREFIX)/hackerman-glyphs.bin
	-rmdir $(PREFIX) 2>/dev/null

clean:
	rm -f -- cursor-fluid hackerman-glyphs.bin tools/lookbook tools/fxbook $(PROTO_C) $(PROTO_H)

.PHONY: build lookbook fxbook test install uninstall clean
