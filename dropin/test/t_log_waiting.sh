#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# The boot log in Plymouth's own script engine: a part the system calls ready leaves "Still starting" at once, and a list
# from before that doesn't bring it back.
set -euo pipefail
here=$(cd "$(dirname "$0")/.." && pwd)
w=$(mktemp -d "${TMPDIR:-/tmp}/log-waiting.XXXXXX")
trap 'rm -rf -- "$w"' EXIT
printf '{"name":"t","palette":{"bg":"#0b0d12"},"dropin":{"plymouth":"verbose"}}\n' > "$w/deck.json"
make -s -C "$here/tools/plyshot" >/dev/null
python3 "$here/plymouth/gen_plymouth.py" "$w/theme" --deck "$w/deck.json" --size 1920x1080 --install-dir /usr/share/plymouth/themes/hyprbro >/dev/null
list='status:hyprbro:wait dev-zram0.swap,2585;slow.service,2600'
PLYSHOT_EXACT=1 "$here/tools/plyshot/render.sh" "$w/theme" "$w/shots" verbose boot 1920x1080 4 5 \
    '0.5:status:hyprbro:now 2660|-|-|-|-|-|-|-|-|47|196|0|' "0.6:$list" '2.0:status:dev-zram0.swap' "2.7:$list" >/dev/null
python3 -I - "$w/shots" <<'PY'
import sys
import numpy as np
shots = sys.argv[1]
times = [float(line.split()[1]) for line in open(shots + "/frames.txt")]
frames = np.memmap(shots + "/frames.rgba", np.uint8, "r").reshape(len(times), 1080, 1920, 4)


def rows(at):
    """How many lines of words are under the heading, in the right column's lower half"""
    frame = frames[min(range(len(times)), key=lambda n: abs(times[n] - at))]
    lit = np.flatnonzero((frame[655:790, 1240:1560, :3].max(2) > 90).sum(1) > 3)
    return int((np.diff(lit) > 9).sum() + bool(lit.size))


seen = [rows(at) for at in (1.6, 2.4, 3.4)]
print("lines at 1.6, 2.4 and 3.4 s:", seen)
sys.exit(seen != [2, 1, 1])
PY
echo "ok a part that is ready leaves the list at once, and stays away"
