# Speak Easy: hold a key and talk into any text box.
#
#   make build      build/speakeasy, the sign and the typing. Started by the key, gone when the words are in.
#   make test       the words, the cutting and the program itself on a pretend desktop. Never a microphone.
#   make pictures   every state of the sign as a PNG
BUILD   ?= build
PKGS    := wayland-client pangocairo cairo json-c xkbcommon
CC      ?= cc
CFLAGS  ?= -O2
WARN    := -Wall -Wextra -Wno-unused-parameter -Wshadow -Wformat=2 -Wno-missing-field-initializers
HARDEN  := -fstack-protector-strong -D_FORTIFY_SOURCE=3 -fPIE
BASE    := -std=gnu11 $(WARN) $(HARDEN) $(shell pkg-config --cflags $(PKGS)) -I$(BUILD)/proto
LDFLAGS += -pie -Wl,-z,relro,-z,now -Wl,--as-needed
LDLIBS  += $(shell pkg-config --libs $(PKGS)) -lm
PROTOS  := input-method-unstable-v2 virtual-keyboard-unstable-v1 text-input-unstable-v3 wlr-layer-shell-unstable-v1 \
           viewporter fractional-scale-v1 cursor-shape-v1 tablet-v2 xdg-shell
PROTO_H := $(PROTOS:%=$(BUILD)/proto/%-client-protocol.h)
OBJ     := $(BUILD)/main.o $(BUILD)/desk.o $(BUILD)/sign.o $(PROTOS:%=$(BUILD)/proto/%.o)

# test guard (docs/TEST-GUARD.md): refuse test targets outside a disposable home, before any prerequisite builds
ifneq ($(filter test%,$(MAKECMDGOALS)),)
$(if $(shell "$(CURDIR)/../tools/testguard" check >/dev/null 2>&1 && echo ok),,$(error hyprbro test guard: refusing to run outside a disposable home; run it as: tools/testguard run make $(MAKECMDGOALS)))
endif

build: $(BUILD)/speakeasy

$(BUILD)/proto/%-client-protocol.h: proto/%.xml
	@mkdir -p $(@D)
	wayland-scanner client-header $< $@.tmp && mv -f $@.tmp $@
$(BUILD)/proto/%-server-protocol.h: proto/%.xml
	@mkdir -p $(@D)
	wayland-scanner server-header $< $@.tmp && mv -f $@.tmp $@
$(BUILD)/proto/%-protocol.c: proto/%.xml
	@mkdir -p $(@D)
	wayland-scanner private-code $< $@.tmp && mv -f $@.tmp $@
$(BUILD)/proto/%.o: $(BUILD)/proto/%-protocol.c
	$(CC) $(CFLAGS) $(BASE) -c -o $@ $<
$(BUILD)/%.o: src/%.c src/sign.h src/desk.h $(PROTO_H)
	@mkdir -p $(@D)
	$(CC) $(CFLAGS) $(BASE) -c -o $@ $<
$(BUILD)/speakeasy: $(OBJ)
	$(CC) $(CFLAGS) -s $^ $(LDFLAGS) $(LDLIBS) -o $@

$(BUILD)/pictures: test/pictures.c $(BUILD)/sign.o
	$(CC) $(CFLAGS) $(BASE) $^ $(LDFLAGS) $(LDLIBS) -o $@
pictures: $(BUILD)/pictures
	@mkdir -p $(BUILD)/states
	$< ../longboard/decks/golden-era/deck.json 2 $(BUILD)/states

SERVED  := input-method-unstable-v2 virtual-keyboard-unstable-v1 wlr-layer-shell-unstable-v1 viewporter
$(BUILD)/pretend: test/pretend.c $(SERVED:%=$(BUILD)/proto/%-server-protocol.h) $(PROTOS:%=$(BUILD)/proto/%.o)
	$(CC) $(CFLAGS) $(BASE) $(shell pkg-config --cflags wayland-server) $< $(PROTOS:%=$(BUILD)/proto/%.o) $(LDFLAGS) $(shell pkg-config --libs wayland-server) $(LDLIBS) -o $@
test: test-words test-kit test-sign
	@"$(CURDIR)/../tools/testguard" check
test-words:
	@"$(CURDIR)/../tools/testguard" check
	python3 -B test/t_words.py
test-kit:
	@"$(CURDIR)/../tools/testguard" check
	python3 -B test/t_kit.py
test-sign: $(BUILD)/speakeasy $(BUILD)/pretend $(BUILD)/pictures
	@"$(CURDIR)/../tools/testguard" check
	SPEAKEASY_TOOLS=$(abspath $(BUILD)) python3 -B test/t_sign.py

.PHONY: build pictures test test-words test-kit test-sign
.SECONDARY:
