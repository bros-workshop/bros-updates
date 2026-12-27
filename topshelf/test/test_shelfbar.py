"""A bar made of pieces: the names in the book are the ones the bar can draw, a bar written down is the bar it was, and
moving, saving, going back and undoing do what they say."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import contextlib
import copy
import io
import json
import os
import re
import runpy
import subprocess
import tomllib
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

TOP = Path(__file__).resolve().parents[1]
GEN = runpy.run_path(str(TOP / "tools/gen-noctalia.py"))
B = GEN["shelf_bar"]()
os.environ["TS_NOCTALIA_CAPS"] = "/nowhere"      # what the shell here can do is no matter of these tests
LAPTOP = {"power": {"battery": True}, "monitors": [{"connector": "eDP-1", "preferred_mode": "1920x1080", "scale": 1.6}]}
BIGGER = {**LAPTOP, "monitors": [{**LAPTOP["monitors"][0], "scale": 1.5}]}
DESK = {"power": {"battery": False}, "monitors": [{"connector": "DP-1", "preferred_mode": "2560x1440", "scale": 1}]}


class Bar:
    """Somebody's choices, and the bar the generator makes of them."""
    def __init__(self, rig=LAPTOP, deck=None, **mine):
        self.mine, self.rig, self.deck = mine, rig, {"name": "golden-era", "topshelf": deck or {}}

    def made(self, *flags):
        with TemporaryDirectory() as room:
            args = []
            for name, what in (("deck", self.deck), ("rig", self.rig), ("local", self.mine)):
                Path(room, name).write_text(json.dumps(what))
                args += ["--" + name, str(Path(room, name))]
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                GEN["main"]([*args, *flags])
        return out.getvalue()

    def shown(self):
        return json.loads(self.made("--pieces"))

    def lanes(self):
        """What the shell would put side by side, on this screen, with the pieces of each group of meters."""
        made = tomllib.loads(self.made())
        bar = made["bar"]["default"]
        bar = {**bar, **next(iter(bar.get("monitor", {}).values()), {})}
        self.widgets = made["widget"]
        return [bar[lane] for lane in ("start", "center", "end")]

    def ask(self, *words):
        mine = copy.deepcopy(self.mine)
        said = B.ask(mine, self.shown(), *words)
        self.mine = mine
        return said

    def __getitem__(self, lane):
        return self.shown()[lane]


