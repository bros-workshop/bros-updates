# peek - Quick Peek: press Space on a file and see it. C11, Wayland and shared memory, no GPU context.
#   make            the peek, the box that reads files, its parts, and Dolphin's plugin into $(BUILD)
#   make install PREFIX=$(HYPRBRO_LIB)/peek
#   make test       through tools/testguard run
BUILD ?= build
ZONE    := ../zone
CC      ?= cc
CXX     ?= c++
CFLAGS  ?= -O2 -ftree-vectorize
WARN    := -Wall -Wextra -Wno-unused-parameter -Wshadow -Wformat=2 -Wno-format-nonliteral -Wno-missing-field-initializers
HARDEN  := -fstack-protector-strong -D_FORTIFY_SOURCE=3
BASE    := -std=gnu11 $(WARN) $(HARDEN) -I$(BUILD)/proto -Isrc
LINK    := -Wl,-z,relro,-z,now -Wl,--as-needed

PEEK_PK := wayland-client xkbcommon pangocairo cairo glib-2.0 json-c
pic_PK  := libraw libpng libjpeg
svg_PK  := cairo librsvg-2.0
media_PK := libavformat libavcodec libavutil libswscale libswresample pangocairo cairo
page_PK := poppler-glib cairo
words_PK := pangocairo cairo md4c
list_PK := pangocairo cairo libarchive
font_PK := pangocairo cairo cairo-ft freetype2
office_PK := pangocairo cairo libarchive expat libjpeg
PARTS   := pic svg media page words list font office
# what more than one part is made of
page_SRC := src/pages.c
words_SRC := src/rich.c
office_SRC := src/rich.c src/pages.c

PROTOS  := wlr-layer-shell-unstable-v1 viewporter fractional-scale-v1 cursor-shape-v1 xdg-shell tablet-v2
OWN     := alpha-modifier-v1
ALLP    := $(PROTOS) $(OWN)
PROTO_H := $(ALLP:%=$(BUILD)/proto/%-client-protocol.h)
SRC     := peek boxes small draw wl
OBJ     := $(SRC:%=$(BUILD)/peek/%.o) $(BUILD)/peek/util.o $(ALLP:%=$(BUILD)/proto/%.o)
PREFIX  ?= $(HOME)/.local/lib/hyprbro/peek
KF      := /usr/include/KF6
MOC     := /usr/lib/qt6/moc
DOLPHIN := /usr/lib/libdolphinprivate.so.6
vpath %.xml proto $(ZONE)/proto

ifneq ($(filter test%,$(MAKECMDGOALS)),)
$(if $(shell "$(CURDIR)/../tools/testguard" check >/dev/null 2>&1 && echo ok),,$(error hyprbro test guard: refusing to run outside a disposable home; run it as: tools/testguard run make $(MAKECMDGOALS)))
endif

all: $(BUILD)/hyprbro-peek $(BUILD)/hyprbro-peek-box $(PARTS:%=$(BUILD)/peek-%.so) $(if $(wildcard $(DOLPHIN)),$(BUILD)/hyprbropeek.so)

$(BUILD)/proto/%-client-protocol.h: %.xml
	@mkdir -p $(BUILD)/proto
	wayland-scanner client-header $< $@.tmp && mv -f $@.tmp $@
$(BUILD)/proto/%-protocol.c: %.xml
	@mkdir -p $(BUILD)/proto
	wayland-scanner private-code $< $@.tmp && mv -f $@.tmp $@
$(BUILD)/proto/%.o: $(BUILD)/proto/%-protocol.c $(PROTO_H)
	$(CC) $(CFLAGS) $(BASE) -fPIE -c -o $@ $<
$(BUILD)/peek/util.o: $(ZONE)/src/common/util.c $(ZONE)/src/common/bro.h
	@mkdir -p $(BUILD)/peek
	$(CC) $(CFLAGS) $(BASE) -fPIE $(shell pkg-config --cflags json-c wayland-client) -c -o $@ $<
$(BUILD)/peek/%.o: src/%.c src/peek.h src/proto.h $(PROTO_H)
	@mkdir -p $(BUILD)/peek
	$(CC) $(CFLAGS) $(BASE) -fPIE -I$(ZONE)/src/common $(shell pkg-config --cflags $(PEEK_PK)) -c -o $@ $<
$(BUILD)/hyprbro-peek: $(OBJ)
	$(CC) $(CFLAGS) -pie $(LINK) -o $@ $^ $(shell pkg-config --libs $(PEEK_PK)) -lm

