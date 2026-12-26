#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# t_bro.sh: `bro peek`, with stand-ins for the desktop and the peek.
set -uo pipefail
root=$(cd "$(dirname "$0")/../.." && pwd)
work=$(mktemp -d "$HOME/peek-XXXX")
export HYPRBRO_ROOT=$root HYPRBRO_NO_LIVE=1 HYPRBRO_LIB=$work/lib HYPRBRO_CONFIG=$work/config PATH=$work/bin:$root/bin:$PATH
mkdir -p "$work/bin" "$HYPRBRO_LIB/peek" "$work/here"
cat >"$work/bin/hyprctl" <<'S'
#!/bin/sh
echo '[{"class":"kitty","pid":9,"focusHistoryID":0},{"class":"org.kde.dolphin","pid":41,"focusHistoryID":3},{"class":"org.kde.dolphin","pid":42,"focusHistoryID":1}]'
S
# shellcheck disable=SC2016  # theirs to expand
printf '#!/bin/sh\necho "busctl $*" >>"%s/log"\necho "b ${PICKED:-true}"\n' "$work" >"$work/bin/busctl"
# shellcheck disable=SC2016
printf '#!/bin/sh\nfor a; do echo "peek $a"; done >>"%s/log"\n' "$work" >"$HYPRBRO_LIB/peek/hyprbro-peek"
chmod +x "$work/bin/"* "$HYPRBRO_LIB/peek/hyprbro-peek"
cd "$work/here" || exit 1
echo a >"my notes.txt"; echo b >b.txt; echo c >this
bad=0 good=0
# try NAME EXIT WANT COMMAND...   WANT must be in what it said or what it called
try() {
    local name=$1 rc=$2 want=$3 said got
    shift 3
    : >"$work/log"
    said=$("$@" 2>&1); got=$?
    for _ in 1 2 3 4 5 6 7 8 9 10; do [[ $want != peek* || -s $work/log ]] && break; sleep .1; done
    if [[ $got == "$rc" && "$said $(<"$work/log")" == *"$want"* ]]; then good=$((good + 1)); return; fi
    bad=$((bad + 1)); echo "FAIL $name: exit $got: $said | $(<"$work/log")"
}
try "the picked file, in the Files window used last" 0 "org.kde.dolphin-42 /hyprbro/peek" bro peek
try "said as a sentence" 0 "org.kde.dolphin-42 /hyprbro/peek" bro peek at that file
try "nothing picked" 1 "Pick a file in Files first" env PICKED=false bro peek
try "a file" 0 "peek $work/here/b.txt" bro peek at b.txt
try "a name with a space, said without quotes" 0 "peek $work/here/my notes.txt" bro peek at my notes.txt
try "a file that is really called this" 0 "peek $work/here/this" bro peek at this
try "one that isn't there" 1 "There's no" bro peek at nowhere.txt
try "Space, as it comes" 0 '{"space": true}' bro peek get
try "off" 0 "" bro peek set space off
try "stays off" 0 "false" bro peek get space
try "back" 0 "" bro peek unset space
try "is on again" 0 "true" bro peek get space
try "a wrong value" 64 "usage" bro peek set space sometimes
rm -rf -- "$work"
echo "bro peek: $good passed, $bad failed"
exit "$((bad > 0))"
