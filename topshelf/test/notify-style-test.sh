#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# topshelf/test/notify-style-test.sh - who shows notifications (notify_style) and the Prism toast wiring, offline.
#   generator: capability absent / marker / status flag x every notify_style; island snapshots; migration; no island filter under Prism; the marker parser
#   bro shelf: notify_style validation, the island_events chip kept in step, Studio facts (notice, migration)
#   send hook: Send level -> `noctalia msg notification-tier` against a fake noctalia (never blocks or fails)
#   bro shelf try notification: one Notify call on a PRIVATE bus (dbus-run-session + a fake server), DND refusal,
#              refusal on the desktop's bus from a test HOME, --or-demo routing
# Everything runs from env -i with a throwaway HOME; nothing reaches the live shell or the desktop's session bus.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(dirname "$(dirname "$HERE")")"
SB="${TS_NOTIFYTEST:-$TMPDIR/notifytest}"
rm -rf "$SB"; mkdir -p "$SB/home/.config/noctalia" "$SB/bin" "$SB/st/hold/peaceout"
RUN=$(mktemp -d "$HYPRBRO_TEST_RUNTIME/ts.XXXX")   # a short path: AF_UNIX socket paths stop at 108 bytes
trap 'rm -rf "$RUN"' EXIT
H="$SB/home"; GEN="$ROOT/topshelf/tools/gen-noctalia.py"; FIX="$HERE/fixtures/notify-style"
DECK="$HERE/fixtures/deck-spirit.json"

pass=0 fail=0
ok() { echo "  ok   $*"; pass=$((pass + 1)); }
bad() { echo "  FAIL $*"; fail=$((fail + 1)); }
check() { if eval "$2"; then ok "$1"; else bad "$1"; fi; }

# gen [caps-file|-] [deck-json|-] [extra args...]: the generator with the given capability marker
gen() {
    local caps="$1" deck="$2"; shift 2
    [ "$deck" = - ] && deck="$DECK"
    env -i PATH=/usr/bin:/bin HOME="$H" TS_NOCTALIA_CAPS="${caps/#-/$SB/no-marker}" \
        python3 -I "$GEN" --deck "$deck" --state-dir "$SB/st" "$@" | sed "s|$SB/st|@STATE@|g"
}
deck_with() { # JSON-object-of-topshelf-keys -> path of a deck file
    local f; f=$(mktemp "$SB/deck.XXXX.json")
    python3 -I -c 'import json,sys; d=json.load(open(sys.argv[1])); d["topshelf"].update(json.loads(sys.argv[2])); json.dump(d, open(sys.argv[3],"w"))' \
        "$DECK" "$1" "$f"
    echo "$f"
}
printf 'prism_toast 1\n' >"$SB/caps-yes"
printf '# BrOS Noctalia 5.6.0-1.4\nbros_notification_history 1\n  prism_toast 1   # the Prism toast\n' >"$SB/caps-comment"
printf 'prism_toast 0\n' >"$SB/caps-zero"
printf 'prism_toastx 1\n' >"$SB/caps-typo"

echo "generator: island matches the current profile snapshots"
for prof in cockpit hud island; do
    out=$(gen - "$(deck_with '{"notify_style":"island"}')" --profile "$prof")
    check "island/$prof matches its snapshot" '[ "$out" = "$(cat "$FIX/island-$prof.toml")" ]'
done
out=$(gen - "$(deck_with '{"island_events":["volume","media","notifications"]}')")
check "migration: saved island_events with notifications -> island" '[[ "$out" == *"[notification.filter.topshelf_island]"* ]] && [[ "$out" != *bros_* ]]'
mkdir -p "$SB/base-old"; cp "$FIX/head-7eeb48c-cockpit.toml" "$SB/base-old/topshelf.toml"
out=$(gen - - --base "$SB/base-old")
check "migration: a pre-Prism cockpit layer with notifications matches the current island snapshot" '[ "$out" = "$(cat "$FIX/island-cockpit.toml")" ]'
out=$(gen "$SB/caps-yes" "$(deck_with '{"notify_style":"prism"}')" --base "$SB/base-old")
check "migration: an explicit pick wins over the old layer" '[[ "$out" != *topshelf_island* ]] && [[ "$out" == *"bros_style = \"prism\""* ]]'
plan=$(gen - - --base "$SB/base-old" --notify-plan)
check "migration plan says migrated/island" '[[ "$plan" == *"\"source\": \"migrated\""* && "$plan" == *"\"notify_style\": \"island\""* ]]'

echo "generator: capability x notify_style"
for caps in absent marker comment status; do
    for style in unset prism prism_deck island classic; do
        if [ "$style" = unset ]; then d="$DECK"; else d=$(deck_with "{\"notify_style\":\"$style\"}"); fi
        case "$caps" in
            absent) out=$(gen - "$d"); plan=$(gen - "$d" --notify-plan) ;;
            marker) out=$(gen "$SB/caps-yes" "$d"); plan=$(gen "$SB/caps-yes" "$d" --notify-plan) ;;
            comment) out=$(gen "$SB/caps-comment" "$d"); plan=$(gen "$SB/caps-comment" "$d" --notify-plan) ;;
            status) out=$(gen - "$d" --prism-status 1); plan=$(gen - "$d" --prism-status 1 --notify-plan) ;;
        esac
        eff=$style; [ "$style" = unset ] && eff=prism
        island=no; [[ "$out" == *"[notification.filter.topshelf_island]"* ]] && island=yes
        chip=no; grep -q '^island_events = \[.*"notifications"' <<<"$out" && chip=yes
        want_island=no; [ "$eff" = island ] && want_island=yes
        t="$caps/$style"
        check "$t: island filter + chip only for island ($island/$chip)" '[ "$island" = "$want_island" ] && [ "$chip" = "$want_island" ]'
        if [ "$caps" = absent ]; then
            check "$t: no bros_* keys without the capability" '[[ "$out" != *bros_* ]]'
            if [ "$eff" = prism ] || [ "$eff" = prism_deck ]; then
                check "$t: needs_native + notice, behaves like classic" '[[ "$plan" == *"\"needs_native\": true"* && "$plan" == *"\"effective\": \"classic\""* && "$plan" == *"Needs the BrOS Noctalia build"* ]] && [ "$out" = "$(gen - "$(deck_with '"'"'{"notify_style":"classic"}'"'"')")" ]'
            fi
        else
            case "$eff" in
                prism) check "$t: bros_style prism, angelic, spectrum, motion full" 'grep -q "^bros_style = \"prism\"$" <<<"$out" && grep -q "^bros_tint = \"angelic\"$" <<<"$out" && grep -q "^bros_spectrum = \[ \"#1b3cff\", \"#3a7bff\", \"#38d9de\", \"#9be7ff\", \"#b669ff\" \]$" <<<"$out" && grep -q "^bros_motion = \"full\"$" <<<"$out"' ;;
                prism_deck) check "$t: bros_tint deck" 'grep -q "^bros_style = \"prism\"$" <<<"$out" && grep -q "^bros_tint = \"deck\"$" <<<"$out"' ;;
                *) check "$t: bros_style stock, nothing else" 'grep -q "^bros_style = \"stock\"$" <<<"$out" && [ "$(grep -c "^bros_" <<<"$out")" = 1 ]' ;;
            esac
            check "$t: plan capable, no notice" '[[ "$plan" == *"\"prism_capable\": true"* && "$plan" == *"\"needs_native\": false"* ]]'
        fi
        check "$t: bros_* keys live in [notification]" '! awk "/^\[/{t=\$0} /^bros_/ && t != \"[notification]\" {e=1} END{exit !e}" <<<"$out"'
    done
done
for f in caps-zero caps-typo; do
    out=$(gen "$SB/$f" -); check "marker parser: $f is not the capability" '[[ "$out" != *bros_* ]]'
done
out=$(gen - - --profile hud)
check "hud + default: no island, no filter" '[[ "$out" != *topshelf_island* ]]'
out=$(gen - "$(deck_with '{"notify_style":"island","island_events":["volume"]}')")
check "island style adds the notifications chip to an explicit list" 'grep -q "^island_events = \[ \"volume\", \"notifications\" \]$" <<<"$out" && [[ "$out" == *topshelf_island* ]]'
out=$(gen - "$(deck_with '{"notify_style":"prism","island_events":["volume","notifications"]}')")
check "prism drops the chip from an explicit list" 'grep -q "^island_events = \[ \"volume\" \]$" <<<"$out" && [[ "$out" != *topshelf_island* ]]'