$(BUILD)/hyprbro-peek-box: src/box.c src/scale.c src/box.h src/proto.h
	@mkdir -p $(BUILD)
	$(CC) $(CFLAGS) $(BASE) -fPIE -pie -rdynamic $(LINK) -o $@ src/box.c src/scale.c -lseccomp -lm
$(BUILD)/peek-%.so: src/%.c src/rich.c src/rich.h src/pages.c src/pages.h src/slides.h src/box.h src/proto.h src/doc.h
	@mkdir -p $(BUILD)
	$(CC) $(CFLAGS) $(BASE) -fPIC -shared -fvisibility=hidden $(shell pkg-config --cflags $($*_PK)) $(LINK) -o $@ $< $($*_SRC) $(shell pkg-config --libs $($*_PK)) -lm

$(BUILD)/peekplugin.moc: dolphin/peekplugin.cpp dolphin/peekplugin.json
	@mkdir -p $(BUILD)
	$(MOC) -Idolphin -I$(KF)/KIOCore -I$(KF)/KCoreAddons $(shell pkg-config --cflags-only-I Qt6Core) $< -o $@
$(BUILD)/hyprbropeek.so: dolphin/peekplugin.cpp $(BUILD)/peekplugin.moc
	$(CXX) -std=c++20 -O2 -fPIC -shared -fvisibility=hidden -Wall -I$(BUILD) -Idolphin -isystem $(KF)/KIOCore -isystem $(KF)/KCoreAddons -isystem $(KF)/KIO \
	    $(shell pkg-config --cflags Qt6Widgets Qt6DBus) $(LINK) -o $@ $< $(DOLPHIN) -lKF6KIOCore -lKF6CoreAddons $(shell pkg-config --libs Qt6Widgets Qt6DBus)

$(BUILD)/driver.so: test/driver.cpp
	@mkdir -p $(BUILD)
	$(MOC) -I$(KF)/KIOCore $(shell pkg-config --cflags-only-I Qt6Core) $< -o $(BUILD)/driver.moc
	$(CXX) -std=c++20 -O1 -fPIC -shared -I$(BUILD) -I$(KF)/KIOCore -I$(KF)/KCoreAddons -I$(KF)/KIO $(shell pkg-config --cflags Qt6Widgets Qt6Test) \
	    $< -o $@ $(DOLPHIN) -lKF6KIOCore $(shell pkg-config --libs Qt6Widgets Qt6Test)

# the desktop's side of the protocols, for the peek's window without a desktop
$(BUILD)/proto/%-server-protocol.h: %.xml
	@mkdir -p $(BUILD)/proto
	wayland-scanner server-header $< $@.tmp && mv -f $@.tmp $@
$(BUILD)/stand: test/stand.c $(ALLP:%=$(BUILD)/proto/%-server-protocol.h) $(ALLP:%=$(BUILD)/proto/%.o)
	$(CC) -O2 -std=gnu11 -Wall -I$(BUILD)/proto $(shell pkg-config --cflags wayland-server xkbcommon) -o $@ test/stand.c $(ALLP:%=$(BUILD)/proto/%.o) $(shell pkg-config --libs wayland-server xkbcommon) -lm

test: all $(BUILD)/driver.so $(BUILD)/stand
	@"$(CURDIR)/../tools/testguard" check
	test/run.sh "$(abspath $(BUILD))"

install: all
	install -d $(PREFIX) $(PREFIX)/plugins/kf6/overlayicon
	for f in hyprbro-peek hyprbro-peek-box $(PARTS:%=peek-%.so); do install -m 0755 $(BUILD)/$$f $(PREFIX)/$$f.new && mv -f $(PREFIX)/$$f.new $(PREFIX)/$$f || exit 1; done
	if [ -f $(BUILD)/hyprbropeek.so ]; then install -m 0755 $(BUILD)/hyprbropeek.so $(PREFIX)/plugins/kf6/overlayicon/hyprbropeek.so.new && mv -f $(PREFIX)/plugins/kf6/overlayicon/hyprbropeek.so.new $(PREFIX)/plugins/kf6/overlayicon/hyprbropeek.so; fi

# Use the release builder's Dolphin. Its private library is part of the source stamp.
ready: all
	install -d prebuilt
	install -m755 $(BUILD)/hyprbro-peek $(BUILD)/hyprbro-peek-box $(PARTS:%=$(BUILD)/peek-%.so) $(BUILD)/hyprbropeek.so prebuilt/
	cd .. && sha256sum peek/Makefile peek/src/* peek/dolphin/* peek/proto/* zone/src/common/* zone/proto/* $(DOLPHIN) | sha256sum > peek/prebuilt/source

clean:
	rm -rf $(BUILD)

.PHONY: all test install ready clean
.SECONDARY:
