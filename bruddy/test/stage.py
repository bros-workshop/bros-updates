"""The Studio stage worker: every control on Little Bro's page is acted out, and nothing is drawn unasked.

Use the offscreen figure.so, as test/character.py does.
"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "bruddy/tools"))
import stage

CFG = dict(body="house", head="fire", more_skater=False, build=50, height=72, motion="normal", idle_moments="on",
           talk="quippy", bubble_style="pocket-prism", speaker_name=True)
SCENE = dict(density=1, desk=[740, 480], rail=[190, 470, 420], shelf=[541, 691, 300], home=330)
ACTS = {"boombox.bruddy-level": "sound-level", "boombox.bruddy-moves": "sound-moves",
        "boombox.bruddy-props": "sound-props", "boombox.bruddy-magic": "sound-magic"}


def talk(requests):
    sink = io.StringIO()
    stage.serve(io.StringIO("".join(json.dumps(r)+"\n" for r in requests)), sink)
    return [json.loads(line) for line in sink.getvalue().splitlines()]


class Worker(unittest.TestCase):
    def test_every_control_on_the_page_is_acted_out(self):
        page = json.loads((ROOT / "bruddy/customize/bruddy.json").read_text())
        boombox = json.loads((ROOT / "boombox/customize/boombox.json").read_text())
        options = {o["key"]: o for s in page["sections"] for o in s["options"]}
        options |= {"boombox."+o["key"]: o for s in boombox["sections"] for o in s["options"]}
        requests, names = [], []
        for group in page["one_page"]["groups"]:
            for ref in sum(([c] if isinstance(c, str) else c for c in group["controls"]), []):
                act = ACTS.get(ref, ref)
                self.assertTrue(hasattr(stage.Stage, "act_"+act.replace("-", "_")), ref)
                option = options[ref]
                values = [c["value"] for c in option.get("choices", [])] or ([False, True] if option["type"] == "toggle" else [None])
                for value in values:
                    for still in (False, True):
                        cfg = CFG | ({ref: value} if ref in ("costume", "hat") else {})
                        requests += [dict(SCENE, id=len(requests), cfg=cfg, act=act, value=value, still=still),
                                     dict(id=len(requests)+1, dt=.7), dict(id=len(requests)+2, dt=2.2)]
                        names += [(ref, value, still)]*3
        replies = talk(requests)
        self.assertEqual([r["id"] for r in replies], list(range(len(requests))))
        for (ref, value, still), reply in zip(names, replies):
            self.assertNotIn("error", reply, (ref, value))
            if still:
                # Less motion gets one picture and no further frames.
                self.assertEqual(reply["wait"], -1, (ref, value))
        shown = {name[:2] for name, reply in zip(names, replies) if reply.get("img")}
        gone = {("enabled", "off"), ("hide", None), ("games", "yield")}
        self.assertFalse({name[:2] for name in names} - shown - gone)
        said = {name[:2] for name, reply in zip(names, replies) if (reply.get("say") or {}).get("img")}
        self.assertLessEqual({("talk", "chatty"), ("talk", "stoic"), ("bubble_style", "cartridge"), ("speaker_name", False)}, said)

    def test_only_the_first_speech_preview_loads_the_line_bank(self):
        from speech import Bank
        with patch.object(Bank, "find", wraps=Bank.find) as find:
            worker = stage.Stage()
            worker.begin(dict(SCENE, cfg=CFG, act="home", value="cabin"))
            find.assert_not_called()
            for level in ("chatty", "quippy"):
                self.assertTrue(worker.spoken(stage.LINES[level])[0])
            find.assert_called_once_with()

    def test_home_portraits_are_distinct_stills_outside_the_rotation(self):
        homes = list(stage.furnish.ORDERS)
        with patch.object(stage.furnish.Homes, "pick", side_effect=AssertionError):
            replies = talk([dict(SCENE, cfg=CFG, act="home", value=name, density=1.75)
                            for name in homes] + [
                dict(SCENE, cfg=CFG, act="home", value=homes[0], density=1.75, still=True),
                dict(SCENE, cfg=CFG, act="idle_moments", value="on")])
        self.assertEqual(len({r["img"] for r in replies[:-2]}), len(homes))
        self.assertEqual(replies[0]["img"], replies[-2]["img"])
        self.assertTrue(all(r["wait"] == -1 for r in replies[:-1]))
        self.assertTrue(replies[-1]["note"])
        self.assertGreater(replies[-1]["wait"], 0)

    def test_one_reply_per_request_and_a_bad_act_keeps_the_worker(self):
        replies = talk([dict(SCENE, id=1, cfg=CFG, act="wandering", value="lot"), dict(id=2, dt=.1),
                        dict(SCENE, id=3, cfg={}, act="rest"), dict(SCENE, id=4, cfg=CFG, act="rest")])
        self.assertEqual([r["id"] for r in replies], [1, 2, 3, 4])
        self.assertIn("error", replies[2])
        self.assertTrue(replies[3]["img"])
        # A trip moves him. A second request for the same moment does not.
        self.assertNotEqual(replies[0]["foot"], talk([dict(SCENE, id=1, cfg=CFG, act="wandering", value="lot"),
                                                      dict(id=2, dt=1.5)])[1]["foot"])

    def test_the_costume_control_hides_on_a_pc_without_3d_graphics(self):
        from bruddy_settings import flat_mark
        flat_mark().parent.mkdir(parents=True, exist_ok=True)
        scene = dict(SCENE, id=1, cfg=CFG | {"costume": "tie"}, act="costume", value="tie")
        with patch.object(stage.Renderer, "open", side_effect=OSError("no driver")):
            self.assertEqual(talk([scene])[0]["error"], stage.NO_3D)
        self.assertTrue(flat_mark().exists())
        # A new driver brings it back.
        self.assertTrue(talk([scene])[0]["img"])
        self.assertFalse(flat_mark().exists())


if __name__ == "__main__":
    unittest.main()
