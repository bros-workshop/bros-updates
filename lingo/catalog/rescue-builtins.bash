# Generated from Lingo catalog handlers.
bro_catalog_builtin() {
    if [[ "${1-}" == left && "${2-}" == on && "${3-}" == read ]]; then
        bro_catalog_handler=misses bro_catalog_words=3
        return 0
    fi
    if [[ "${1-}" == whats && "${2-}" == new ]]; then
        bro_catalog_handler=whats-new bro_catalog_words=2
        return 0
    fi
    if [[ "${1-}" == lingo && "${2-}" == misses ]]; then
        bro_catalog_handler=misses bro_catalog_words=2
        return 0
    fi
    if [[ "${1-}" == left-on-read ]]; then
        bro_catalog_handler=misses bro_catalog_words=1
        return 0
    fi
    if [[ "${1-}" == leftonread ]]; then
        bro_catalog_handler=misses bro_catalog_words=1
        return 0
    fi
    return 1
}

bro_catalog_menu() {
    printf '%s
' '  whats new   read what changed in this BrOS release'
    printf '%s
' '  left on read see which command and sentence misses keep coming back'
    :
}
