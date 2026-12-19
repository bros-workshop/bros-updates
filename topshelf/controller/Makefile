# Controller button layout: the loader and the HID-BPF programs.
#   make            rebuild prebuilt/hid-layout, the committed loader that install-root installs (nothing compiles on a
#                   person's machine). OUT=dir builds there instead (the rebuild-and-compare test does this).
#                   Deterministic: fixed flags, relative paths, no build id, dynamic against libbpf.so.1.
#   make programs   rebuild bpf/prebuilt/*.bpf.o from the .bpf.c files (needs clang)
#   make dry ROOT=/fake [DRYOUT=file]   build a loader that only prints what it would load (used by the sandbox test;
#                   ROOT is the fake tree it reads, and it never calls libbpf)
CC ?= cc
CFLAGS ?= -O2
DRYOUT ?= hid-layout-dry
WARN := -Wall -Wextra -Werror

OUT ?= prebuilt
REPRO := -ffile-prefix-map=$(CURDIR)=. -fno-ident -Wl,--build-id=none -Wl,-z,noexecstack

all: $(OUT)/hid-layout

$(OUT)/hid-layout: hid-layout.c
	@mkdir -p $(OUT)
	$(CC) $(CFLAGS) $(WARN) $(REPRO) -o $@ $< -lbpf
	strip --strip-unneeded $@

dry: hid-layout.c
	$(CC) $(CFLAGS) -Wall -DHL_DRY -DROOT='"$(ROOT)"' -o $(DRYOUT) $< -lbpf

programs:
	$(MAKE) -C bpf

.PHONY: all dry programs
