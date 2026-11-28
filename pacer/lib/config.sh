# shellcheck shell=bash
# pacer_conf KEY DEFAULT: a `bro pacer set` value from $HYPRBRO_CONFIG/pacer.conf
pacer_conf() {
    local v=""
    if [ -f "$HYPRBRO_CONFIG/pacer.conf" ]; then v=$(sed -n "s/^$1 *= *\([a-z]*\) *\$/\1/p" "$HYPRBRO_CONFIG/pacer.conf" | tail -n1); fi
    echo "${v:-$2}"
}
