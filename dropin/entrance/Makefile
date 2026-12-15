BUILD ?= build
PKGS    := wayland-client wayland-egl egl glesv2
CFLAGS  ?= -O2 -g
CFLAGS  += -Wall -Wextra -Wno-unused-parameter -std=gnu11 $(shell pkg-config --cflags $(PKGS)) -I$(BUILD)
LDLIBS  += $(shell pkg-config --libs $(PKGS)) -lm
XML     := proto/wlr-layer-shell-unstable-v1.xml
WLP     := $(shell pkg-config --variable=pkgdatadir wayland-protocols)
XDG     := $(WLP)/stable/xdg-shell/xdg-shell.xml
VPORT   := $(WLP)/stable/viewporter/viewporter.xml
FRAC    := $(WLP)/staging/fractional-scale/fractional-scale-v1.xml
# the house-style scanlines are bouncer's, compiled from its published file (one source of truth)
SCANLINES ?= ../../bouncer/shaders/scanlines.glsl
GEN     := $(BUILD)/wlr-layer-shell-unstable-v1-protocol.c $(BUILD)/wlr-layer-shell-unstable-v1-client-protocol.h \
           $(BUILD)/xdg-shell-protocol.c $(BUILD)/viewporter-protocol.c $(BUILD)/viewporter-client-protocol.h \
           $(BUILD)/fractional-scale-v1-protocol.c $(BUILD)/fractional-scale-v1-client-protocol.h $(BUILD)/scanlines-glsl.h

$(BUILD)/hyprbro-entrance: hyprbro-entrance.c $(GEN)
	$(CC) $(CFLAGS) -o $@ hyprbro-entrance.c $(filter %.c,$(GEN)) $(LDLIBS)

$(BUILD)/scanlines-glsl.h: $(SCANLINES)
	@mkdir -p $(BUILD)
	{ echo '/* generated from $(SCANLINES) by the Makefile: do not edit */'; echo 'static const char *SCANLINES_GLSL ='; \
	  sed -e 's/\\/\\\\/g' -e 's/"/\\"/g' -e 's/^/    "/' -e 's/$$/\\n"/' $<; echo '    ;'; } > $@.tmp && mv -f $@.tmp $@

$(BUILD)/viewporter-protocol.c: $(VPORT)
	@mkdir -p $(BUILD)
	wayland-scanner private-code $< $@.tmp && mv -f $@.tmp $@
$(BUILD)/viewporter-client-protocol.h: $(VPORT)
	@mkdir -p $(BUILD)
	wayland-scanner client-header $< $@.tmp && mv -f $@.tmp $@
$(BUILD)/fractional-scale-v1-protocol.c: $(FRAC)
	@mkdir -p $(BUILD)
	wayland-scanner private-code $< $@.tmp && mv -f $@.tmp $@
$(BUILD)/fractional-scale-v1-client-protocol.h: $(FRAC)
	@mkdir -p $(BUILD)
	wayland-scanner client-header $< $@.tmp && mv -f $@.tmp $@

$(BUILD)/xdg-shell-protocol.c: $(XDG)
	@mkdir -p $(BUILD)
	wayland-scanner private-code $< $@.tmp && mv -f $@.tmp $@

$(BUILD)/wlr-layer-shell-unstable-v1-client-protocol.h: $(XML)
	@mkdir -p $(BUILD)
	wayland-scanner client-header $< $@.tmp && mv -f $@.tmp $@

$(BUILD)/wlr-layer-shell-unstable-v1-protocol.c: $(XML)
	@mkdir -p $(BUILD)
	wayland-scanner private-code $< $@.tmp && mv -f $@.tmp $@

.PHONY: clean
clean:
	$(RM) -r $(BUILD)