class ByHand(unittest.TestCase):
    def test_controller_tap_hold_and_direction(self):
        import barpad as pad
        buttons = pad.Buttons([0x130, 0x131, 0x133, 0x134], [0x10, 0x11])
        def press(kind, n, value=1):
            return list(buttons.read(pad.EVENT.pack(0, value, kind, n)))
        self.assertEqual(press(pad.BUTTON | 128, 0), [])
        self.assertEqual(press(pad.BUTTON, 0), [])
        self.assertEqual(press(pad.BUTTON, 0, 0), [("a", False)])
        self.assertEqual(press(pad.BUTTON, 0), [])
        self.assertEqual(press(pad.AXIS, 1, 32767), [("down", True)])
        self.assertEqual(press(pad.AXIS, 1, 0), [])
        self.assertEqual(press(pad.BUTTON, 0, 0), [])
        self.assertEqual(press(pad.AXIS, 0, -32767), [("left", False)])
        self.assertEqual(press(pad.BUTTON, 2), [("x", False)])
        self.assertEqual(press(pad.BUTTON, 3), [("y", False)])

    def test_only_exact_rectangles_even_in_a_pill(self):
        import barcuts
        from PIL import Image
        lanes = B.catalog({"right": [["internet:house", "internet:rings", "battery"]]})
        widgets = {"ts_m1": {"meters": ["net"], "compact": True, "pieces": ["internet:house", "internet:rings"]}}
        rack = dict(name="ts_m1", state="shown", parts=[dict(index=1, state="shown", x=83, y=3, width=44, height=32),
                                                       dict(index=0, state="hidden")])
        cell = dict(name="ts_cell", state="shown", x=127, y=3, width=30, height=32)
        strip = dict(x=7, y=3, width=300, height=34, widgets=[dict(lane="right", members=[rack, cell])])
        boxes = barcuts.rectangles(strip, widgets, lanes)
        self.assertEqual(boxes["internet0"]["state"], "hidden")
        self.assertEqual(boxes["internet1"]["x"], 83)
        image = Image.new("RGB", (450, 51), "white")
        cuts = barcuts.cuts(image, strip, boxes)
        self.assertEqual(set(cuts), {"internet1", "battery0"})
        self.assertEqual(cuts["internet1"]["width"], 44)
        # Asleep, Wakes up is a globe at the end of an empty room. The cut is the globe.
        image.paste("black", (round((83 + 24 - 7) * 1.5), 6, round((83 + 44 - 7) * 1.5), 40))
        self.assertEqual(barcuts.cuts(image, strip, boxes)["internet1"]["width"], 20)
        del rack["parts"]
        self.assertEqual(barcuts.rectangles(strip, widgets, lanes), {"battery0": cell})
        self.assertEqual(barcuts.take({}, lambda cmd: "unknown", self.fail, widgets, lanes), {"cuts": {}, "states": {}})

    def test_meter_edges_at_fractional_scale(self):
        import base64
        import barcuts
        from PIL import Image
        image = Image.new("RGB", (1920, 53), "black")
        strip = dict(x=0, y=0, width=1280, height=35)
        boxes = {"disk0": dict(state="shown", x=846, y=3, width=50.5, height=30),
                 "corner0": dict(state="shown", x=1270, y=0, width=10, height=35)}
        # The bright corner is in the one-pixel fringe past the outward-rounded box.
        image.putpixel((1345, 50), (56, 217, 222))
        cuts = barcuts.cuts(image, strip, boxes)
        def picture(name):
            return Image.open(io.BytesIO(base64.b64decode(cuts[name]["image"].split(",")[1])))
        self.assertEqual(cuts["disk0"]["width"], 50.5)
        self.assertEqual(picture("disk0").size, (78, 48))
        self.assertEqual(picture("disk0").getpixel((77, 47)), (56, 217, 222))
        self.assertEqual(picture("corner0").size, (16, 53))

    def test_back_to_saved_bar_when_only_its_look_changed(self):
        bar = Bar(meter_layout="four-questions", battery_skin="boost")
        bar.ask("save", "Work")
        bar.ask("use", "Work")
        bar.mine["battery_skin"] = "hearts"
        bar.ask("back")
        self.assertEqual(bar.mine["battery_skin"], "boost")
        self.assertEqual(bar.mine["bar"]["from"], "Work")

    def test_whole_preset_and_meter_set(self):
        bar = Bar(meter_layout="four-questions", battery_skin="boost", looks={"internet": "wakes-up"})
        bar.ask("move", "clock", "middle")
        GEN["change_local"](bar.mine, "set", "meter_layout", "wings")
        self.assertIn("clock", bar["middle"])
        B.edit(bar.mine, bar.shown(), {"op": "preset", "name": "arcade"})
        self.assertEqual(bar.shown()["from"], "arcade")
        self.assertEqual(bar.mine["battery_skin"], "boost")
        self.assertNotIn("bar", bar.mine)
        self.assertNotIn("looks", bar.mine)

    def test_one_occurrence_at_a_time(self):
        bar = Bar(meter_layout="four-questions")
        def edit(**request):
            return B.edit(bar.mine, bar.shown(), request)
        edit(op="add", piece="internet", lane="middle")
        edit(op="look", piece="internet", number=1, look="blocks")
        self.assertEqual(bar["middle"], ["internet:house"])
        self.assertIn("internet:blocks", bar["right"])
        edit(op="move", piece="internet", number=0, lane="right", before={"piece": "load"})
        self.assertEqual(bar["middle"], [])
        self.assertEqual([e for e in bar["right"] if e.startswith("internet")], ["internet:blocks", "internet:house"])
        edit(op="remove", piece="internet", number=1)
        self.assertIn("internet:blocks", bar["right"])
        self.assertNotIn("internet:house", bar["right"])
        for piece in ("shelf", "tray"):
            with self.assertRaises(B.Already):
                edit(op="add", piece=piece, lane="left")
        with self.assertRaises(B.Sorry):
            edit(op="remove", piece="microphone")

    def test_real_capsule_across_the_edge_of_a_rack(self):
        bar = Bar(meter_layout="four-questions")
        bar.ask("join", "memory")
        self.assertIn(["memory:four-questions", "battery:four-questions"], bar["right"])
        made = tomllib.loads(bar.made())
        config = made["bar"]["default"]
        group = config["capsule_group"][0]
        self.assertTrue(group["enabled"])
        self.assertIn("group:" + group["id"], config["end"])
        self.assertEqual(group["members"], ["ts_m2", "ts_cell"])
        self.assertEqual(made["widget"]["ts_m2"]["pieces"], ["memory:four-questions"])
        bar.ask("apart", "battery")
        self.assertNotIn("capsule_group", tomllib.loads(bar.made())["bar"]["default"])

    def test_a_studio_drop_keeps_parts_from_newer_versions(self):
        bar = Bar(bar={"left": ["clock", "future", "workspaces"], "right": ["internet:future", "sound"]})
        B.edit(bar.mine, bar.shown(), {"op": "move", "piece": "clock", "lane": "right", "before": {"piece": "sound"}})
        self.assertEqual(bar["left"], ["future", "workspaces"])
        self.assertEqual(bar["right"], ["internet:future", "clock", "sound"])


