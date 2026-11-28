# shellcheck shell=bash
# fit_canary: fingerprint of everything Fit could ever write into the REAL home (its own files and lines).
# Tests take it before and after; a difference means a test leaked into the live config.
fit_canary() {
    local real c
    real=$(getent passwd "$(id -u)" | cut -d: -f6)
    c="$real/.config"
    {
        for f in "$c/gtk-3.0/hyprbro.css" "$c/gtk-4.0/hyprbro.css" "$c/kitty/hyprbro-fit.conf" "$c/kitty/hyprbro-colors.conf" \
                 "$c/uwsm/env.d/50-hyprbro-fit" "$c/fontconfig/conf.d/50-hyprbro-fit.conf" "$c/hypr/hyprbro/30-fit.lua" \
                 "$c/qt6ct/colors/hyprbro.conf" "$c/qt5ct/colors/hyprbro.conf" "$real/.local/state/hyprbro/fit"; do
            [ -e "$f" ] && echo "EXISTS $f"
        done
        grep -Hs 'hyprbro' "$c/gtk-3.0/gtk.css" "$c/gtk-4.0/gtk.css" "$c/kitty/kitty.conf" "$c/gtk-3.0/settings.ini" \
            "$c/gtk-4.0/settings.ini" "$c/qt6ct/qt6ct.conf" "$c/kdeglobals" "$real/.icons/default/index.theme"
        for f in "$real"/.local/share/icons/HyprBro*; do [ -e "$f" ] && echo "THEME $f"; done
    } | sha1sum | cut -c1-12
}