echo "generator: Prism controls require their own capability"
custom=$(deck_with '{"notify_style":"prism_deck","prism_speed":50,"prism_title":"fade","prism_glass":81,"prism_motion":"calm","prism_fuse":false,"prism_spectrum":"#112233, #aabbcc"}')
out=$(gen "$SB/caps-yes" "$custom")
check "old Prism renderer receives no extended keys" '[[ "$out" != *bros_prism_* ]] && grep -Fxq "bros_motion = \"full\"" <<<"$out"'
printf 'prism_toast 1\nprism_controls 1\n' >"$SB/caps-controls"
out=$(gen "$SB/caps-controls" "$custom")
check "configured controls render to the native notification layer" 'grep -Fxq "bros_prism_speed = 50" <<<"$out" && grep -Fxq "bros_prism_title = \"fade\"" <<<"$out" && grep -Fxq "bros_prism_glass = 81" <<<"$out" && grep -Fxq "bros_motion = \"calm\"" <<<"$out" && grep -Fxq "bros_prism_fuse = false" <<<"$out" && grep -Fxq "bros_spectrum = [ \"#112233\", \"#aabbcc\" ]" <<<"$out"'
out=$(gen "$SB/caps-controls" "$(deck_with '{"notify_style":"prism","prism_speed":true,"prism_glass":31,"prism_title":"wrong"}')")
check "bad inherited controls recover to defaults" 'grep -Fxq "bros_prism_speed = 25" <<<"$out" && grep -Fxq "bros_prism_glass = 66" <<<"$out" && grep -Fxq "bros_prism_title = \"auto\"" <<<"$out"'
out=$(gen "$SB/caps-controls" "$(deck_with '{"notify_style":"classic","prism_speed":50}')")
check "classic still receives only the stock style" 'grep -Fxq "bros_style = \"stock\"" <<<"$out" && [[ "$out" != *bros_prism_* ]]'

echo "generator: stock-Noctalia outputs validate (capability absent)"
if command -v noctalia >/dev/null; then
    for style in prism island classic; do
        d="$SB/val-$style"; mkdir -p "$d/cfg/noctalia" "$d/state/noctalia" "$d/data/noctalia/plugins"
        ln -sfn "$ROOT/topshelf/plugin" "$d/data/noctalia/plugins/topshelf"
        printf '[plugins]\nenabled = ["hyprbro/topshelf"]\nsource = []\n' >"$d/state/noctalia/settings.toml"
        gen - "$(deck_with "{\"notify_style\":\"$style\"}")" >"$d/cfg/noctalia/topshelf.toml"
        if env -i PATH=/usr/bin:/bin HOME="$H" NOCTALIA_CONFIG_HOME="$d/cfg" NOCTALIA_STATE_HOME="$d/state" NOCTALIA_DATA_HOME="$d/data" \
            XDG_CACHE_HOME="$d/cache" noctalia config validate >"$d/validate.log" 2>&1; then ok "$style validates"; else bad "$style validates: $(tail -2 "$d/validate.log")"; fi
    done
fi

# ---- the CLI against a throwaway HOME
CFG="$H/.config/hyprbro/topshelf.json"
shelf() { env -i PATH="$SB/bin:/usr/bin:/bin" HOME="$H" TMPDIR="$TMPDIR" HYPRBRO_NO_LIVE=1 HYPRBRO_ROOT="$ROOT" \
    TS_NOCTALIA_CAPS="${CAPS:-$SB/no-marker}" "$ROOT/topshelf/bin/bro-shelf" "$@"; }