class TooFull(unittest.TestCase):
    """What leaves a bar of one's own when it is too full. The shell does it (qoopa/tests/bar_room_test.cpp); this is the order."""
    def setUp(self):
        self.room = TemporaryDirectory()
        self.addCleanup(self.room.cleanup)
        self.addCleanup(os.environ.update, TS_NOCTALIA_CAPS="/nowhere")
        Path(self.room.name, "caps").write_text("prism_toast 1\nbar_room 1\n")
        os.environ["TS_NOCTALIA_CAPS"] = str(Path(self.room.name, "caps"))

    def test_only_on_a_bar_of_ones_own_and_a_shell_that_can(self):
        bar = Bar(meter_layout="four-questions")
        self.assertNotIn("gives_way", bar.made())
        self.assertNotIn("leaves", bar.made())
        bar.ask("move", "clock", "right")
        self.assertIn("gives_way", bar.made())
        os.environ["TS_NOCTALIA_CAPS"] = "/nowhere"
        self.assertNotIn("gives_way", bar.made())
        self.assertNotIn("leaves", bar.made())

    def test_only_a_clock_in_the_middle_centers_its_ink(self):
        bar = Bar(BIGGER, clock_style="two-lines")
        for index, lane in ((1, "middle"), (2, "right"), (0, "left")):
            bar.ask("move", "clock", lane)
            name, = (n for n in bar.lanes()[index] if n.startswith("ts_clock"))
            self.assertEqual(bar.widgets[name].get("center_ink", False), lane == "middle")

    def test_the_order(self):
        self.assertLessEqual(B.LEAVES.keys(), B.PIECES.keys())
        self.assertLessEqual(B.READS.keys(), B.LEAVES.keys())
        for piece in ("clock", "battery", "shelf", "workspaces", "power-button", "camera", "microphone", "search"):
            self.assertNotIn(piece, B.LEAVES)
        bar = Bar(DESK, weather=True, show_usage=True, viz=True, meter_layout="four-questions")
        bar.ask("add", "disk")
        lanes = bar.lanes()
        for name in (n for lane in lanes for n in lane):
            widget, piece = bar.widgets.get(name, {}), B.OF.get(name)
            if "pieces" in widget:
                self.assertEqual([int(n) for n in widget["leaves"]], [B.LEAVES[e.split(":")[0]] for e in widget["pieces"]])
                continue
            self.assertEqual("gives_way" in widget, piece in B.LEAVES and not (piece in B.SHORTENS and name not in B.SHORTER), name)
            if piece in B.SHORTENS and "gives_way" in widget:       # a shorter one stands in, and that one stays
                self.assertNotIn("gives_way", bar.widgets[widget["gives_way_to"]], name)
        self.assertTrue(bar.widgets["ts_tray"]["drawer"])

    def test_the_bar_is_the_same_otherwise(self):
        for start in ({"meter_layout": "wings"}, {"profile": "hud"}, {"profile": "arcade"}, {"profile": "island"}, {}):
            bar = Bar(BIGGER, **start)
            bar.ask("move", "sound", "left")
            with_room = bar.lanes(), tomllib.loads(bar.made())["bar"]
            os.environ["TS_NOCTALIA_CAPS"] = "/nowhere"
            self.assertEqual(with_room, (bar.lanes(), tomllib.loads(bar.made())["bar"]), start)
            os.environ["TS_NOCTALIA_CAPS"] = str(Path(self.room.name, "caps"))


