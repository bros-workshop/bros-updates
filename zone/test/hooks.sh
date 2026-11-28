#!/bin/bash
# zone/test/hooks.sh - install / runtime hooks / uninstall of zone AND peaceout in a throwaway HOME.
# Everything runs from `env -i` with HOME + all four XDG dirs in the sandbox, HYPRBRO_NO_LIVE=1, no
# XDG_RUNTIME_DIR (so systemctl --user / the watcher socket can't reach the live session). The real ~/.config
# is checked with a canary. Uninstall must leave the sandbox HOME byte-identical.
set -uo pipefail
cd "$(dirname "$0")/../.." || exit 1
REPO=$PWD
OUT="${OUTROOT:-$HOME/.cache/hyprbro/tmp/zone}/hooks"
rm -rf "$OUT"
SB="$OUT/home"
mkdir -p "$SB/.config/hypr" "$SB/.local/state/hyprbro/installed" "$SB/.cache"
touch "$OUT/.canary"
pass=0 fail=0
ok() { echo "PASS $1"; pass=$((pass + 1)); }
no() { echo "FAIL $1${2:+ ($2)}"; fail=$((fail + 1)); }
run() { # hook-path args...
    env -i HOME="$SB" XDG_CONFIG_HOME="$SB/.config" XDG_DATA_HOME="$SB/.local/share" XDG_STATE_HOME="$SB/.local/state" \
        XDG_CACHE_HOME="$SB/.cache" PATH=/usr/local/bin:/usr/bin LANG=C.UTF-8 HYPRBRO_ROOT="$REPO" HYPRBRO_NO_LIVE=1 \
        HYPRBRO_TEST=1 PEACEOUT_TEST=1 HYPRBRO_YES=1 HYPRBRO_RUN_STAMP=test "$@"
}
snap() { (cd "$SB" && find . -path ./.cache -prune -o -type f -print0 | sort -z | xargs -0 sha256sum 2>/dev/null; find . -path ./.cache -prune -o -print | sort) >"$1"; }

snap "$OUT/before.txt"
for c in zone peaceout; do
    if run "$REPO/$c/hooks/install" >"$OUT/$c-install.log" 2>&1; then ok "$c: install"; else no "$c: install" "$(tail -3 "$OUT/$c-install.log")"; fi
done
L="$SB/.local/lib/hyprbro"
[ -x "$L/zone/hyprbro-zone" ] && ok "zone binary installed" || no "zone binary installed"
[ -x "$L/peaceout/hyprbro-peace" ] && [ -r "$L/peaceout/assets/glyphs.png" ] && ok "peaceout binary + glyphs installed" || no "peaceout installed"
U="$SB/.config/systemd/user/hyprbro-zone.service"
grep -q '^ExecStart=%h/.local/lib/hyprbro/zone/hyprbro-zone watch$' "$U" 2>/dev/null && ok "watcher unit uses %h" || no "watcher unit" "$(grep ExecStart "$U" 2>/dev/null)"
for f in 62-zone 63-peaceout; do
    F="$SB/.config/hypr/hyprbro/$f.lua"
    if [ -f "$F" ] && luac -p "$F" 2>/dev/null; then ok "fragment $f compiles"; else no "fragment $f"; fi
done
grep -q 'SUPER + ALT + Z' "$SB/.config/hypr/hyprbro/62-zone.lua" && ok "zone keybind in fragment" || no "zone keybind"
grep -q 'hl.unbind("SUPER + ALT + C")' "$SB/.config/hypr/hyprbro/63-peaceout.lua" && ok "peaceout takes over SUPER+ALT+C" || no "unbind"
[ ! -e "$SB/.config/hyprbro/zone.toml" ] && ok "zone.toml left to the user (not written)" || no "zone.toml written"
# fragments against a real Hyprland parser (verify mode needs a full config: wrap them)
if command -v Hyprland >/dev/null; then
    printf 'hl.config({ misc = { disable_hyprland_logo = true } })\ndofile("%s")\ndofile("%s")\n' \
        "$SB/.config/hypr/hyprbro/62-zone.lua" "$SB/.config/hypr/hyprbro/63-peaceout.lua" >"$OUT/verify.lua"
    mkdir -p -m 700 "$OUT/rt"
    if run XDG_RUNTIME_DIR="$OUT/rt" Hyprland --verify-config -c "$OUT/verify.lua" >"$OUT/verify.log" 2>&1 && ! grep -qi "error" "$OUT/verify.log"; then
        ok "Hyprland --verify-config accepts both fragments"
    else no "verify-config" "$(grep -i error "$OUT/verify.log" | head -2)"; fi