echo "bro shelf set/unset notify_style"
out=$(shelf set notify_style prismatic 2>&1); rc=$?
check "rejects an unknown style" '[ $rc -ne 0 ] && [[ "$out" == *prism*prism_deck*island*classic* ]] && [ ! -e "$CFG" ]'
shelf set island_events '["volume","notifications"]' >/dev/null 2>&1
check "the notifications chip picks the island" 'grep -q "\"notify_style\": \"island\"" "$CFG"'
T="$H/.config/noctalia/topshelf.toml"
check "  and the layer has the island filter" 'grep -q "topshelf_island" "$T"'
shelf set notify_style prism >/dev/null 2>&1
check "prism removes the chip and the filter" '! grep -q "\"notifications\"" "$CFG" && ! grep -q topshelf_island "$T"'
shelf set notify_style island >/dev/null 2>&1
check "island puts the chip back" 'python3 -I -c "import json,sys; d=json.load(open(sys.argv[1])); sys.exit(d[\"island_events\"] != [\"volume\",\"notifications\"])" "$CFG"'
shelf set island_events '["volume"]' >/dev/null 2>&1
check "dropping the chip picks prism (an island-era layer cannot migrate it back)" 'grep -q "\"notify_style\": \"prism\"" "$CFG" && ! grep -q topshelf_island "$T"'
CAPS="$SB/caps-yes" shelf set notify_style prism_deck >/dev/null 2>&1
check "with the marker the layer carries bros_tint deck" 'grep -q "^bros_tint = \"deck\"" "$T"'
shelf unset notify_style >/dev/null 2>&1
check "unset: default prism, no bros keys without the capability" '! grep -q notify_style "$CFG" && ! grep -q "^bros_" "$T"'
shelf set notify_style island >/dev/null 2>&1; shelf unset notify_style >/dev/null 2>&1
check "Reset takes notifications out of the island again" '! grep -q notify_style "$CFG" && ! grep -q topshelf_island "$T"'
shelf set island_events '["volume","notifications"]' >/dev/null 2>&1; shelf unset island_events >/dev/null 2>&1
check "Undo of the notifications chip does too" '! grep -q notify_style "$CFG" && ! grep -q topshelf_island "$T"'

echo "bro shelf set/get/unset Prism controls"
out=$(shelf set prism_speed 75 2>&1); rc=$?
check "75 stored and read" '[ "$rc" -eq 0 ] && [ "$(shelf get prism_speed)" = 75 ]'
out=$(shelf set prism_speed true 2>&1); rc=$?
check "invalid speed leaves the stored rate alone" '[ "$rc" -ne 0 ] && [ "$(shelf get prism_speed)" = 75 ]'
shelf unset prism_speed >/dev/null 2>&1
check "reset returns the default rate" '[ "$(shelf get prism_speed)" = 25 ]'

check "every Studio text technique is accepted for its role" 'python3 -I "$HERE/prism-techniques-test.py" "$ROOT"'

echo "Studio facts (bro shelf get --studio-json, with a fake noctalia for the plugin preferences)"
cat >"$SB/bin/noctalia" <<'EOF'
#!/usr/bin/env bash
# fake noctalia: records every call; status/dnd/tier answers come from the environment
echo "$*" >>"${FAKE_NOCT_LOG:-/dev/null}"
case "$1 $2" in
    "config export") printf '[plugin_settings."hyprbro/topshelf"]\nisland_width = 440\n' ;;
    "msg status") if [ "${FAKE_PRISM:-0}" = 1 ]; then printf '{\n  "bros_notification_history": 1,\n  "bros_prism_toast": 1\n}\n'; else printf '{\n  "bros_notification_history": 1\n}\n'; fi ;;
    "msg plugin") echo ok ;;
    "msg notification-dnd-status") echo "${FAKE_DND:-off}" ;;
    "msg notification-tier") [ "${FAKE_TIER:-ok}" = hang ] && sleep 10; [ "${FAKE_TIER:-ok}" = fail ] && { echo "error: unknown command" >&2; exit 1; }; echo ok ;;
    *) echo "fake noctalia: $*" >&2; exit 1 ;;
esac
EOF
chmod +x "$SB/bin/noctalia"
facts=$(shelf get --studio-json 2>&1)
check "notice + needs_native without the capability" '[[ "$facts" == *"\"notify_style_notice\": \"Needs the BrOS Noctalia build"* && "$facts" == *"\"notify_needs_native\": true"* ]]'
check "inherited island events have no notifications chip under prism" '[[ "$facts" == *inherited_island_events* ]] && ! grep -q "\"inherited_island_events\": \[[^]]*notifications" <<<"$facts"'
check "no migration fact for a fresh HOME" '[[ "$facts" != *"\"notify_style\":"* ]]'
facts=$(CAPS="$SB/caps-yes" shelf get --studio-json 2>&1)
check "no notice with the marker" '[[ "$facts" == *"\"notify_style_notice\": \"\""* && "$facts" == *"\"notify_effective\": \"prism\""* ]]'
cp "$FIX/head-7eeb48c-cockpit.toml" "$T"
facts=$(shelf get --studio-json 2>&1)
check "an old island layer shows up as notify_style island (now)" '[[ "$facts" == *"\"notify_style\": \"island\""* ]] && grep -q "\"inherited_island_events\": \[[^]]*notifications" <<<"$facts"'
rm -f "$T"

