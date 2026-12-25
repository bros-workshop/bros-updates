#!/bin/bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# test/hooks.sh - bouncer's hooks against a throwaway HOME (env -i, HOME + all four XDG dirs sandboxed,
# HYPRBRO_NO_SYSTEMCTL=1, HYPRBRO_NO_LIVE=1). Checks results.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
COMP=$PWD
ROOT=$(dirname "$COMP")
SB=${SB:-$HOME/.cache/hyprbro/tmp/bouncer/hooksb}
rm -rf "$SB"
mkdir -p "$SB"/{.config,.local/share,.local/state,.cache,run}
pass=0 fail=0
ok() { echo "PASS $*"; pass=$((pass + 1)); }
bad() { echo "FAIL $*"; fail=$((fail + 1)); }
run() { env -i HOME="$SB" XDG_CONFIG_HOME="$SB/.config" XDG_DATA_HOME="$SB/.local/share" XDG_STATE_HOME="$SB/.local/state" \
        XDG_CACHE_HOME="$SB/.cache" XDG_RUNTIME_DIR="$SB/run" PATH="$PATH" HYPRBRO_ROOT="$ROOT" \
        HYPRBRO_NO_SYSTEMCTL=1 HYPRBRO_NO_LIVE=1 "$@"; }

# the release's `bro` on the PATH (docs/COMPONENTS.md §10): SUPER+L must call it, not the checkout
mkdir -p "$SB/.local/bin" && printf '#!/bin/sh\nexit 0\n' >"$SB/.local/bin/bro" && chmod +x "$SB/.local/bin/bro"
run "$COMP/hooks/install" >"$SB/install.out" 2>&1 && ok "install exits 0" || { bad "install ($(tail -3 "$SB/install.out"))"; }
bin="$SB/.local/lib/hyprbro/bouncer/bouncer"
# what `bro install` does after a successful install: register the component (runtime hooks self-guard on it)
mkdir -p "$SB/.local/state/hyprbro/installed" && echo "by=hooks.sh" >"$SB/.local/state/hyprbro/installed/bouncer"
[ -f "$SB/.local/lib/hyprbro/bouncer/fonts/chakra-petch/ChakraPetch-Light.ttf" ] && [ -f "$SB/.local/lib/hyprbro/bouncer/fonts/chakra-petch/OFL.txt" ] &&
    ok "fonts installed next to the binary (with their OFL)" || bad "fonts missing"
grep -q "fonts/orbitron/Orbitron-wght.ttf" "$SB/.local/state/hyprbro/manifest/bouncer.tsv" 2>/dev/null && ok "fonts recorded in the manifest" || bad "fonts not in the manifest"
# HyprBro Customize: the page (contract 1) and its thumbnails, recorded so uninstall removes them
page="$SB/.local/share/hyprbro/customize/bouncer.json"
python3 -I -c 'import json,sys; d=json.load(open(sys.argv[1])); assert d["contract"]==1 and d["id"]=="bouncer" and d["store"]["set"][:3]==["bro","lock","set"]' "$page" 2>/dev/null &&
    ok "customize page installed (contract 1, writes through bro lock set)" || bad "customize page missing or malformed"