fi
# runtime hooks (registered so their self-guards let them run)
for c in zone peaceout; do printf 'time=test\n' >"$SB/.local/state/hyprbro/installed/$c"; done
for h in "zone/hooks/send chill" "zone/hooks/deck /dev/null" "zone/hooks/bail" "zone/hooks/unbail" "peaceout/hooks/bail"; do
    # shellcheck disable=SC2086
    if run $REPO/$h >/dev/null 2>&1; then ok "hook $h"; else no "hook $h"; fi
done
d=$(run bash -c ". $REPO/core/lib/hooks.sh; $REPO/zone/hooks/doctor"); rc=$?
[ "$rc" = 1 ] && [[ "$d" == "zone: idle watcher not running"* ]] && ok "zone doctor: watcher down = degraded ($d)" || no "zone doctor" "rc=$rc $d"
d=$(run bash -c ". $REPO/core/lib/hooks.sh; $REPO/peaceout/hooks/doctor"); rc=$?
[ "$rc" = 0 ] && ok "peaceout doctor: $d" || no "peaceout doctor" "rc=$rc $d"
rm -f "$SB/.local/state/hyprbro/installed/zone" "$SB/.local/state/hyprbro/installed/peaceout"
# idempotent re-install, then uninstall back to the original tree
run "$REPO/zone/hooks/install" >/dev/null 2>&1 && run "$REPO/peaceout/hooks/install" >/dev/null 2>&1 && ok "re-install (idempotent)" || no "re-install"
for c in peaceout zone; do run "$REPO/$c/hooks/install" --uninstall >"$OUT/$c-uninstall.log" 2>&1 || no "$c uninstall"; done
# core's own bookkeeping written by its helpers (reload stamp + reload.log, fragments.list), not ours
rm -rf "$SB/.local/state/hyprbro/reload" "$SB/.local/state/hyprbro/reload.log" "$SB/.local/state/hyprbro/fragments.list" \
    "$SB/.local/state/hyprbro/fragments.list.tmp" 2>/dev/null
snap "$OUT/after.txt"
if diff -q "$OUT/before.txt" "$OUT/after.txt" >/dev/null; then ok "uninstall leaves HOME byte-identical"
else no "uninstall leaves HOME identical" "$(diff "$OUT/before.txt" "$OUT/after.txt" | head -8 | tr '\n' ' ')"; fi
# canary: everything zone/peaceout hooks could write in the REAL home (both are installed live since round 2,
# so other components and services legitimately write elsewhere under ~/.config and ~/.local/state/hyprbro)
hits=$(find "$HOME/.config/hypr/hyprbro" "$HOME/.config/systemd/user" "$HOME/.local/lib/hyprbro/zone" \
    "$HOME/.local/lib/hyprbro/peaceout" "$HOME/.local/state/hyprbro/manifest" "$HOME/.config/hyprbro" \
    \( -name '6[23]-*' -o -name 'hyprbro-zone*' -o -path '*/hyprbro/zone/*' -o -path '*/hyprbro/peaceout/*' \
       -o -name 'zone.tsv' -o -name 'peaceout.tsv' -o -name 'zone.toml' \) -newer "$OUT/.canary" -print 2>/dev/null | head -5)
[ -z "$hits" ] && ok "canary: the real home's zone/peaceout files untouched" || no "canary" "$hits"
echo "hooks: $pass passed, $fail failed (logs in $OUT)"
[ "$fail" = 0 ]
