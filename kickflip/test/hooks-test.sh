#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# kickflip/test/hooks-test.sh: run the component hooks against a throwaway HOME (env -i: HOME and all four
# XDG dirs inside the sandbox, HYPRBRO_NO_LIVE=1) and check what they write.
set -uo pipefail
here="$(cd "$(dirname "$0")/.." && pwd)"
root="$(dirname "$here")"
base="${TMPDIR:-${XDG_CACHE_HOME:-$HOME/.cache}/hyprbro/tmp/kickflip}"
mkdir -p "$base"
sb=$(mktemp -d "$base/hooks.XXXXXX")
fails=0
ok() { printf '  ok   %s\n' "$1"; }
bad() { printf '  FAIL %s\n' "$1"; fails=$((fails + 1)); }

run() { # hook args... (inside the sandbox)
    env -i PATH="$PATH" HOME="$sb" XDG_CONFIG_HOME="$sb/.config" XDG_DATA_HOME="$sb/.local/share" XDG_STATE_HOME="$sb/.local/state" \
        XDG_CACHE_HOME="$sb/.cache" HYPRBRO_ROOT="$root" HYPRBRO_NO_LIVE=1 TMPDIR="$sb/tmp" \
        HYPRBRO_STAGED_UPDATE="${HYPRBRO_STAGED_UPDATE:-}" HYPRBRO_INSTALL_LOCKED="${HYPRBRO_INSTALL_LOCKED:-}" \
        ${EXTRA_ENV:-} "$here/hooks/$1" "${@:2}"
}
frag="$sb/.config/hypr/hyprbro/50-kickflip.lua"
lib="$sb/.local/lib/hyprbro/kickflip"
mkdir -p "$sb/tmp" "$sb/.local/state/hyprbro/installed"
: >"$sb/.local/state/hyprbro/installed/kickflip"   # registered (runtime hooks self-guard on it)

# 0. contract: no build -> no fragment
run install --fragment >/dev/null 2>&1
# A PC with Halfpipe always has the packaged module.
packaged() { compgen -G "/usr/lib/bros-halfpipe/*/hypr-kickflip.so" >/dev/null; }
if packaged; then [ -f "$frag" ] && ok "packaged module -> fragment" || bad "no fragment for the packaged module"
else [ ! -f "$frag" ] && ok "no build -> no fragment" || bad "fragment written without a build"; fi
mkdir -p "$lib"; : >"$lib/hypr-kickflip-000000000000.so"; echo hypr-kickflip-000000000000.so >"$lib/current"

# 1. default fragment (no deck, no rig): enabled, live faces, starfield, golden-era palette
run install --fragment >/dev/null 2>&1 && [ -f "$frag" ] && ok "fragment written" || bad "fragment not written"
luac -p "$frag" 2>/dev/null && ok "fragment compiles (luac)" || bad "fragment does not compile"
env -i HOME="$sb" PATH="$PATH" lua "$here/test/window-binds.lua" "$frag" "$root/hypr/config/shortcuts.lua" &&
    ok "fragment replaces adopted monitor binds and keeps remaps" || bad "adopted bind precedence"
grep -q 'enabled = true,' "$frag" && grep -q 'faces = \[==\[live\]==\]' "$frag" && grep -q 'backdrop = \[==\[starfield\]==\]' "$frag" &&
    ok "defaults: enabled, live, starfield" || bad "defaults wrong"
grep -q 'HyprBro.load_plugin("kickflip")' "$frag" && ok "loads through the HyprBro plugin gate (HyprBro.load_plugin)" || bad "no plugin gate"
# round 2 defaults: wrap/prism off, one-face flicks, holo + rays on, no per-face wallpapers; each guarded by
# get_config so a reload that still has the old build loaded never sets an option it does not know
grep -q 'wrap = false,' "$frag" && grep -q 'prism = false,' "$frag" && grep -q 'flick_mode = \[==\[one\]==\]' "$frag" && grep -q 'flick_preset = \[==\[calmer\]==\]' "$frag" && grep -q 'holo = 0.7,' "$frag" &&
    grep -q 'rays = 0.7,' "$frag" && grep -q 'wallpapers = \[==\[\]==\]' "$frag" && grep -q 'wallpaper_fit = \[==\[cover\]==\]' "$frag" &&
    ok "defaults: wrap/prism off, one-face flick, holo 0.7, rays 0.7, no wallpapers" || bad "round-2 defaults wrong"
