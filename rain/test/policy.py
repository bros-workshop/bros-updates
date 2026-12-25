import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from watch import covered, effect_for, moves, panel

m = dict(id=0, width=1920, height=1080, scale=1.5, x=-1280, y=0, activeWorkspace={"id":1})
def win(x, width, ws=1):
    return dict(at=[x,0], size=[width,720], mapped=True, hidden=False, workspace={"id":ws}, monitor=0)
assert covered(m, [win(-1280,640), win(-640,640)])
assert not covered(m, [win(-1280,640)]*2)
assert not covered(m, [win(-1280,1280,2)])
assert covered(m, [dict(win(-1280,1280,2), pinned=True)])
assert covered(m, [dict(win(0,10), fullscreen=2)])
walls = dict(cycle=["rain","floor","tunnel"])
assert [panel(walls, x) for x in (1,2,3,4,12)] == ["rain","floor","tunnel","rain","tunnel"]
assert panel(dict(walls,rule="first"),12)=="rain"
assert panel(dict(walls,by_workspace={"1":"custom"}),1)=="custom"

assert effect_for("gamergirl", "auto", "blossoms", "dawn", {"glyphs"}, {"night", "dawn"}, False) == "blossoms-garden"
assert effect_for("gamergirl", "auto", "blossoms", "headset", {"glyphs"}, {"night", "dawn"}, False) == ""
assert effect_for("business", "blossoms", None, "map", {}, {}, False) == "blossoms"
assert effect_for("gamergirl", "still", "blossoms", "night", {}, {"night"}, False) == ""
assert effect_for("business", "blossoms", None, "map", {}, {}, True) == ""
assert effect_for("hackerman", "auto", "rain", "glyphs", {"glyphs"}, {}, False) == "rain"
assert moves({"live": {"wallpaper": "rain"}}, "still") and moves({}, "blossoms") and not moves({}, "auto")
