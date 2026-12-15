CFLAGS ?= -O2 -g -Wall -Wextra -Wno-unused-parameter
BUILD ?= .
PKGS = ply-splash-core ply-splash-graphics
$(BUILD)/plyshot: plyshot.c
	@mkdir -p $(BUILD)
	$(CC) $(CFLAGS) $$(pkg-config --cflags $(PKGS)) -o $@ $< -rdynamic $$(pkg-config --libs $(PKGS)) -ldl
.PHONY: clean
clean:
	$(RM) $(BUILD)/plyshot
