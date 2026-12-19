# HID-BPF button-swap programs. One <vid>-<pid>-<bus>.bpf.c per model and connection (bus: usb or bt).
#   make          build every .bpf.c into ./prebuilt/ (the committed, shipped objects)
#   make OUT=dir  build into dir instead (the rebuild-and-compare test does this)
# Needs clang and the libbpf headers (both in the BrOS base). No bpftool, no kernel headers, no running kernel.
CLANG ?= clang
OUT   ?= prebuilt
SRC   := $(wildcard *.bpf.c)
OBJ   := $(patsubst %.bpf.c,$(OUT)/%.bpf.o,$(SRC))
# Paths are made relative so the object bytes do not depend on where the tree sits.
CFLAGS := -target bpf -O2 -g -Wall -Werror -D__TARGET_ARCH_x86 -I. -I/usr/include \
	-ffile-prefix-map=$(CURDIR)=. -fdebug-compilation-dir=.

all: $(OBJ)

$(OUT)/%.bpf.o: %.bpf.c hid_bpf_min.h
	@mkdir -p $(OUT)
	$(CLANG) $(CFLAGS) -c $< -o $@

.PHONY: all
