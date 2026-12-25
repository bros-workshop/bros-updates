#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
set -euo pipefail
export HYPRBRO_ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
export WAYLAND_DISPLAY=test-shell
export PATH="$HOME/bin:$PATH"
mkdir -p "$HOME/bin"
cat >"$HOME/bin/noctalia" <<'SH'
#!/bin/bash
echo shell >>"$HOME/events"
case $MODE in
    clean) exit 0 ;;
    disconnect) rm "$XDG_RUNTIME_DIR/$WAYLAND_DISPLAY"; exit 1 ;;
    once) [[ $(wc -l <"$HOME/events") -gt 1 ]] && exit 0 ;;
    manual) [[ -e $HOME/retried ]] && exit 0 ;;
esac
kill -KILL "$$"
SH
cat >"$HOME/bin/qs" <<'SH'
#!/bin/bash
echo prompt >>"$HOME/events"
[[ $MODE == manual ]] || exit 1
touch "$HOME/retried"
exit 42
SH
chmod +x "$HOME/bin/noctalia" "$HOME/bin/qs"
python3 -I -c 'import os, socket; socket.socket(socket.AF_UNIX).bind(os.environ["XDG_RUNTIME_DIR"] + "/test-shell")'
run_case() {
    : >"$HOME/events"
    MODE=$1 timeout 8 bash "$HYPRBRO_ROOT/core/session/shell.sh" 2>"$HOME/errors"
    [[ $(paste -sd, "$HOME/events") == "$2" ]] || { cat "$HOME/errors" "$HOME/events"; exit 1; }
    echo "pass $1"
}
run_case clean shell
run_case once shell,shell
run_case exhausted shell,shell,shell,prompt
run_case manual shell,shell,shell,prompt,shell

# Forgetting the clipboard happens once per sign-in, before the shell starts. A restarted shell keeps what it had.
mkdir -p "$HOME/.config/hyprbro" "$HOME/.local/state/noctalia/clipboard/exports"
echo on >"$HOME/.config/hyprbro/forget-clipboard"
copied="$HOME/.local/state/noctalia/clipboard/exports/copied.png"
touch "$copied"
run_case clean shell
[[ -e $copied ]] || { echo "a restarted shell lost the clipboard"; exit 1; }
rm -f "$XDG_RUNTIME_DIR/bros-clipboard-session"
run_case clean shell
[[ ! -e $copied ]] || { echo "the clipboard was not forgotten at sign-in"; exit 1; }

run_case disconnect shell