grep -q 'if hl.get_config("plugin.kickflip." .. k) ~= nil then kf\[k\] = v end' "$frag" && ok "round-2 options guarded per key" || bad "round-2 options not guarded"

grep -q 'edge_flip = true,' "$frag" && grep -q 'edge_flip_delay = 450,' "$frag" &&
    ok "edge flip enabled with a 450 ms dwell by default" || bad "edge flip defaults wrong"

# 2. deck: backdrop/bar/palette follow it
deck="$sb/deck.json"
cat >"$deck" <<'J'
{ "palette": { "rainbow": ["#112233", "#445566"], "accent": "#abcdef", "accent2": "#fedcba", "bg": "#010203" },
  "kickflip": { "enabled": true, "backdrop": "grid", "bar": "ride", "zoom": 0.8, "edge_flip": false, "edge_flip_delay": 600 } }
J
run deck "$deck" >/dev/null 2>&1
grep -q 'backdrop = \[==\[grid\]==\]' "$frag" && grep -q 'bar = \[==\[ride\]==\]' "$frag" && grep -q 'palette = \[==\[#112233 #445566\]==\]' "$frag" &&
    grep -q 'accent = \[==\[#abcdef\]==\]' "$frag" && grep -q 'zoom = 0.8,' "$frag" && ok "deck applied (grid, ride, palette, accent, zoom)" || bad "deck not applied"
grep -q 'edge_flip = false,' "$frag" && grep -q 'edge_flip_delay = 600,' "$frag" &&
    ok "edge flip toggle and delay follow the deck" || bad "edge flip settings not applied"
echo '{ "kickflip": { "backdrop": "lava-lamp", "enabled": false, "edge_flip_delay": 99 } }' >"$deck"
out=$(run deck "$deck" 2>&1)
grep -q 'backdrop = \[==\[starfield\]==\]' "$frag" && grep -q 'enabled = false,' "$frag" && grep -q "lava-lamp" <<<"$out" &&
    ok "unknown backdrop -> starfield with a heads-up; enabled=false honored" || bad "bad deck values not handled"
grep -q 'edge_flip_delay = 450,' "$frag" && ok "invalid edge delay uses 450 ms" || bad "invalid edge delay written"
rm -f "$deck"

# 2b. round-2 deck keys: wrap, prism, flick, embers backdrop, per-face wallpapers (+ Noctalia's fill mode)
cat >"$deck" <<'J'
{ "kickflip": { "wrap": true, "prism": true, "flick": "calmest", "backdrop": "embers" },
  "wallpapers": ["/w/one.jpg", "/w/two two.png", "", 7, "/w/three.webp"], "noctalia": { "wallpaper_fill": "fit" } }
J
run deck "$deck" >/dev/null 2>&1
grep -q 'wrap = true,' "$frag" && grep -q 'prism = true,' "$frag" && grep -q 'flick_mode = \[==\[momentum\]==\]' "$frag" && grep -q 'flick_preset = \[==\[calmest\]==\]' "$frag" &&
    grep -q 'backdrop = \[==\[embers\]==\]' "$frag" && grep -q 'wallpapers = \[==\[/w/one.jpg;/w/two two.png;/w/three.webp\]==\]' "$frag" &&
    grep -q 'wallpaper_fit = \[==\[contain\]==\]' "$frag" && luac -p "$frag" &&
    ok "deck: wrap, prism, calmest, embers, wallpapers list (bad entries dropped), fill fit -> contain" || bad "round-2 deck keys not applied: $(grep -E 'wrap|prism|flick_preset|backdrop|wallpaper' "$frag" | tr -s ' ')"
# longboard's contract: $HYPRBRO_STATE/wallpapers.json (display copies preferred, the rule, the crossfade)
mkdir -p "$sb/.local/state/hyprbro" "$sb/walls"
for n in 1 2 3; do : >"$sb/walls/d$n.jpg"; done
cat >"$sb/.local/state/hyprbro/wallpapers.json" <<J
{"version": 1, "mode": "continuation", "rule": "cycle", "cycle": ["/w/a.jpg", "/w/b.jpg", "/w/c.jpg"],
 "display": ["$sb/walls/d1.jpg", "$sb/walls/d2.jpg", "$sb/walls/d3.jpg"], "transition_ms": 300}