class TheBook(unittest.TestCase):
    """tools/pieces.json and plugin/pieces.luau say the same."""
    def setUp(self):
        self.luau = (TOP / "plugin/pieces.luau").read_text()

    def test_every_look_can_be_drawn(self):
        drawn = {name: reads.split() for name, reads in re.findall(r'^look\("([\w:-]+)", \d+, "([\w ]+)"', self.luau, re.M)}
        rows = re.search(r"for id, piece in pairs\(\{(.*?)\}\)", self.luau, re.S)[1]
        for meter, piece in re.findall(r'(\w+) = "([\w-]+)"', rows):
            self.assertEqual(B.METER[meter], piece)
            drawn |= {f"{piece}:{row}": [meter] for row in B.ROWS}
        named = {f"{piece}:{look}": B.reads(piece, look) for piece in B.READS for look in B.PIECES[piece]["looks"]}
        self.assertEqual(drawn, named)
        self.assertEqual({k for k in B.BOOK["wide"] if ":" in k}, {k for k in named if k.split(":")[1] not in (*B.ROWS, "tower") or k == "internet:tower"})

    def test_the_meter_layouts_are_the_same(self):
        body = re.search(r"local LAYOUTS = \{(.*?)\n\}", self.luau, re.S)[1]
        layouts = {name: re.findall(r'"([\w:-]+)"', row) for name, row in re.findall(r'\["([\w-]+)"\] = \{(.*?)\}', body)}
        self.assertEqual(layouts, {k: v["pieces"] for k, v in B.SETS.items() if "pieces" in v})
        shared = re.search(r"local WITH_BATTERY = \{(.*?)\}", self.luau)[1]
        self.assertEqual(re.findall(r'\["([\w:-]+)"\]', shared), B.BOOK["with_battery"])
        self.assertEqual(tuple(B.SETS), GEN["TS_ENUMS"]["meter_layout"])

    def test_the_words_know_every_part_and_look(self):
        lingo = tomllib.loads((TOP / "lingo.toml").read_text())
        slots = {s["name"]: {v[0] for v in s["values"]} for s in lingo["slot"]}
        parts = set(B.PIECES) - {"space"}
        self.assertEqual((slots["barpart"], slots["barother"]), (parts, parts))
        for name in ("barpart", "barother", "barmeter"):        # and what a reply calls a part can be said back
            slot = next(s for s in lingo["slot"] if s["name"] == name)
            heard = {v[1].casefold() or v[0]: v[0] for v in slot["values"]} | slot["synonyms"]
            for piece in slots[name]:
                self.assertEqual(heard.get(B.called(piece).casefold()), piece, (name, piece))
        self.assertEqual(slots["barmeter"], set(B.READS))
        self.assertEqual(slots["barlook"], {look for piece in B.READS for look in B.PIECES[piece]["looks"]})
        self.assertEqual(slots["barpreset"], {*B.SETS, *GEN["ISLAND_EVENTS"]})


