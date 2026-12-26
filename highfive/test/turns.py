"""turns.py CLIPS HELPER MODELS: drawn pictures in, desktops out. The real helper and Kickflip on a private Halfpipe desktop.

CLIPS holds one file of pictures per clip, HELPER is the built program. The login service and the bar with the sign are
stand-ins (pretend_desktop.py); the hand is drawn; everything between them is what ships.
"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
import os
from pathlib import Path
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cube import go, here, hc, still  # noqa: E402
from pretend_desktop import Desktop, Run  # noqa: E402

# From desktop 2 of 3: where each clip should end. The ones taken back go 11 to 13 cm, so the cube has begun to move. A hand to the person's right brings the desktop on the left.
CLIPS = {"right": 1, "left": 3, "twice": 1, "back": 2, "lost": 2, "short": 2, "wave": 2, "mug": 2, "wait": 2, "talk": 2}
START = {"twice": 3}  # two swipes to the right, and the hand's way back between them turns nothing


class Around(Desktop):
    """The stand-ins, next to the real compositor instead of a pretend one."""

    def __init__(self, tools, models):
        real = Path(os.environ["XDG_RUNTIME_DIR"]) / "hypr" / os.environ["HYPRLAND_INSTANCE_SIGNATURE"]
        super().__init__(tools, models)
        ours = self.runtime / "hypr/test"
        (ours / ".socket.sock").unlink()
        (ours / ".socket.sock").symlink_to(real.resolve() / ".socket.sock")

    def output(self):
        return next(m["name"] for m in json.loads(hc("-j", "monitors")) if m["focused"])


def main():
    clips, helper, models = Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4]
    wrong = 0
    d = Around(helper.parent, models)
    for name, wanted in CLIPS.items():
        if not (clips / name).is_file():
            print("     ", name, "is not drawn")
            continue
        for tries in (1, 2, 3):
            go(START.get(name, 2))
            spins = json.loads(hc("-j", "kickflip"))["last"]
            run = Run(d, [str(helper), "turn", "--models", models, "--pretend", str(clips / name)])
            last = run.ended(20)[1]
            still()
            moved = json.loads(hc("-j", "kickflip"))["last"] != spins
            good = here() == wanted and last == "off The camera went away." and moved == (name in ("right", "left", "twice", "back", "lost", "short"))
            # With more work than the PC has room for, pictures are missed. Then the clip plays again, and the line says so.
            if good or os.getloadavg()[0] < os.cpu_count() * .75:
                break
        wrong += not good
        print("ok   " if good else "WRONG", f"{name}: desktop {here()}, the cube {'moved' if moved else 'never moved'}",
              f"(busy PC, try {tries})" if tries > 1 else "", "" if good else run.lines, flush=True)
    d.close()
    for line in hc("kickflip").splitlines():
        if line.startswith("swipe "):
            print("     ", line)
    return bool(wrong)


if __name__ == "__main__":
    sys.exit(main())
