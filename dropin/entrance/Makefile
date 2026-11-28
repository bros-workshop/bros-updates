PKGS    := wayland-client wayland-egl egl glesv2
CFLAGS  ?= -O2 -g
CFLAGS  += -Wall -Wextra -Wno-unused-parameter -std=gnu11 $(shell pkg-config --cflags $(PKGS)) -Ibuild
LDLIBS  += $(shell pkg-config --libs $(PKGS)) -lm
XML     := proto/wlr-layer-shell-unstable-v1.xml
WLP     := $(shell pkg-config --variable=pkgdatadir wayland-protocols)
XDG     := $(WLP)/stable/xdg-shell/xdg-shell.xml
VPORT   := $(WLP)/stable/viewporter/viewporter.xml
FRAC    := $(WLP)/staging/fractional-scale/fractional-scale-v1.xml
# the house-style scanlines are bouncer's, compiled from its published file (one source of truth)
SCANLINES ?= ../../bouncer/shaders/scanlines.glsl
GEN     := build/wlr-layer-shell-unstable-v1-protocol.c build/wlr-layer-shell-unstable-v1-client-protocol.h \
           build/xdg-shell-protocol.c build/viewporter-protocol.c build/viewporter-client-protocol.h \
           build/fractional-scale-v1-protocol.c build/fractional-scale-v1-client-protocol.h build/scanlines-glsl.h

build/hyprbro-entrance: hyprbro-entrance.c $(GEN)
	$(CC) $(CFLAGS) -o $@ hyprbro-entrance.c $(filter %.c,$(GEN)) $(LDLIBS)

build/scanlines-glsl.h: $(SCANLINES)
	@mkdir -p build
	{ echo '/* generated from $(SCANLINES) by the Makefile: do not edit */'; echo 'static const char *SCANLINES_GLSL ='; \
	  sed -e 's/\\/\\\\/g' -e 's/"/\\"/g' -e 's/^/    "/' -e 's/$$/\\n"/' $<; echo '    ;'; } > $@

build/viewporter-protocol.c: $(VPORT)
	@mkdir -p build
	wayland-scanner private-code $< $@
build/viewporter-client-protocol.h: $(VPORT)
	@mkdir -p build
	wayland-scanner client-header $< $@
build/fractional-scale-v1-protocol.c: $(FRAC)
	@mkdir -p build
	wayland-scanner private-code $< $@
build/fractional-scale-v1-client-protocol.h: $(FRAC)
	@mkdir -p build
	wayland-scanner client-header $< $@

build/xdg-shell-protocol.c: $(XDG)
	@mkdir -p build
	wayland-scanner private-code $< $@

build/wlr-layer-shell-unstable-v1-client-protocol.h: $(XML)
	@mkdir -p build
	wayland-scanner client-header $< $@

build/wlr-layer-shell-unstable-v1-protocol.c: $(XML)
	@mkdir -p build
	wayland-scanner private-code $< $@

.PHONY: clean
clean:
	$(RM) -r build