# ---- live-looking environment: fake noctalia + its socket, sandbox HOME (HYPRBRO_NOCTALIA_OK lets ts_live pass)
python3 -I -c 'import socket,sys; s=socket.socket(socket.AF_UNIX); s.bind(sys.argv[1])' "$RUN/noctalia-wl-test.sock" ||
    bad "could not create the fake noctalia socket in $RUN"
LOG="$SB/noct.log"
live() { env -i PATH="$SB/bin:/usr/bin:/bin" HOME="$H" TMPDIR="$TMPDIR" HYPRBRO_ROOT="$ROOT" HYPRBRO_NOCTALIA_OK=1 \
    XDG_RUNTIME_DIR="$RUN" WAYLAND_DISPLAY=wl-test FAKE_NOCT_LOG="$LOG" TS_NOCTALIA_CAPS="${CAPS:-$SB/no-marker}" \
    FAKE_PRISM="${FAKE_PRISM:-0}" FAKE_TIER="${FAKE_TIER:-ok}" FAKE_DND="${FAKE_DND:-off}" \
    DBUS_SESSION_BUS_ADDRESS="${BUS:-}" "$@"; }
echo "send hook -> notification-tier"
for pair in full-send:full chill:calm locked-in:still; do
    lvl=${pair%%:*} tier=${pair#*:}; : >"$LOG"
    CAPS="$SB/caps-yes" live "$ROOT/topshelf/hooks/send" "$lvl" >/dev/null 2>&1; rc=$?
    check "marker: send $lvl -> notification-tier $tier (exit $rc)" '[ $rc -eq 0 ] && grep -qx "msg notification-tier $tier" "$LOG" && grep -q "msg plugin hyprbro/topshelf:pulse all send $lvl" "$LOG"'
done
: >"$LOG"; live "$ROOT/topshelf/hooks/send" chill >/dev/null 2>&1; rc=$?
check "no capability: no tier call, hook ok" '[ $rc -eq 0 ] && ! grep -q notification-tier "$LOG" && grep -q "msg status" "$LOG"'
: >"$LOG"; FAKE_PRISM=1 live "$ROOT/topshelf/hooks/send" chill >/dev/null 2>&1; rc=$?
check "status flag only: tier calm" '[ $rc -eq 0 ] && grep -qx "msg notification-tier calm" "$LOG"'
: >"$LOG"; CAPS="$SB/caps-yes" FAKE_TIER=fail live "$ROOT/topshelf/hooks/send" full-send >/dev/null 2>&1; rc=$?
check "a shell that rejects the tier never fails the hook" '[ $rc -eq 0 ] && grep -q notification-tier "$LOG"'
start=$(date +%s); CAPS="$SB/caps-yes" FAKE_TIER=hang live "$ROOT/topshelf/hooks/send" full-send >/dev/null 2>&1; rc=$?; took=$(( $(date +%s) - start ))
check "a hung shell costs at most the 2 s timeout (took ${took}s, exit $rc)" '[ $rc -eq 0 ] && [ $took -le 4 ]'
: >"$LOG"; CAPS="$SB/caps-yes" env -i PATH="$SB/bin:/usr/bin:/bin" HOME="$H" HYPRBRO_ROOT="$ROOT" HYPRBRO_NO_LIVE=1 \
    FAKE_NOCT_LOG="$LOG" TS_NOCTALIA_CAPS="$SB/caps-yes" "$ROOT/topshelf/hooks/send" chill >/dev/null 2>&1
check "HYPRBRO_NO_LIVE: no noctalia calls at all" '[ ! -s "$LOG" ]'

echo "bro shelf try notification (private bus)"
out=$(live env DBUS_SESSION_BUS_ADDRESS="unix:path=/run/user/$(id -u)/bus" "$ROOT/topshelf/bin/bro-shelf" try notification 2>&1); rc=$?
check "refuses the desktop's own bus from a test HOME" '[ $rc -ne 0 ] && [[ "$out" == *refusing* ]]'
out=$(shelf try notification 2>&1); rc=$?
check "refuses with HYPRBRO_NO_LIVE=1" '[ $rc -ne 0 ] && [[ "$out" == *HYPRBRO_NO_LIVE* ]]'
out=$(shelf try bogus 2>&1); rc=$?
check "usage on an unknown thing" '[ $rc -ne 0 ] && [[ "$out" == *"try notification"* ]]'
NLOG="$SB/notify.jsonl"
cat >"$SB/private-bus.sh" <<'EOF2'
#!/usr/bin/env bash
# inside dbus-run-session: start the fake server, wait for its name, run the command line given
log=$1 ready=$2; shift 2
python3 -I "$TS_TEST/fake-notify-server.py" "$log" "$ready" & srv=$!
for _ in $(seq 50); do [ -e "$ready" ] && break; sleep 0.1; done
"$@"; rc=$?
kill "$srv" 2>/dev/null; wait "$srv" 2>/dev/null
exit "$rc"
EOF2
# try.sh ARGS: bro shelf in the live-looking sandbox, on whatever (private) bus it was started with
cat >"$SB/try.sh" <<EOF2
#!/usr/bin/env bash
exec env -i PATH="$SB/bin:/usr/bin:/bin" HOME="$H" TMPDIR="$TMPDIR" HYPRBRO_ROOT="$ROOT" HYPRBRO_NOCTALIA_OK=1 \
    XDG_RUNTIME_DIR="$RUN" WAYLAND_DISPLAY=wl-test FAKE_NOCT_LOG="$LOG" TS_NOCTALIA_CAPS="\${CAPS:-$SB/no-marker}" \
    FAKE_DND="\${FAKE_DND:-off}" DBUS_SESSION_BUS_ADDRESS="\$DBUS_SESSION_BUS_ADDRESS" "$ROOT/topshelf/bin/bro-shelf" "\$@"
EOF2
chmod +x "$SB/private-bus.sh" "$SB/try.sh"
onbus() { # cmd...: run cmd under a private bus whose fake server logs to $NLOG
    rm -f "$SB/ready"; : >"$NLOG"
    env -i PATH=/usr/bin:/bin HOME="$H" TS_TEST="$HERE" CAPS="${CAPS:-}" FAKE_DND="${FAKE_DND:-off}" \
        dbus-run-session -- "$SB/private-bus.sh" "$NLOG" "$SB/ready" "$@"
}
if command -v dbus-run-session >/dev/null; then
    out=$(onbus "$SB/try.sh" try notification 2>&1); rc=$?
    check "one Notify call reaches the server ($out)" '[ $rc -eq 0 ] && [ "$(wc -l <"$NLOG")" = 1 ] && [[ "$out" == "sent: Prism check (id 1)" ]]'
    check "  the fixture: app, summary, body, one action, transient" 'python3 -I -c "
import json,sys
n=json.loads(open(sys.argv[1]).readline())
assert n[\"app\"]==\"HyprBro\" and n[\"summary\"]==\"Prism check\", n
assert n[\"body\"]==\"Glass forms, then the words. This one leaves no history.\", n
assert n[\"actions\"]==[\"ok\",\"Nice\"] and n[\"hints\"]=={\"transient\": True} and n[\"replaces_id\"]==0, n
" "$NLOG"'
    out=$(FAKE_DND=on onbus "$SB/try.sh" try notification 2>&1); rc=$?
    check "Do Not Disturb on: says so, sends nothing" '[ $rc -ne 0 ] && [[ "$out" == *"Do Not Disturb is on"*"bro resume my notifications"* && "$out" != *octalia* ]] && [ ! -s "$NLOG" ]'
    : >"$LOG"
    out=$(onbus "$SB/try.sh" try notification --or-demo 2>&1)
    check "--or-demo without the Prism toast: the island demo card, no Notify" '[ ! -s "$NLOG" ] && grep -q "msg plugin hyprbro/topshelf:pulse all demo notify" "$LOG"'
    : >"$LOG"
    out=$(CAPS="$SB/caps-yes" onbus "$SB/try.sh" try notification --or-demo 2>&1); rc=$?
    check "--or-demo with the Prism toast (default prism): a real Notify, no demo" '[ $rc -eq 0 ] && [ "$(wc -l <"$NLOG")" = 1 ] && ! grep -q "demo notify" "$LOG"'
    mkdir -p "$(dirname "$CFG")"; printf '{"notify_style": "classic"}\n' >"$CFG"; : >"$LOG"
    out=$(CAPS="$SB/caps-yes" onbus "$SB/try.sh" try notification --or-demo 2>&1)
    check "--or-demo with classic picked: the island demo card" '[ ! -s "$NLOG" ] && grep -q "demo notify" "$LOG"'
    rm -f "$CFG"
else
    bad "dbus-run-session missing"
fi

echo "== $pass passed, $fail failed"
[ "$fail" -eq 0 ]