nimg=$(python3 -I -c 'import json,sys,os; d=json.load(open(sys.argv[1])); ims=[c["preview"]["image"] for s in d["sections"] for o in s["options"] for c in o.get("choices",[]) if "image" in c["preview"]]; print(sum(os.path.exists(i) for i in ims), len(ims))' "$page" 2>/dev/null)
[ -n "$nimg" ] && [ "${nimg% *}" = "${nimg#* }" ] && [ "${nimg% *}" -ge 40 ] && ok "every thumbnail the page names exists ($nimg)" || bad "thumbnails: $nimg"
grep -q "customize/bouncer/crt-medium.jpg" "$SB/.local/state/hyprbro/manifest/bouncer.tsv" 2>/dev/null && ok "thumbnails recorded in the manifest" || bad "thumbnails not in the manifest"
frag="$SB/.config/hypr/hyprbro/60-bouncer.lua"
unit="$SB/.config/systemd/user/hyprbro-bouncer-watch.service"
[ -x "$bin" ] && ok "binary installed" || bad "binary missing"
grep -q -a BOUNCER-TEST-BUILD-DO-NOT-INSTALL "$bin" 2>/dev/null && bad "installed binary is a TEST build" || ok "installed binary has no test code"
out=$(run "$bin" lock --no-such-option 2>&1)
grep -q "unknown option" <<<"$out" && ! grep -q "supervisor exit" <<<"$out" && ok "bro lock answers without a log line" || bad "bro lock printed: $out"
[ -f "$frag" ] && ok "fragment written" || bad "fragment missing"
(luac5.5 -p "$frag" 2>/dev/null || luac -p "$frag") && ok "fragment compiles" || bad "fragment does not compile"
grep -q "@BRO@\|@BOUNCER@" "$frag" && bad "fragment placeholders not replaced" || ok "fragment placeholders replaced"
grep -q "local bro = \[\[$SB/.local/bin/bro\]\]" "$frag" && ! grep -q "$ROOT/bin/bro" "$frag" && ok "SUPER+L calls the release's bro (~/.local/bin/bro), not the checkout" || bad "fragment bro: $(grep 'local bro' "$frag")"
grep -q 'class = "^(hyprbro-bouncer-preview)$" }, float = true' "$frag" && ok "the preview window floats (window rule)" || bad "no preview window rule"
grep -q "ExecStart=$bin watch" "$unit" 2>/dev/null && ok "watcher unit points at the installed binary" || bad "unit wrong/missing"
# refusing a test build: point the install at a fake build dir holding the test binary
fake="$SB/fakecomp"
mkdir -p "$fake" && cp -r "$COMP/hooks" "$COMP/hypr" "$COMP/systemd" "$fake/" && cp "$COMP/build/bouncer-test" "$fake/test-binary"
printf '$(BUILD)/bouncer:\n\t@mkdir -p $(BUILD) && cp test-binary $@\n' >"$fake/Makefile"
if run env HYPRBRO_ROOT="$ROOT" "$fake/hooks/install" >"$SB/fake.out" 2>&1; then bad "install accepted a TEST build"
else grep -q "refusing to install a TEST build" "$SB/fake.out" && ok "install refuses a TEST build" || bad "test build refused for another reason: $(tail -1 "$SB/fake.out")"; fi
out=$(run "$COMP/hooks/doctor" 2>&1); rc=$?
case "$out" in "bouncer: "*) ok "doctor prints one line (rc=$rc): $out" ;; *) bad "doctor output: $out" ;; esac
echo '{"bouncer":{"style":"warp","dots":"gems"},"motif":"ring"}' >"$SB/deck.json"
out=$(run "$COMP/hooks/deck" "$SB/deck.json" 2>&1); rc=$?
[ $rc = 0 ] && grep -q "warp" <<<"$out" && ok "deck hook warns about an unknown style and exits 0" || bad "deck hook rc=$rc: $out"
for h in "send chill" bail unbail; do
    # shellcheck disable=SC2086
    run "$COMP/hooks/"$h >/dev/null 2>&1 && ok "$h exits 0 with no lock running" || bad "$h failed"
done
# bro lock set / unset / get / crt: validated by the binary, written to the deck (dry run: the command only)
lk() { run BRO_LOCK_DRY=1 HYPRBRO_DECK=/nonexistent "$COMP/bin/bro-lock" "$@" 2>&1; }
out=$(lk set background rainglass); [ "$out" = "bro deck set bouncer.background rainglass --all" ] && ok "bro lock set writes the deck: $out" || bad "bro lock set: $out"
out=$(lk set crt.level loud); rc=$?; [ $rc = 2 ] && grep -q "not one of" <<<"$out" && ok "bro lock set refuses a bad value (rc 2)" || bad "bro lock set bad value rc=$rc: $out"
out=$(lk set text.prompt "say the word"); [ "$out" = "bro deck set bouncer.text_prompt say\\ the\\ word --all" ] && ok "bro lock set takes custom copy" || bad "custom copy: $out"
out=$(lk unset crt); [ "$out" = "bro deck unset bouncer.crt --all" ] && ok "bro lock unset" || bad "bro lock unset: $out"
out=$(lk set --preview background plasma); grep -q "bro deck set bouncer.background plasma --all" <<<"$out" && grep -q "would show the live preview" <<<"$out" &&
    ok "bro lock set --preview (HyprBro Customize): writes, then shows it live" || bad "set --preview: $out"
python3 -I -c 'import json,sys; d=json.load(open(sys.argv[1])); assert d["store"]["set"][:4]==["bro","lock","set","{key}"] and d["guest"]==["bro","lock","preview","--follow"]' "$page" 2>/dev/null &&
    ok "the customize page saves through bro lock set and shows the lock screen in the page" || bad "page store: $(grep -A2 '"set"' "$page" | head -3 | xargs)"
out=$(lk get crt); [ "$out" = "medium" ] && ok "bro lock get crt = medium (the default)" || bad "bro lock get: $out"
out=$(lk crt up); grep -q "bro deck set bouncer.crt full --all" <<<"$out" && ok "bro lock crt up: medium -> full" || bad "bro lock crt up: $out"
# Use the same public owner commands and persisted deck as Studio's Scene choice.
bro() { run "$ROOT/bin/bro" "$@"; }
if [ "$(bro password get lock)" = on ] &&
   bro password set lock off && [ "$(bro password get lock)" = off ] &&
   bro password set lock on && [ "$(bro password get lock)" = on ] &&
   ! bro password set login off >"$SB/login.out" 2>&1 &&
   grep -q 'Sign-in can only be changed from your desktop' "$SB/login.out"; then
    ok "lock password round-trip and no live sign-in change in a sandbox"
