CFLAGS ?= -O2 -g -Wall -Wextra -Wno-unused-parameter
PKGS = ply-splash-core ply-splash-graphics
plyshot: plyshot.c
	$(CC) $(CFLAGS) $$(pkg-config --cflags $(PKGS)) -o $@ $< -rdynamic $$(pkg-config --libs $(PKGS)) -ldl
.PHONY: clean
clean:
	$(RM) plyshot
