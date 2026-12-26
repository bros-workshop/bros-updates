BUILD ?= build
CFLAGS ?= -O2
WARN = -std=gnu17 -Wall -Wextra -Wshadow -Werror -D_GNU_SOURCE -D_FORTIFY_SOURCE=3 -fstack-protector-strong -fPIE

ifneq ($(filter test%,$(MAKECMDGOALS)),)
$(if $(shell "$(CURDIR)/../tools/testguard" check >/dev/null 2>&1 && echo ok),,$(error hyprbro test guard: refusing to run outside a disposable home; run it as: tools/testguard run make $(MAKECMDGOALS)))
endif

build: $(BUILD)/bros-phone-notices $(BUILD)/bros-phone-android

# Only for the test. The real one is compiled by root (door/install).
$(BUILD)/phone-door: door/phone-door.c
	mkdir -p $(BUILD)
	$(MAKE) -s -C door OUT=$(abspath $@)

$(BUILD)/bros-phone-notices: notices/iphone.c
	mkdir -p $(BUILD)
	$(CC) $(WARN) $(CFLAGS) $< -o $@ -pie -Wl,-z,relro,-z,now,--as-needed -s $$(pkg-config --cflags --libs libsystemd)

$(BUILD)/bros-phone-android: notices/android.c
	mkdir -p $(BUILD)
	$(CC) $(WARN) $(CFLAGS) $< -o $@ -pie -Wl,-z,relro,-z,now,--as-needed -s $$(pkg-config --cflags --libs libsystemd libssl libcrypto)

test: build $(BUILD)/phone-door
	@"$(CURDIR)/../tools/testguard" check
	python3 -IB test/t_first.py
	python3 -IB test/t_sealed.py
	python3 -IB test/t_phone.py
	python3 -IB test/t_room.py
	python3 -IB test/t_window.py
	DOOR=$(abspath $(BUILD))/phone-door python3 -IB test/t_door.py
	python3 -IB test/t_iphone.py
	NOTICES=$(abspath $(BUILD))/bros-phone-android python3 -IB test/t_android.py

.PHONY: build test