else
    bad "password prompt settings"
fi
overrides="$SB/.config/hyprbro/deck-overrides.json"
if bro deck ride golden-era --no-hooks >"$SB/deck.out" 2>&1 &&
   bro lock set background rainglass >>"$SB/deck.out" 2>&1 &&
   bro deck set bouncer.background prism --deck golden-era >>"$SB/deck.out" 2>&1 &&
   bro lock set --preview --current background '"nightmarket"' >>"$SB/deck.out" 2>&1 &&
   [ "$(bro lock get background)" = nightmarket ] &&
   jq -e '.all.bouncer.background == "rainglass" and .decks["golden-era"].bouncer.background == "nightmarket"' "$overrides" >/dev/null; then
    ok "current-deck scene replaces a stronger selection without changing the machine choice"
else
    bad "current scene: $(tail -5 "$SB/deck.out")"
fi
cp "$overrides" "$SB/overrides.before"
if ! bro lock set background prism >"$SB/blocked.out" 2>&1 && grep -q 'current deck has its own lock scene' "$SB/blocked.out" &&
   cmp -s "$overrides" "$SB/overrides.before"; then
    ok "an ineffective machine-wide scene write explains the conflict before changing anything"
else
    bad "machine scene conflict: $(tail -5 "$SB/blocked.out")"
fi
printf '[background]\nscene = "prism"\n' >"$SB/.config/hyprbro/bouncer.toml"
if ! bro lock set --current background nightmarket >"$SB/blocked.out" 2>&1 && grep -q 'Bouncer settings file' "$SB/blocked.out" &&
   cmp -s "$overrides" "$SB/overrides.before" && bro lock outputs | jq -e '.background == "prism" and .output_overrides == {}' >/dev/null; then
    ok "a manual scene stays intact and Bouncer reports its effective value"
else
    bad "manual scene conflict: $(tail -5 "$SB/blocked.out")"
fi
rm "$SB/.config/hyprbro/bouncer.toml"
if run HYPRBRO_SEND=locked-in "$ROOT/bin/bro" lock outputs | jq -e '.background == "nightmarket" and (.scene_notice | startswith("Locked-in"))' >/dev/null; then
    ok "Locked-in reports why the saved scene does not render"
else
    bad "missing Locked-in scene notice"
fi
if bro lock unset --preview --current background >"$SB/unset.out" 2>&1 && [ "$(bro lock get background)" = rainglass ]; then
    ok "clearing the active deck's override restores the machine choice"
else
    bad "current scene reset: $(tail -5 "$SB/unset.out")"
fi

run "$COMP/hooks/install" >/dev/null 2>&1 && ok "install is idempotent" || bad "second install failed"
run "$COMP/hooks/install" --uninstall >/dev/null 2>&1 && ok "uninstall exits 0" || bad "uninstall failed"
[ ! -e "$bin" ] && [ ! -e "$frag" ] && [ ! -e "$unit" ] && ok "uninstall removed binary, fragment, unit" || bad "uninstall left files"
[ ! -e "$SB/.local/lib/hyprbro/bouncer" ] && ok "uninstall removed the fonts and the directory" || bad "uninstall left $(find "$SB/.local/lib/hyprbro/bouncer" | head -3 | xargs)"
[ ! -e "$page" ] && [ ! -e "$SB/.local/share/hyprbro/customize/bouncer" ] && ok "uninstall removed the customize page and thumbnails" || bad "uninstall left the customize page/thumbnails"
# An XDG path outside the disposable home must be refused.
if env -i HOME="$SB" XDG_CONFIG_HOME="$HOME/.config" PATH="$PATH" HYPRBRO_ROOT="$ROOT" HYPRBRO_NO_SYSTEMCTL=1 HYPRBRO_NO_LIVE=1 \
    "$COMP/hooks/install" >/dev/null 2>&1; then bad "install ran in a half-sandboxed env"; else ok "install refuses a half-sandboxed env"; fi
"$COMP/hooks/install-root" --dry-run >"$SB/root.out" 2>&1 && grep -Eq "would run: install -m 0644|PAM service .* is current" "$SB/root.out" && ok "install-root --dry-run plans the PAM file" || bad "install-root dry run: $(cat "$SB/root.out")"
echo "hooks: $pass passed, $fail failed"
[ $fail = 0 ]
