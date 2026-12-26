OUT ?= phone-door
$(OUT): phone-door.c
	cc -std=gnu17 -Wall -Wextra -Wshadow -Wconversion -Wno-sign-conversion -Werror -D_GNU_SOURCE -D_FORTIFY_SOURCE=3 -O2 \
	    -fstack-protector-strong -fstack-clash-protection -fcf-protection -fPIE $< -o $@ -pie -Wl,-z,relro,-z,now,--as-needed -s \
	    -lnftables -lsystemd