class NoBarOfTheirOwn(unittest.TestCase):
    def test_nothing_about_pieces_is_written(self):
        for layout in GEN["TS_ENUMS"]["meter_layout"]:
            self.assertNotIn("pieces", Bar(meter_layout=layout).made())
        self.assertEqual(Bar(meter_layout="four-questions").made(), Bar(meter_layout="four-questions", looks={}, bar=None, bars={"Work": {}}).made())

    def test_one_look_leaves_the_rest(self):
        bar = Bar(meter_layout="four-questions")
        before = bar.lanes()
        self.assertEqual(bar.ask("look", "internet", "Wakes up"), "Internet: Wakes up.")
        self.assertEqual(bar.mine, {"meter_layout": "four-questions", "looks": {"internet": "wakes-up"}})
        self.assertEqual(bar.lanes(), before)
        self.assertEqual(bar.widgets["ts_io_c"]["pieces"], ["internet:wakes-up", "load:four-questions", "heat:four-questions", "memory:four-questions"])
        bar.mine.pop("meter_layout")        # and on Labels right it stands among the rows
        self.assertEqual(bar.shown()["right"][7:13], ["processor:labels-right", "graphics:labels-right", "memory:labels-right",
                                                      "heat:labels-right", "internet:wakes-up", "power:labels-right"])

    def test_a_deck_can_bring_looks_and_a_bar(self):
        bar = Bar(deck={"meter_layout": "wings", "looks": {"internet": "rings", "memory": "tower"}}, looks={"internet": "blocks"})
        bar.lanes()
        self.assertEqual(bar.widgets["ts_io_c"]["pieces"], ["memory:tower", "load:wings", "internet:blocks"])
        bar = Bar(deck={"bar": {"from": "it", "left": ["clock"], "middle": [], "right": ["sound"]}})
        self.assertEqual(bar.lanes()[2], ["ts_heybro", "ts_volcap"])
        bar.mine["profile"] = "hud"
        self.assertIn("workspaces", "".join(bar["middle"]))


class WrittenDown(unittest.TestCase):
    def test_it_is_the_bar_it_was(self):
        for rig in (LAPTOP, BIGGER, DESK):
            for profile in GEN["ISLAND_EVENTS"]:
                for more in ({}, {"meter_layout": "four-questions"}, {"clock_position": "center"}, {"clock_style": "two-lines"}):
                    with self.subTest(profile=profile, more=more, screen=rig["monitors"][0]):
                        bar = Bar(rig, profile=profile, **more)
                        shown = bar.shown()
                        names = [[w for w in lane if not re.match(r"ts_(io|sys)", w)] for lane in bar.lanes()]
                        if names[2][:1] == ["ts_gap"]:
                            names[2].pop(0)      # a space at the end of a row
                        scale = tomllib.loads(bar.made())["bar"]
                        bar.mine["bar"] = {k: shown[k] for k in ("from", "deck", *B.LANES)}
                        self.assertEqual([[w for w in lane if not re.match(r"ts_m\d", w)] for lane in bar.lanes()], names)
                        self.assertEqual({k: bar.shown()[k] for k in B.LANES}, {k: shown[k] for k in B.LANES})
                        for name in ("thickness", "widget_spacing", "margin_edge"):
                            self.assertEqual(tomllib.loads(bar.made())["bar"]["default"].get(name), scale["default"].get(name))