J
run deck "$deck" >/dev/null 2>&1
grep -q "wallpapers = \[==\[$sb/walls/d1.jpg;$sb/walls/d2.jpg;$sb/walls/d3.jpg\]==\]" "$frag" && grep -q 'wallpaper_wait = 0.45,' "$frag" &&
    ok "wallpapers.json: display copies, cycle rule, wait = crossfade + 150 ms" || bad "wallpapers.json not applied: $(grep -E 'wallpaper' "$frag" | tr -s ' ')"
rm -f "$sb/walls/d2.jpg"
jq '.rule = "first"' "$sb/.local/state/hyprbro/wallpapers.json" >"$sb/wp.tmp" && mv "$sb/wp.tmp" "$sb/.local/state/hyprbro/wallpapers.json"
run deck "$deck" >/dev/null 2>&1
grep -q 'wallpapers = \[==\[1=/w/a.jpg;2=/w/b.jpg;3=/w/c.jpg;/w/a.jpg\]==\]' "$frag" &&
    ok "wallpapers.json: a display copy missing -> originals; rule first -> pins + panel 1 beyond" || bad "fallback/first wrong: $(grep -E 'wallpapers =' "$frag" | tr -s ' ')"
jq '.mode = "single" | .cycle = ["/w/a.jpg"]' "$sb/.local/state/hyprbro/wallpapers.json" >"$sb/wp.tmp" && mv "$sb/wp.tmp" "$sb/.local/state/hyprbro/wallpapers.json"
run deck "$deck" >/dev/null 2>&1
grep -q 'wallpapers = \[==\[\]==\]' "$frag" && ok "wallpapers.json single mode: no per-face wallpapers" || bad "single mode wrong"
rm -f "$sb/.local/state/hyprbro/wallpapers.json"
echo '{ "kickflip": { "flick": "wild", "backdrop": "rain" } }' >"$deck"
run deck "$deck" >/dev/null 2>&1
grep -q 'flick_mode = \[==\[one\]==\]' "$frag" && grep -q 'backdrop = \[==\[rain\]==\]' "$frag" &&
    ok "invalid flick mode uses one; rain backdrop" || bad "flick/rain wrong"

echo '{ "kickflip": { "flick": "momentum" } }' >"$deck"
run deck "$deck" >/dev/null 2>&1
grep -q 'flick_mode = \[==\[momentum\]==\]' "$frag" && grep -q 'flick_preset = \[==\[calmer\]==\]' "$frag" &&
    ok "momentum uses the previous default projection" || bad "momentum fragment wrong"
rm -f "$deck"

# 3. send levels (and the profile line that tells `hyprctl kickflip` who chose what)
mkdir -p "$sb/.local/state/hyprbro"
echo '{"level": "chill", "reasons": ["on battery"]}' >"$sb/.local/state/hyprbro/send.json"
run send chill >/dev/null 2>&1
grep -q 'profile = \[==\[Send chill (on battery): faces snapshot, reflection 0.0, holo 0.35, rays 0.0 | deck ' "$frag" && grep -q 'walls = true,' "$frag" &&
    grep -q 'settle = \[==\[tight\]==\]' "$frag" && ok "profile names the Send level and its reason; walls on, settle tight" ||
    bad "profile/walls/settle wrong: $(grep -E 'profile|walls =|settle' "$frag" | tr -s ' ')"
rm -f "$sb/.local/state/hyprbro/send.json"
grep -q 'faces = \[==\[snapshot\]==\]' "$frag" && grep -q 'reflection = 0.0,' "$frag" && grep -q 'holo = 0.35,' "$frag" && grep -q 'rays = 0.0,' "$frag" &&
    ok "chill: snapshot faces, no reflection, half holo, no rays" || bad "chill wrong"
run send locked-in >/dev/null 2>&1
grep -q 'enabled = false,' "$frag" && ok "locked-in: cube off" || bad "locked-in wrong"
run send full-send >/dev/null 2>&1
grep -q 'enabled = true,' "$frag" && grep -q 'faces = \[==\[live\]==\]' "$frag" && ok "full-send: live faces" || bad "full-send wrong"

