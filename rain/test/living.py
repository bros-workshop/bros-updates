import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
"""What a living wallpaper is told, and that every one is wired up."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(root / "rain"))
from watch import effect_for, moves, news

mon = dict(id=0, width=1920, height=1080, scale=1.0, x=1280, y=0, activeWorkspace={"id": 1})


def win(address, x, ws=1, **more):
    return dict(address=address, at=[x, 50], size=[600, 400], mapped=True, hidden=False, workspace={"id": ws}, monitor=0, **more)


here, elsewhere = win("0xa", 1300), win("0xb", 1300, ws=2)
assert list(news(mon, ["0xa"], [], {}, [here, elsewhere])) == ["open 20 50 600 400\n"]
assert list(news(mon, ["0xb"], [], {}, [here, elsewhere])) == [], "a window on another desktop is no news"
assert list(news(mon, [], ["0xa", "0xgone"], {"0xa": here}, [])) == ["close 20 50 600 400\n"], "a closed window is told where it was"
living = {"probe": [{"one"}, {"two", "two-copy"}]}
assert effect_for("x", "auto", "probe", "two-copy", {}, {}, False, living) == "probe-2"
assert effect_for("x", "auto", "probe", "mine", {}, {}, False, living) == "", "your own picture stays still"
assert effect_for("x", "still", "probe", "one", {}, {}, False, living) == ""
assert effect_for("x", "auto", "probe", "one", {}, {}, True, living) == ""
assert moves({"live": {"wallpaper": "probe"}}, "auto", living) and not moves({"live": {"wallpaper": "probe"}}, "auto")

kinds = set(re.findall(r'^    \{"(\w+)",', (root / "rain/scenes.hpp").read_text(), re.M))
scenes = json.loads((root / "rain/scenes.json").read_text())
assert set(scenes) <= kinds - {"probe"}, f"no drawing for {set(scenes) - kinds}"
for name, pictures in scenes.items():
    with tempfile.TemporaryDirectory() as folder:  # systemd asks rain/due before it starts anything
        (Path(folder) / "deck.json").write_text(json.dumps({"live": {"wallpaper": name}}))
        env = os.environ | {"HYPRBRO_STATE": folder, "HYPRBRO_DECK": folder + "/deck.json"}
        assert subprocess.run([root / "rain/due", "070112"], env=env).returncode == 0, name
    for picture in pictures:
        assert (root / "longboard/decks" / picture).is_file(), picture
        deck = json.loads((root / "longboard/decks" / picture).with_name("deck.json").read_text())
        assert deck["live"]["wallpaper"] == name, picture
print(f"living wallpapers: {len(scenes)} wired")