class Reading(unittest.TestCase):
    """A file from another version, or a broken one."""
    def test_what_it_does_not_know(self):
        bar = Bar(bar={"left": ["shelf", "hologram", "clock:sundial"], "middle": 7,
                       "right": ["internet:telepathy", {"piece": "heat", "look": "four-questions"}, ["sound", ["power-button"]], "local/wifi:rate", None, "sound"]})
        kept = copy.deepcopy(bar.mine)
        left, middle, right = bar.lanes()
        self.assertEqual((left, middle), (["ts_chip", "ts_hands", "clock"], []))
        self.assertEqual(right, ["ts_heybro", "ts_m1", "ts_volcap", "ts_power", "local/wifi:rate"])
        self.assertEqual(bar.widgets["ts_m1"]["pieces"], ["internet:house", "heat:four-questions"])
        bar.ask("move", "clock", "right")        # and a change keeps what it doesn't know
        self.assertEqual(bar.mine["bar"]["left"], ["shelf", "hologram"])
        self.assertIn("internet:telepathy", bar.mine["bar"]["right"])
        self.assertEqual(kept["bar"]["middle"], 7)

    def test_a_file_that_is_no_bar(self):
        plain = Bar().made()
        for junk in ("mine", 3, [], {}, {"left": []}, {"left": "clock"}, {"from": "x"}):
            self.assertEqual(Bar(bar=junk).made(), plain, junk)

    def test_looks_that_are_none(self):
        for layout in ("labels-right", "four-questions"):
            plain = Bar(meter_layout=layout).made()
            for junk in ("rings", 3, ["rings"], {"internet": "telepathy"}, {"internet": ["rings"]}, {"moon": "rings"}, {"clock": "rings"}):
                self.assertEqual(Bar(meter_layout=layout, looks=junk).made(), plain, junk)

    def test_a_camera_or_a_microphone_always_shows(self):
        left, _, right = Bar(bar={"left": ["clock"], "middle": [], "right": ["sound"]}).lanes()
        self.assertIn("ts_hands", left)
        self.assertIn("ts_heybro", right)

    def test_the_battery_only_where_there_is_one(self):
        some = {"left": ["battery", "clock"], "middle": [], "right": ["sound"]}
        self.assertIn("ts_cell", Bar(LAPTOP, bar=some).lanes()[0])
        self.assertNotIn("ts_cell", Bar(DESK, bar=some).lanes()[0])


