# lift: build the small Wayland helper (load window, hands-off overlay, input watch). Everything else is
# python3 stdlib. `make` -> build/lift-helper; `make test` -> test/run.sh; `make install` copies the
# helper to $HYPRBRO_LIB/lift/ (hooks/install does this for you).
CC      ?= gcc
CFLAGS  ?= -O2 -g -Wall -Wextra -Wno-unused-parameter
PKGS    := wayland-client cairo
SCANNER := wayland-scanner
B       := build
PROTOS  := xdg-shell viewporter wlr-layer-shell-unstable-v1 ext-idle-notify-v1 wlr-virtual-pointer-unstable-v1
GEN_H   := $(PROTOS:%=$(B)/%-client-protocol.h)
GEN_C   := $(PROTOS:%=$(B)/%-protocol.c)
HYPRBRO_LIB ?= $(HOME)/.local/lib/hyprbro

all: $(B)/lift-helper

$(B)/%-client-protocol.h: proto/%.xml | $(B)
	$(SCANNER) client-header $< $@
$(B)/%-protocol.c: proto/%.xml | $(B)
	$(SCANNER) private-code $< $@
$(B):
	mkdir -p $(B)

$(B)/lift-helper: overlay/lift-helper.c $(GEN_H) $(GEN_C)
	$(CC) $(CFLAGS) -I$(B) -o $@ overlay/lift-helper.c $(GEN_C) $$(pkg-config --cflags --libs $(PKGS))

test:
	test/run.sh

install: $(B)/lift-helper
	install -Dm755 $(B)/lift-helper $(HYPRBRO_LIB)/lift/lift-helper

clean:
	rm -rf $(B)

.PHONY: all test install clean