# 4. rig tier potato -> cheap faces even at full-send
mkdir -p "$sb/.config/hyprbro"; echo '{ "tier": "potato" }' >"$sb/.config/hyprbro/rig.json"
run send full-send >/dev/null 2>&1
grep -q 'faces = \[==\[snapshot\]==\]' "$frag" && grep -q 'rays = 0.0,' "$frag" && ok "potato rig: snapshot faces, no rays" || bad "potato rig ignored"
rm -f "$sb/.config/hyprbro/rig.json"

# 4b. the look's deck keys (lingo's request): full strength from the deck, chill scales it like the defaults
echo '{ "kickflip": { "holo": 1.2, "rays": 0, "reflection": 0.5, "rays_ambient": 1.4, "rays_mix": 0.2 } }' >"$deck"
run deck "$deck" >/dev/null 2>&1
grep -q 'holo = 1.2,' "$frag" && grep -q 'rays = 0,' "$frag" && grep -q 'reflection = 0.5,' "$frag" &&
    grep -q 'rays_ambient = 1.4,' "$frag" && grep -q 'rays_mix = 0.2,' "$frag" &&
    ok "deck kickflip.holo/rays/reflection/rays_ambient/rays_mix set the full-strength look" || bad "deck look keys wrong: $(grep -E 'holo =|rays =|reflection =' "$frag" | tr -s ' ')"
cp "$deck" "$sb/.local/state/hyprbro/deck.json"
run send chill >/dev/null 2>&1
grep -q 'holo = 0.60,' "$frag" && grep -q 'rays = 0.0,' "$frag" && grep -q 'reflection = 0.0,' "$frag" &&
    ok "chill halves the deck's holo, no rays, no reflection" || bad "chill with deck look keys wrong: $(grep -E 'holo =|rays =|reflection =' "$frag" | tr -s ' ')"
rm -f "$deck" "$sb/.local/state/hyprbro/deck.json"
run send full-send >/dev/null 2>&1
grep -q 'holo = 0.7,' "$frag" && grep -q 'rays = 0.7,' "$frag" && ok "back to the approved look without the keys" || bad "defaults not restored"

# 5. doctor (no live Hyprland in the sandbox)
echo hypr-kickflip-missing.so >"$lib/current"
d=$(run doctor 2>&1); rc=$?
if packaged; then [ "$rc" = 0 ] && ok "doctor uses the packaged module: $d" || bad "doctor with the packaged module: rc=$rc '$d'"
else [ "$rc" = 2 ] && grep -q "missing" <<<"$d" && ok "doctor with a missing build: exit 2 ($d)" || bad "doctor: rc=$rc '$d'"; fi
echo hypr-kickflip-000000000000.so >"$lib/current"
d=$(run doctor 2>&1); rc=$?
[ "$rc" = 0 ] && grep -q "kickflip: ok" <<<"$d" && ok "doctor with a build: $d" || bad "doctor with build: rc=$rc '$d'"

# 6. env guard: HOME sandboxed but XDG_CONFIG_HOME pointing elsewhere -> refuse (exit 3), write nothing
other=$(mktemp -d "$base/other.XXXXXX")
env -i PATH="$PATH" HOME="$sb" XDG_CONFIG_HOME="$other" HYPRBRO_ROOT="$root" HYPRBRO_NO_LIVE=1 "$here/hooks/install" --fragment >/dev/null 2>&1
rc=$?
[ "$rc" = 3 ] && [ -z "$(ls -A "$other")" ] && ok "half-sandboxed env refused (exit 3), nothing written" || bad "env guard: rc=$rc, wrote: $(ls -A "$other")"
rmdir "$other" 2>/dev/null

# 6b. runtime hooks of an unregistered component do nothing
rm -f "$sb/.local/state/hyprbro/installed/kickflip"
cp "$frag" "$sb/frag.before"
run send locked-in >/dev/null 2>&1
cmp -s "$frag" "$sb/frag.before" && ok "unregistered: send hook is a no-op" || bad "unregistered component's send hook rewrote the fragment"
: >"$sb/.local/state/hyprbro/installed/kickflip"

# 7. uninstall removes the fragment
run install --uninstall >/dev/null 2>&1
[ ! -f "$frag" ] && ok "uninstall removed the fragment" || bad "fragment still there after uninstall"

rm -rf -- "$sb"
[ "$fails" = 0 ] && echo "hooks-test: all passed" || { echo "hooks-test: $fails FAILED"; exit 1; }