class Asking(unittest.TestCase):
    def sorry(self, bar, *words):
        before = copy.deepcopy(bar.mine)
        with self.assertRaises(B.Sorry) as no:
            bar.ask(*words)
        self.assertEqual(bar.mine, before)
        return str(no.exception)

    def test_moving(self):
        bar = Bar(meter_layout="four-questions")
        self.assertEqual(bar.ask("move", "clock", "middle"), "The clock is in the middle now.")
        self.assertEqual(bar["middle"], ["clock"])
        self.assertEqual(bar.ask("move", "clock", "right"), "The clock is on the right now.")
        self.assertEqual(bar["right"][-2:], ["clock", "power-button"])
        self.assertEqual(bar.ask("move", "clock", "left"), "The clock is on the left now.")
        self.assertEqual(bar["left"][:4], ["search", "shelf", "camera", "clock"])
        self.assertEqual(self.sorry(bar, "move", "clock", "left"), "The clock is already on the left.")
        bar.ask("move", "battery", "after", "clock")
        self.assertEqual(bar["left"][3:5], ["clock", "battery:four-questions"])
        self.assertEqual(bar.ask("swap", "clock", "sound"), "The clock and the sound have swapped places.")
        self.assertEqual((bar["left"][3], "clock" in bar["right"]), ("sound", True))
        self.assertEqual(bar.mine["bar"]["from"], "four-questions")

    def test_arcades_clock_comes_out(self):
        bar = Bar(profile="arcade")
        self.assertEqual(bar["middle"], ["workspaces:arcade"])
        bar.ask("move", "clock", "right")
        self.assertEqual(bar.lanes()[1], ["ts_spaces"])
        self.assertEqual(bar.widgets["ts_spaces"]["style"], "dots")
        self.assertIn("ts_clock", bar.lanes()[2])
        bar.ask("back")
        self.assertEqual(bar.mine, {"profile": "arcade"})

    def test_on_and_off(self):
        bar = Bar(show_battery=True)
        self.assertEqual(bar.ask("remove", "battery"), "The battery is off the bar.")
        self.assertIs(bar.mine["show_battery"], False)
        self.assertNotIn("ts_cell", bar.lanes()[2])
        self.assertIn("isn't on your bar", self.sorry(bar, "remove", "battery"))
        bar.ask("add", "battery")
        self.assertEqual(bar.lanes()[2].index("ts_cell"), bar.lanes()[2].index("ts_m1") + 1)
        self.assertIn("so it stays", self.sorry(bar, "remove", "camera"))
        self.assertIn("no battery", self.sorry(Bar(DESK), "add", "battery"))
        bar = Bar(meter_layout="four-questions")
        bar.ask("remove", "battery")
        bar.ask("add", "battery")
        self.assertEqual(bar["right"].index("battery:four-questions"), bar["right"].index("memory:four-questions") + 1)
        bar = Bar()
        bar.ask("add", "disk")
        self.assertIn("disk:labels-right", bar["right"])

    def test_meters_that_share_a_drawing(self):
        bar = Bar(meter_layout="spine")
        self.assertIn("part of the processor and graphics", self.sorry(bar, "look", "internet", "rings"))
        self.assertIn("one piece here", self.sorry(Bar(meter_layout="wings"), "move", "processor", "left"))
        bar = Bar()
        bar.ask("look", "graphics", "Twin dials")
        self.assertEqual([e for e in bar["right"] if e.split(":")[0] in ("load", "processor", "graphics")], ["load:twin-dials"])

    def test_another_set_of_meters_where_they_stand(self):
        bar = Bar(profile="hud")
        bar.ask("move", "clock", "middle")
        GEN["change_local"](bar.mine, "set", "meter_layout", "four-questions")
        self.assertEqual([e for e in bar["left"][3:] if e != "space"], ["internet:house", "load:four-questions", "heat:four-questions", "memory:four-questions"])
        self.assertIn("battery:four-questions", bar["right"])
        self.assertIn("clock", bar["middle"])

    def test_saving_and_going_back(self):
        bar = Bar(battery_skin="coins")
        bar.ask("move", "clock", "middle")
        self.assertEqual(bar.ask("save", "Work"), "Saved as Work. “bro use my Work bar” brings it back.")
        self.assertIn("Pick another name", self.sorry(bar, "save", "Four", "questions"))
        bar.ask("remove", "tray")
        bar.mine["battery_skin"] = "hearts"
        self.assertEqual(bar.ask("back"), "Your Work bar is as you saved it.")
        self.assertIn("tray", bar["right"])
        self.assertEqual(bar.mine["battery_skin"], "coins")
        self.assertIsNone(bar.ask("back"))
        self.assertNotIn("bar", bar.mine)
        bar.ask("use", "work")
        self.assertEqual(bar["middle"], ["clock"])
        self.assertEqual(self.sorry(bar, "use", "Play"), "No bar is saved as Play. You have Work.")
        bar.ask("forget", "WORK")
        self.assertNotIn("bars", bar.mine)
        bar.mine |= {"profile": "hud", "corners": "cut"}
        bar.ask("deck")
        self.assertEqual(bar.mine, {"battery_skin": "coins", "corners": "cut"})

    def test_a_new_deck_keeps_it(self):
        bar = Bar()
        bar.ask("move", "clock", "right")
        order = {lane: bar[lane] for lane in B.LANES}
        bar.deck = {"name": "zalgo", "topshelf": {"profile": "arcade", "battery_skin": "potion"}}
        self.assertEqual({lane: bar[lane] for lane in B.LANES}, order)
        bar.lanes()
        self.assertEqual(bar.widgets["ts_cell"]["skin"], "potion")      # what nobody picked is the Deck's

    def test_undo(self):
        with TemporaryDirectory() as room:
            past, bar = Path(room, "undo.json"), Bar(meter_layout="four-questions")
            history = [copy.deepcopy(bar.mine)]
            for words in (("look", "internet", "rings"), ("move", "clock", "middle"), ("save", "Work"), ("swap", "battery", "sound"), ("back",)):
                before = copy.deepcopy(bar.mine)
                bar.ask(*words)
                B.remember(past, before, bar.mine)
                history.append(copy.deepcopy(bar.mine))
            while len(history) > 1:
                self.assertEqual(bar.mine, history.pop())
                past.write_text(json.dumps(B.undo(past, bar.mine)))
            self.assertEqual(bar.mine, history[0])
            with self.assertRaises(B.Sorry):
                B.undo(past, bar.mine)
            B.remember(past, {}, {"bar": {"left": ["clock"]}})
            with self.assertRaisesRegex(B.Sorry, "another way since"):
                B.undo(past, bar.mine)


class TheOtherSettings(unittest.TestCase):
    """Studio, Toggles and the older sentences, while the bar is somebody's own."""
    def test_they_reach_it(self):
        bar = Bar()
        bar.ask("move", "clock", "middle")
        set_ = lambda key, value: GEN["change_local"](bar.mine, "set", key, value)
        set_("weather", True)
        self.assertIn("weather", bar["left"])
        set_("show_battery", False)
        self.assertNotIn("battery", bar["right"])
        set_("clock_position", "left")
        self.assertEqual(bar["middle"], [])
        set_("meter_layout", "headline")
        self.assertIn("summary:headline", bar["right"])
        set_("extra_end", ["local/wifi:rate"])
        self.assertIn("local/wifi:rate", bar.lanes()[2])
        set_("profile", "neon")
        self.assertNotIn("bar", bar.mine)

    def test_a_whole_set_replaces_a_picked_look(self):
        mine = {"meter_layout": "four-questions", "looks": {"internet": "rings"}}
        GEN["change_local"](mine, "set", "meter_layout", "wings")
        self.assertEqual(mine, {"meter_layout": "wings"})


class TheCommand(unittest.TestCase):
    def test_bro_shelf(self):
        with TemporaryDirectory() as room:
            home = Path(room)
            state, config = home / ".local/state/hyprbro", home / ".config/hyprbro"
            for path in (state, config):
                path.mkdir(parents=True)
            (state / "rig.json").write_text(json.dumps(LAPTOP))
            deck = home / "deck.json"
            deck.write_text(json.dumps({"name": "golden-era", "topshelf": {"meter_layout": "four-questions"}}))
            env = {"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": room, "LANG": "C.UTF-8", "HYPRBRO_NO_LIVE": "1", "HYPRBRO_ROOT": str(TOP.parent),
                   "HYPRBRO_DECK": str(deck), "HYPRBRO_RIG": str(state / "rig.json"), "HYPRBRO_STATE": str(state), "HYPRBRO_CONFIG": str(config)}

            def bro(*words, code=0):
                ran = subprocess.run([TOP / "bin/bro-shelf", *words], env=env, text=True, capture_output=True, check=False)
                self.assertEqual(ran.returncode, code, ran.stderr)
                return (ran.stdout + ran.stderr).strip().splitlines()[0]
            mine = lambda: json.loads((config / "topshelf.json").read_text())
            self.assertEqual(bro("look", "internet", "wakes-up"), "Internet: Wakes up.")
            self.assertIn("internet:wakes-up", (home / ".config/noctalia/topshelf.toml").read_text())
            self.assertEqual(bro("move", "clock", "middle"), "The clock is in the middle now.")
            self.assertEqual(bro("move", "clock", "middle"), "The clock is already in the middle.")
            self.assertIn("isn't on your bar", bro("remove", "weather", code=1))
            self.assertEqual(bro("save", "Late", "night"), "Saved as Late night. “bro use my Late night bar” brings it back.")
            bro("set", "meter_layout", "wings")
            self.assertIn("load:wings", mine()["bar"]["right"])
            bro("unset", "meter_layout")        # what Big Bro does to take it back
            self.assertIn("internet:wakes-up", mine()["bar"]["right"])
            self.assertEqual(bro("undo"), "The bar is as it was before that.")
            self.assertEqual(bro("undo"), "The bar is as it was before that.")
            self.assertEqual(mine(), {"looks": {"internet": "wakes-up"}})
            self.assertEqual(bro("back"), "Your bar is Four questions again.")
            self.assertEqual(mine(), {})


if __name__ == "__main__":
    unittest.main()
