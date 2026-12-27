#!/usr/bin/env python3
"""Offline contract checks. Every owner command runs against a throwaway HOME."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
import os
import select
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[2]
MODEL = [sys.executable, "-IB", str(ROOT / "studio/model.py")]

OWNER = """
import json
from pathlib import Path
import subprocess
import sys

with (Path.home() / "calls").open("a") as out:
    print(json.dumps(sys.argv[1:]), file=out)
command = sys.argv[1]
if command == "deck" and sys.argv[2] == "ride":
    root = Path.home() / "state/hyprbro"
    name = sys.argv[3]
    if name == "business":
        sys.exit(1)
    if name == "zalgo":
        print("ok, not riding Zalgo. Nothing changed.")
        print("Gtk-WARNING: noise", file=sys.stderr)
        sys.exit(1)
    if name != "hellfire":
        (root / "deck.json").write_text(json.dumps({"name": name}))
        (root / "longboard/current").write_text(name)
    if name == "hyperborea":
        sys.exit(1)
elif command == "provider":
    print(json.dumps({"items": [{"value": "answer", "label": "Answer", "selected": True,
                                "badge": True, "danger": True}]}))
elif command == "broken":
    print("owner rejected this choice", file=sys.stderr)
    sys.exit(9)
elif command == "malformed":
    print("this is not JSON")
elif command == "status":
    print("true")
elif command == "live-fixture":
    print(json.dumps({"ok": True, "image": __file__}))
elif command == "facts":
    print(json.dumps({"switch": {"flag": True}, "release": {"version": "BrOS test"}}))
elif command == "shelf" and sys.argv[2:] == ["get", "--studio-json"]:
    print("{}")
elif command in ("notices", "tutorial") and sys.argv[2] == "get":
    print(json.dumps({"enabled": True, "click": "open", "swipe": False} if command == "notices"
                     else {"pace": "relaxed", "turns": True}))
elif command in ("privacy", "update") and sys.argv[2:] == ["status", "--json"]:
    print((Path.home() / "settings.json").read_text())
elif command in ("send", "zone") and sys.argv[2] == "settings":
    print((Path.home() / "settings.json").read_text())
elif command == "fluid":
    print((Path.home() / "plasma.json").read_text())
elif command == "page-state":
    print((Path.home() / "said.json").read_text())
elif command == "check-now":
    print("Update available: test")
elif command == "lock":
    import os
    sample = Path(os.environ["HYPRBRO_ROOT"]) / "boombox/customize/off.png"
    Path(sys.argv[sys.argv.index("--shot") + 1]).write_bytes(sample.read_bytes() if sys.argv[-1] != "broken" else b"incomplete")
elif command == "try" or command == "boombox" and (Path.home() / "simulate-player").exists():
    child = subprocess.Popen(["sleep", "20"])
    path = Path.home() / "demo-pid"
    path.with_suffix(".tmp").write_text(str(child.pid))
    path.with_suffix(".tmp").replace(path)
    child.wait()
"""


class Contract(unittest.TestCase):
    def setUp(self):
        sandbox = tempfile.TemporaryDirectory(prefix="studio-model.")
        self.addCleanup(sandbox.cleanup)
        self.home = Path(sandbox.name)
        owner = self.home / "owner.py"
        owner.write_text(f"#!{sys.executable}\n" + OWNER)
        owner.chmod(0o700)
        self.env = {"PATH": "/usr/bin:/bin", "HOME": str(self.home), "HYPRBRO_NO_LIVE": "1",
                    "HYPRBRO_ROOT": str(ROOT), "STUDIO_BRO": str(owner), "HYPRBRO_SEND_SYSFS": str(self.home / "power")}
        # A laptop, whatever runs the test.
        (self.home / "power/BAT0").mkdir(parents=True)
        (self.home / "power/BAT0/type").write_text("Battery\n")
        for kind in ("CONFIG", "DATA", "STATE", "CACHE"):
            self.env[f"XDG_{kind}_HOME"] = str(self.home / kind.lower())
        self.choices = {
            "key": "dynamic", "type": "choice", "default": "unset", "choices_from": {
                "argv": self.argv("provider"), "current": "selected", "badge": "badge", "opt_in": "danger",
            },
        }
        self.page = {
            "contract": 1, "id": "test",
            "store": {"local": "~/.config/hyprbro/owner.json", "deck_key": "settings",
                      "set": self.argv("set", "{key}", "{json}", "{value}"), "unset": self.argv("unset", "{key}")},
            "after_try": {"status": self.argv("status"), "keep": self.argv("keep", "{key}", "{json}"),
                          "revert": self.argv("revert", "{key}", "{json}")},
            "drop": self.argv("drop", "--", "{paths}"), "try": self.argv("try"),
            "sections": [{"title": "Contract", "options": [
                {"key": "switch.flag", "type": "toggle", "default": True},
                {"key": "mytext", "type": "text", "max_bytes": 4},
                {"key": "play", "type": "action", "argv": self.argv("action")},
                {"key": "future", "type": "unknown"},
                self.choices,
            ]}],
        }
        self.page_file = "data/hyprbro/customize/test.json"
        self.write(self.page_file, self.page)
        self.write("config/hyprbro/owner.json", {"switch": {"flag": False}})
        self.write("state/hyprbro/deck.json", {"settings": {"switch": {"flag": True}}})

    def argv(self, *args):
        return [sys.executable, str(self.home / "owner.py"), *args]

    def write(self, rel, data):
        path = self.home / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data))

    def command(self, *args, ok=True):
        process = subprocess.run([*MODEL, *args], env=self.env, capture_output=True, text=True, timeout=120)
        self.assertTrue(process.stdout.strip(), process.stderr)
        result = json.loads(process.stdout)
        self.assertIs(result["ok"], ok, (result, process.stderr))
        self.assertEqual(process.returncode, 0 if ok else 1)
        return result

    def calls(self):
        path = self.home / "calls"
        return [json.loads(line) for line in path.read_text().splitlines()] if path.is_file() else []

    def test_costume_needs_3d_graphics(self):
        self.write("data/hyprbro/customize/bruddy.json", json.loads((ROOT / "bruddy/customize/bruddy.json").read_text()))

        def page():
            return json.dumps(next(p for p in self.command("model", "--structure")["pages"] if p["id"] == "bruddy"))
        self.assertIn('"costume"', page())
        self.assertIn('"hat"', page())
        self.write("state/hyprbro/bruddy-flat", {})
        self.assertNotIn('"costume"', page())
        self.assertNotIn('"hat"', page())
        self.assertIn('"head"', page())

    def test_the_hat_follows_the_deck_until_somebody_chooses(self):
        def hat():
            row = self.structured("bruddy", "bruddy")["hat"]
            return row["current"], row["source"], row["changed_from_default"], row["unset_label"]
        self.write("state/hyprbro/deck.json", {"name": "abracadabro", "bruddy": {"hat": True}})
        self.assertEqual(hat(), (True, "deck", False, "Following my Deck"))
        self.write("config/hyprbro/bruddy.json", {"hat": "off"})
        self.assertEqual(hat(), (False, "local", True, "Follow my Deck"))
        self.write("config/hyprbro/bruddy.json", {})
        self.write("state/hyprbro/deck.json", {"name": "hellfire"})
        self.assertEqual(hat(), (False, "default", False, "Following my Deck"))

    def test_battery_rows_need_a_battery(self):
        sources = ("boombox/customize/boombox.json", "send/customize/saving.json", "zone/customize/zone.json")
        for source in sources:
            self.write("data/hyprbro/customize/" + Path(source).name, json.loads((ROOT / source).read_text()))

        def rows():
            return {f"{page['id']}.{opt['key']}" for page in self.command("model", "--structure")["pages"]
                    for section in page["sections"] for opt in section["options"]}
        about = {"boombox.charger-in", "boombox.sound-low-battery", "saving.send.auto.on_battery", "zone.battery.idle",
                 "topshelf.show_battery", "topshelf.charger_sound"}
        everything = rows()
        self.assertLessEqual(about, everything)
        self.write("config/hyprbro/rig.json", {"caps": {"battery": False}})
        desktop = rows()
        self.assertFalse({row for row in desktop if "battery" in row or "charger" in row})
        self.assertLessEqual({"boombox.usb-in", "saving.send.auto.on_ac", "zone.ac.idle"}, desktop)
        self.write("config/hyprbro/rig.json", {"caps": {"battery": True}})
        self.assertEqual(rows(), everything)

    def test_bigbro_optional_reader(self):
        self.write("data/hyprbro/customize/bigbro.json",
                   json.loads((ROOT / "bigbro/customize/bigbro.json").read_text()))
        self.env["PATH"] = str(self.home)

        def visible(expect_reader):
            page = next(p for p in self.command("model", "--structure")["pages"] if p["id"] == "bigbro")
            fields = {o["key"]: o for section in page["sections"] for o in section["options"]}
            self.assertTrue({"bigbro.voice", "bigbro.hey_bro", "copies.check_every_file",
                             "backup", "backlight", "desk"} <= fields.keys())
            self.assertEqual("bigbro.t3_aloud" in fields, expect_reader)
            self.assertEqual("T3" in fields["bigbro.hey_bro"]["help"], expect_reader)
            self.assertEqual("bigbro.t3_aloud" in page["main_controls"], expect_reader)
            self.assertEqual("bigbro.t3_aloud" in json.dumps(page["one_page"]), expect_reader)
            if not expect_reader:
                self.assertNotIn("t3", json.dumps(page).lower())

        visible(False)
        tool = self.home / "t3"
        tool.write_text("#!/bin/sh\nexit 1\n")
        visible(False)
        tool.chmod(0o700)
        visible(True)
        tool.unlink()
        for value in [True, False]:
            self.write("config/hyprbro/bigbro.json", {"t3_aloud": value})
            visible(True)
        self.write("config/hyprbro/bigbro.json", {"voice": True})
        visible(False)

    def test_a_page_for_a_battery_needs_one(self):
        self.write("data/hyprbro/customize/low-hp.json", json.loads((ROOT / "core/customize/low-hp.json").read_text()))
        battery = self.home / "power/BAT0"

        def shown():
            model = self.command("model", "--structure", "--window", "studio")
            return any(p["id"] == "low-hp" for p in model["pages"]), model["absent"]
        self.assertEqual(shown(), (True, []))
        # A wireless mouse has one too. It does not run this PC.
        (battery / "scope").write_text("Device\n")
        here, absent = shown()
        self.assertFalse(here)
        self.assertEqual([(p["title"], p["subtitle"], p["why"]) for p in absent],
                         [("Low HP", "Critical Battery", "This PC has no battery")])
        (self.home / "studio").symlink_to(ROOT / "studio")
        test = self.home / "tst_Absent.qml"
        test.write_text("""
import QtTest
import "studio/ui/StudioRoutes.js" as Routes
TestCase {
    name: "Absent"
    function test_search() {
        const absent = """ + json.dumps(absent) + """
        for (const word of ["battery", "low battery", "critical battery", "low hp", "HP", "health"]) {
            const found = Routes.index([], word, "", [], true, absent)
            compare(found[0].link.title, "Low HP", word)
            compare(found[0].link.words, "This PC has no battery")
            verify(!found[0].link.args)
        }
        compare(Routes.index([], "wallpaper", "", [], true, absent).length, 0)
    }
}
""")
        run = subprocess.run(["qmltestrunner", "-input", str(test)], capture_output=True, text=True, timeout=20,
                             env=dict(self.env, PATH="/usr/lib/qt6/bin:/usr/bin:/bin", QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software"))
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        # A link says why too.
        link = subprocess.run([sys.executable, "-IB", ROOT / "studio/system_controls.py", "open", "@studio", "low-hp"],
                              capture_output=True, text=True, timeout=20, env=self.env)
        self.assertEqual((link.returncode, link.stderr.strip()), (1, "This PC has no battery, so Low HP has nothing to show."))

    def test_maintainer_inbox_needs_github_cli(self):
        self.write("data/hyprbro/customize/report.json",
                   json.loads((ROOT / "report/customize/report.json").read_text()))
        self.env["PATH"] = str(self.home)

        def titles():
            page = next(p for p in self.command("model", "--structure")["pages"] if p["id"] == "report")
            return [section["title"] for section in page["sections"]]

        self.assertEqual(titles(), ["Support tickets", "Privacy and report settings", "Delivery"])
        tool = self.home / "gh"
        tool.write_text("#!/bin/sh\nexit 1\n")
        tool.chmod(0o700)
        self.assertEqual(titles(), ["Support tickets", "Privacy and report settings", "Delivery", "Maintainer inbox"])

    def test_search_vocabulary(self):
        """Keep words from 744f886a, December 4 and the restored Studio searchable."""
        # The maintainer inbox and its words show only beside the GitHub CLI.
        (self.home / "gh").write_text("#!/bin/sh\nexit 1\n")
        (self.home / "gh").chmod(0o700)
        self.env["PATH"] += os.pathsep + str(self.home)
        for source in ROOT.glob("*/customize/*.json"):
            self.write("data/hyprbro/customize/" + source.name, json.loads(source.read_text()))
        pages = self.command("model", "--structure")["pages"]
        windows = {name: self.command("model", "--structure", "--window", name) for name in ("studio", "toggles")}
        vocabulary = {}
        for line in Path(__file__).with_name("search-words.tsv").read_text().splitlines():
            key, words = line.split("\t")
            vocabulary[key] = words.split()
        # Run the production Qt search, including its normalization and aliases.
        # Isolate each option so a hit on a neighbor cannot hide a regression.
        (self.home / "studio").symlink_to(ROOT / "studio")
        (self.home / "Fixture.js").write_text(
            "var pages = " + json.dumps(pages) + "\nvar words = " + json.dumps(vocabulary) +
            "\nvar windows = " + json.dumps(windows))
        test = self.home / "tst_Search.qml"
        test.write_text("""
import QtQuick
import QtTest
import "Fixture.js" as Fixture
import "studio/ui/StudioRoutes.js" as Routes
import "studio/ui/Nav.js" as Nav
import "studio/ui/Groups.js" as Groups
import "studio/ui/adaptive" as Adaptive
TestCase {
    name: "SearchVocabulary"
    function test_barPieces() {
        const page = Fixture.pages.find(p => p.id === "topshelf")
        for (const [words, key, owner] of [
                ["battery icon", "battery_skin", "battery"], ["pm as a dot", "clock_pm", "clock"],
                ["workspace looks", "workspaces", "workspaces"], ["meter segments", "segments", "meters"],
                ["usage piece", "show_usage", "usage"], ["weather piece", "weather", "weather"]]) {
            verify(ids(words).includes("topshelf." + key), words)
            compare(page.one_page.groups.filter(g => g.controls.includes(key)).map(g => g.piece).join(), owner, words)
        }
        for (const words of ["internet meter", "wakes up", "internet rings"]) {
            const row = Routes.index(Fixture.pages, words, "").find(row => row.piece === "internet")
            verify(!!row, words)
            compare(row.page.id, "topshelf")
        }
    }
    function test_batteryOptions() {
        const page = Fixture.pages.find(p => p.id === "topshelf")
        const choices = page.sections.find(s => s.options.some(o => o.key === "battery_skin")).options
        const skin = choices.find(o => o.key === "battery_skin")
        const count = choices.find(o => o.key === "battery_hearts")
        const pixel = choices.find(o => o.key === "battery_pixel")
        const saved = skin.current
        for (const choice of skin.choices) {
            skin.current = choice.value
            compare(Nav.optionCounts(page, count), choice.value === "hearts")
            compare(Nav.optionCounts(page, pixel), ["boost","coins","ammo","hearts"].includes(choice.value))
        }
        skin.current = "boost"
        verify(ids("heart count").includes("topshelf.battery_hearts"))
        skin.current = saved
    }
    function ids(query, page) { return Routes.index(Fixture.pages, query, page || "").map(r => r.whole ? r.page.id : r.id) }
    function test_everySettingIsReachable() {
        // Whatever is picked, each setting is in the list beside the editor once: in front, or in the closed group
        // at the end under the thing it belongs to.
        for (const page of Fixture.pages) {
            const all = [].concat(...page.sections.map(s => s.options))
            const rules = page.sections.concat(all).map(x => x.for?.key).filter(Boolean)
            for (const parent of all.filter(o => rules.includes(o.key))) {
                const saved = parent.current
                for (const value of parent.type === "toggle" ? [true,false] : parent.choices.map(c => c.value)) {
                    parent.current = value
                    const rows = Routes.index(Fixture.pages, "", page.id).filter(r => r.page.id === page.id && r.setting)
                    const shut = Groups.arrange(page, rows, "")
                    const found = shut.pinned.concat(shut.entries.filter(e => e.kind === "row").map(e => e.row)).map(r => r.id)
                    compare(shut.entries.filter(e => e.kind === "rest").length, shut.waiting.length ? 1 : 0)
                    for (const thing of shut.waiting) {
                        verify(!!thing.name, page.id + " has settings that belong to nothing named")
                        const open = Groups.arrange(page, rows, thing.id)
                        // A page's only other group is open as soon as the closed one is.
                        const line = open.entries.findIndex(e => e.kind === "thing" && e.thing.id === thing.id || e.kind === "rest" && open.direct)
                        for (let at = line + 1; ["row","part"].includes(open.entries[at]?.kind); at++)
                            if (open.entries[at].kind === "row") found.push(open.entries[at].row.id)
                    }
                    compare(found.sort().join(" "), all.map(o => Routes.optionId(page, o)).sort().join(" "), page.id + " with " + value)
                }
                parent.current = saved
            }
        }
    }
    function test_aSettingWithoutALineOpensAnother() {
        for (const page of Fixture.pages) {
            const all = [].concat(...page.sections.map(s => s.options))
            for (const o of all.filter(o => o.listed === false)) {
                const lead = all.find(x => x.key === o.opens)
                verify(lead && lead.listed === undefined, page.id + "." + o.key + " opens nothing")
                verify(!Nav.listed({setting:o}, lead.key))
            }
        }
        const page = Fixture.pages.find(p => p.id === "wallpapers"), mode = [].concat(...page.sections.map(s => s.options)).find(o => o.key === "wallpapers.mode"), saved = mode.current
        for (const [now, orders] of [["single", 0], ["variants", 1], ["continuation", 1]]) {
            mode.current = now
            compare(Routes.index(Fixture.pages, "", "wallpapers").filter(r => Nav.listed(r, "") && r.setting.type === "order").length, orders)
        }
        mode.current = saved
    }
    function test_devicesAreFound() {
        for (const [query, place] of [["printer", "Devices"], ["monitor", "Devices"], ["wifi password", "Wi-Fi"]])
            verify(Routes.index(Fixture.pages, query).some(r => r.link?.subtitle === place), query)
    }
    function test_everydaySearch() {
        const cases = [
            ["meters", "topshelf.meter_layout"],
            ["see-through bar", "topshelf.opacity"],
            ["quieter notifications", "notices.quiet"],
            ["different lock screen", "bouncer"],
            ["bigger text", "appearance.fit.font_ui_size"],
            ["stop the cube", "kickflip.enabled"],
            ["mouse trail color", "mouse.effect"],
            ["what plays on startup", "boombox.login_chime"],
            ["turn little bro off", "bruddy.enabled"],
            ["transparent bar", "topshelf.opacity"],
            ["startup sound", "boombox.login_chime"],
            ["bigger cursor", "fit.size"],
            ["cursor size", "fit.size"],
            ["how do I make my bar see through?", "topshelf.opacity"],
            ["how do I turn off the cube?", "kickflip.enabled"],
            ["make the text bigger", "appearance.fit.font_ui_size"],
            ["how do I turn off little bro?", "bruddy.enabled"],
            ["change my meters", "topshelf.meter_layout"],
            ["meter style", "topshelf.meter_style"],
            ["bar opacity", "topshelf.opacity"],
            ["see-through", "topshelf.opacity"],
            ["memory, heat and power", "topshelf.meter_style"],
            ["labels right", "topshelf.meter_layout"],
            ["build your own", "topshelf.meter_layout"],
            ["fluid mouse effects", "mouse"],
            ["pointer", "mouse"],
            ["show meter values", "topshelf.values"],
            ["Bouncer", "bouncer"],
            ["wallpaper", "wallpapers"],
            ["cube", "kickflip"],
            ["mouse trail", "mouse"],
            ["night light", "Afterglow"],
            ["volume", "Mixer"],
            ["battery", "low-hp"], ["low battery", "low-hp"], ["critical battery", "low-hp"], ["HP", "low-hp"], ["health", "low-hp"],
            ["battery icon", "topshelf.battery_skin"],
            ["window borders", "windows._resolved.looks.borders"],
            ["rounded corners", "windows._resolved.looks.shape"],
            ["see-through windows", "windows._resolved.looks.glass"],
            ["closing effect", "drip.close_pool"],
            ["clock", "clock"],
            ["move clock", "topshelf.clock_position"],
            ["time zone", "clock"]
        ]
        // Either window finds it, wherever it is.
        for (const [name, here] of Object.entries(Fixture.windows)) {
            const pages = Nav.sorted(here.pages)
            for (const [query, expected] of cases) {
                const first = Routes.index(pages, query, "", here.elsewhere, true)[0]
                // Each window offers its own part of Bouncer.
                compare(first?.id || first?.link?.subtitle, query === "Bouncer" && name === "toggles" ? "password" : expected,
                        query + " in " + name)
                if (query === "meters") verify(!first.choice, "Open the layout without picking a tile")
                if (query === "different lock screen") compare(first.setting.key, "background")
            }
        }
    }
    function test_oneWindowEach() {
        // Every setting is in one window, and a search in the other says which.
        const seen = {}
        for (const [name, here] of Object.entries(Fixture.windows))
            for (const page of here.pages.concat(here.elsewhere.filter(p => p.own_editor)))
                for (const o of [].concat(...page.sections.map(s => s.options))) {
                    const id = Routes.optionId(page, o)
                    verify(!seen[id] || seen[id] === page.window || page.own_editor, id + " is in both windows")
                    seen[id] = page.window
                }
        for (const [id, window] of [["topshelf.opacity","studio"], ["notices.notifications.swipe","studio"], ["zone.saver","studio"],
                                    ["zone.ac.idle","toggles"], ["boombox.pack","toggles"], ["welcome.motion","toggles"], ["clock.clock.zone","toggles"]])
            compare(seen[id], window, id)
        const [far] = Routes.index(Fixture.windows.studio.pages, "sound pack", "", Fixture.windows.studio.elsewhere)
        compare([far.page.window, far.page.id], ["toggles", "boombox"])
    }
    Component {
        id: directory
        Adaptive.Directory {beside:true}
    }
    function test_frontPageButtons() {
        const pages = Fixture.windows.studio.pages.filter(p => p.id !== "test")
        const calls = []
        const host = {studio:{pages}, product:"Studio", desktopSettings:true,
                      openPage:id=>calls.push(id), launch:args=>calls.push(args)}
        const landing = {fresh:id=>false,summary:id=>"",pointed:""}
        for (const [width,height] of [[721,749],[908,468],[529,622]]) {
            const view = createTemporaryObject(directory,this,{host,landing,width,height})
            verify(!view.scrolling, width)
            const rows = [].concat(...view.rows)
            compare(rows.filter(r=>r.header).map(r=>r.header).sort(),["Apps","Away","Desktop","Look"])
            for (const page of pages) {
                const button = view.button(page.id)
                verify(!!button && button.enabled, page.id)
                compare(button.row.title, Nav.pageTitle(page))
                button.click()
                compare(calls.pop(), page.id)
            }
            compare(calls.length,0)
        }
    }
    function test_brandFirst() {
        for (const page of Fixture.pages) {
            const brand = page.navigation?.title || page.title
            if (page.id === "test") continue
            verify(!!brand && Nav.pageTitle(page).startsWith(brand), page.id)
        }
        for (const [id, title] of [["topshelf","Top Shelf · The bar"], ["mouse","Fluid · Pointer"],
                                   ["bouncer","Bouncer · Lock screen"]])
            compare(Nav.pageTitle(Fixture.pages.find(p => p.id === id)), title)
        for (const query of ["labels right","build your own"])
            compare(Routes.index(Fixture.pages,query,"")[0].choice?.value, "labels-right")
    }
    function test_pageNamesAndOrder() {
        // A page's name offers the page before its settings, and words for one of his settings land on it.
        compare(ids("little bro")[0], "bruddy")
        compare(ids("top shelf")[0], "topshelf")
        for (const query of ["meter", "meters", "bar meters", "meter layout"])
            compare(ids(query)[0], "topshelf.meter_layout", query)
        compare(ids("meter style")[0], "topshelf.meter_style")
        compare(ids("bro size")[0], "bruddy.height")
        compare(ids("his head")[0], "bruddy.head")
        compare(ids("bubble")[0], "bruddy.bubble_style")
        compare(ids("wandering")[0], "bruddy.wandering")
        compare(ids("getting around")[0], "bruddy.getting_around")
        verify(new Set(ids("size").map(id => id.split(".")[0])).size > 2)
        // The list beside an editor keeps the page's own order.
        for (const page of Fixture.pages) {
            // The lock screen leads with its four shortcuts on purpose.
            if (page.id === "bouncer") continue
            const own = [].concat(...page.sections.map(s => s.options)).map(o => Routes.optionId(page, o))
            compare(ids("", page.id).join(" "), own.join(" "))
        }
    }
    function test_meterSearchFollowsOwner() {
        const page = Fixture.pages.find(p => p.id === "topshelf")
        const setting = Nav.pageOption(page)
        const saved = setting.current
        for (const value of ["twin-dials", "labels-right", "horizon"]) {
            setting.current = value
            for (const term of ["meter", "meters", "bar meters", "meter layout"]) {
                const row = Routes.index([page], term, "")[0]
                compare(row.setting.key, "meter_layout")
                verify(!row.choice)
                compare(row.activeLayout.value, value, term)
            }
            const named = Routes.index([page], "Wings", "").find(r => r.id === "topshelf.meter_layout")
            compare(named.choice.value, "wings")
        }
        setting.current = saved
    }
    // The same words as the page's default ("Using 5 min"), and every notch leads back to its own number.
    function test_amounts() {
        const idle = {unit: " s", min: 0, max: 14400, zero: "Never", stops: [60, 300, 5400, 0]}
        const said = [[0, "Never"], [45, "45 s"], [60, "1 min"], [90, "1 min 30 s"], [5400, "1 h 30 min"]]
        for (const [n, words] of said) compare(Nav.amount(idle, n), words)
        compare(Nav.amount({unit: "%"}, 60), "60%")
        compare(Nav.amount({show: "%"}, 0.17), "17%")
        compare(Nav.currentLabel({type: "text", blank: "Match the border", current: null}), "Match the border")
        const look = {type: "choice", unmatched: "Yours", choices: [{value: "clear", label: "Clear"}], current: "", inherited_default: true}
        compare(Nav.currentLabel(look), "This Deck's")
        look.saved = {value: ""}
        compare(Nav.currentLabel(look), "Yours")
        idle.stops.forEach((n, i) => { compare(Nav.place(idle, n), i); compare(Nav.at(idle, i), n) })
        compare(Nav.place(idle, 180), 0.5)
        compare(Nav.place(idle, 7200), 2)
        compare(Nav.place({}, 7), 7)
    }
    function test_historicalWords() {
        const remaining = Object.assign({}, Fixture.words)
        const missing = []
        // A setting can be shown on two pages. Its words can come from either.
        const shown = {}
        for (const page of Fixture.pages)
            for (const group of page.sections)
                for (const option of group.options) {
                    const id = Routes.optionId(page, option)
                    // Test the words in the state where this control is enabled.
                    const open = Object.assign({}, option, {for:null})
                    shown[id] = (shown[id] || []).concat(Object.assign({}, page, {sections:[{title:group.title, options:[open]}]}))
                }
        for (const id of Object.keys(remaining).filter(id => shown[id])) {
            for (const term of remaining[id])
                if (!shown[id].some(subject => Routes.index([subject], term, "").some(r => r.id === id)))
                    missing.push(id + " / " + term)
            delete remaining[id]
        }
        verify(!Object.keys(remaining).length, "Missing controls: " + Object.keys(remaining).join(", "))
        verify(!missing.length, missing.length + " missing words: " + missing.slice(0, 20).join(", "))
    }
}
""")
        result = subprocess.run(["/usr/lib/qt6/bin/qmltestrunner", "-input", test],
                                env=dict(self.env, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software"),
                                capture_output=True, text=True, timeout=150)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_one_page_holds_every_setting(self):
        """A page that declares one scroll leaves nothing behind a second page."""
        sources = {json.loads(p.read_text())["id"]: json.loads(p.read_text()) for p in ROOT.glob("*/customize/*.json")}
        sources["topshelf"] = json.loads((ROOT / "topshelf/plugin/assets/customize/topshelf.json").read_text())
        options = {name: {o["key"]: o for s in page["sections"] for o in s["options"]} for name, page in sources.items()}
        # What Toggles shows, and what another page shows, is not on this page.
        moved = {(b["page"], key) for page in sources.values() if page.get("window") == "toggles"
                 for b in page.get("borrow", []) for key in b["keys"]}
        gone = {name: {o["key"] for s in page["sections"] for o in s["options"]
                       if "see" in o or (name, o["key"]) in moved or page.get("window", "studio") !=
                       o.get("window", s.get("window", page.get("window", "studio")))} for name, page in sources.items()}
        seen = 0
        for name, page in sources.items():
            layout = page.get("one_page")
            if not layout:
                continue
            seen += 1
            self.assertTrue((ROOT / "studio/ui/stages" / (layout["stage"] + ".qml")).is_file(), name)
            if name == "topshelf":
                self.assertEqual(layout["groups"][0]["controls"][0], "meter_layout")
                layouts = options[name]["meter_layout"]["choices"]
                self.assertEqual(len(layouts), 7)
                self.assertTrue(all(c["preview"]["image"] for c in layouts))
                custom = next(rule for rule in layout["fold"] if rule["key"] == "meter_layout")
                self.assertEqual(custom["is"], ["labels-right"])
                self.assertEqual(custom["set"], "labels-right")
                self.assertCountEqual(custom["controls"], layout["groups"][0]["controls"][1:])
                for rule in layout["fold"]:
                    self.assertIn(rule["key"], options[name])
                    self.assertFalse(set(rule["controls"]) - set(options[name]))
            else:
                self.assertTrue((ROOT / layout["poster"]).is_file(), name)
            refs = [ref for group in layout["groups"] for control in group["controls"]
                    for ref in ([control] if isinstance(control, str) else control)]
            self.assertEqual(len(refs), len(set(refs)), name)

            def owner(ref):
                if ref in options[name]:
                    return options[name][ref]
                page_id, _, key = ref.partition(".")
                return options.get(page_id, {}).get(key)
            self.assertFalse([ref for ref in refs if not owner(ref)], name)
            self.assertEqual(set(options[name]) - gone[name], {ref for ref in refs if ref in options[name]}, name)
            for ref, needs in layout.get("needs", {}).items():
                self.assertIn(ref, refs)
                for need in needs:
                    self.assertTrue(owner(need["key"]), need)
                    self.assertTrue(need["why"] and ("is" in need) != ("not" in need), need)
            for ref in refs:
                for choice in owner(ref).get("choices", []):
                    tile = (choice.get("preview") or {}).get("tile") if isinstance(choice.get("preview"), dict) else None
                    if tile:
                        # An owner names its own pictures from its folder, and everyone else's from the root.
                        self.assertTrue((ROOT / "topshelf/plugin" / tile.replace("{root}", str(ROOT))).is_file(), tile)
        self.assertTrue(seen)

    def test_shelf_reset_removes_only_personal_edits(self):
        self.write("state/hyprbro/deck.json", {"topshelf": {"meter_layout": "horizon"}})
        self.write("config/hyprbro/topshelf.json", {"meter_style": "ring", "segments": 8})
        shelf = next(p for p in self.command("model", "--structure")["pages"] if p["id"] == "topshelf")
        fields = {o["key"]: o for group in shelf["sections"] for o in group["options"]}
        self.assertEqual(fields["meter_layout"]["current"], "horizon")
        self.assertTrue(fields["meter_layout"]["inherited_default"])
        self.assertFalse(fields["segments"]["inherited_default"])
        self.assertEqual(fields["meter_style"]["undo_value"], "ring")
        self.command("unset", "topshelf", "meter_layout")
        self.assertEqual(self.calls(), [["shelf", "unset", "meter_layout"]])
        self.assertCountEqual(self.command("defaults", "topshelf")["changed"], ["meter_style", "segments"])

    def test_shelf_facts_follow_external_layout_changes(self):
        self.write("state/hyprbro/deck.json", {"topshelf": {"meter_layout": "horizon"}})
        for edits in ({"meter_layout": "twin-dials"}, {"meter_layout": "labels-right"}, {}):
            self.write("config/hyprbro/topshelf.json", edits)
            reply = self.command("facts", "topshelf")
            self.assertFalse(reply["fact_error"])
            field = reply["values"]["meter_layout"]
            self.assertEqual(field["current"], edits.get("meter_layout", "horizon"))
            self.assertEqual(field["inherited_default"], not edits)

    def test_static_model(self):
        result = self.command("model", "--structure")
        self.assertEqual(self.calls(), [])
        pages = {page["id"]: page for page in result["pages"]}
        self.assertCountEqual([page["id"] for page in result["pages"]],
                              ["test", "topshelf", "drip", "longboard", "kickflip", "displays"])
        actions = [(opt["key"], opt["type"], opt["close_panel"])
                   for section in pages["displays"]["sections"] for opt in section["options"]]
        self.assertCountEqual(actions, [("fit-tv", "action", True), ("arrange", "action", True)])
        page = pages["test"]
        opts = {opt["key"]: opt for opt in page["sections"][0]["options"]}
        self.assertIs(opts["switch.flag"]["current"], False)
        self.assertEqual(opts["switch.flag"]["source"], "local")
        self.assertTrue(opts["switch.flag"]["changed_from_default"])
        self.assertFalse(opts["dynamic"]["changed_from_default"])
        self.assertFalse(opts["future"]["can_set"])
        self.command("set", "test", "future", "true", ok=False)
        self.assertEqual(self.calls(), [])

    def test_navigation_names_never_change_routes(self):
        names = json.loads((ROOT / "core/product-names.json").read_text())
        routes = json.loads((ROOT / "studio/share/navigation.json").read_text())
        icons = (ROOT / "welcome/ui/Glyphs.js").read_text()
        for route in routes.values():
            self.assertIn(route["role"], names)
            self.assertIn(route["group"], ("Look", "Motion", "Shell", "Sound", "System"))
            self.assertTrue(route["subtitle"])
            self.assertIn('"' + route["icon"] + '":', icons)
        self.assertNotIn("0xf05b3", icons.lower())
        self.assertNotEqual(routes["windows"]["icon"], routes["topshelf"]["icon"])
        pages = {p["id"]: p for p in self.command("model", "--structure")["pages"]}
        self.assertEqual(pages["test"]["navigation"], {})
        for page_id, role, subtitle in (
            ("longboard", "theme", "Theme"), ("kickflip", "workspace_cube", "Workspaces"),
            ("drip", "window_effects", "Window motion"), ("topshelf", "desktop_bar", "The bar"),
        ):
            with self.subTest(page=page_id):
                nav = pages[page_id]["navigation"]
                self.assertEqual((nav["title"], nav["subtitle"]), (names[role], subtitle))
                self.assertEqual(nav["role"], role)
        self.assertIn("LongBoard", pages["longboard"]["navigation"]["aliases"])
        self.assertEqual(self.calls(), [])

    def test_active_and_all_deck_override_flags(self):
        self.page["store"].update(local=None, set=["bro", "deck", "set", "settings.{key}", "{json}"])
        opts = self.page["sections"][0]["options"]
        opts += [{"key": "inactive", "type": "toggle"}, {"key": "all", "type": "toggle"}]
        self.write(self.page_file, self.page)
        self.write("state/hyprbro/deck.json", {"name": "test-deck", "settings": {"switch": {"flag": True}}})
        self.write("config/hyprbro/deck-overrides.json", {
            "all": {"settings": {"all": True}},
            "decks": {"test-deck": {"settings": {"switch": {"flag": True}}},
                      "other-deck": {"settings": {"inactive": True}}},
        })
        page = next(page for page in self.command("model")["pages"] if page["id"] == "test")
        flags = {opt["key"]: opt["changed_from_default"] for opt in page["sections"][0]["options"]}
        self.assertTrue(flags["switch.flag"])
        self.assertTrue(flags["all"])
        self.assertFalse(flags["inactive"])

    def structured(self, component, page):
        source = ROOT / component / "customize" / f"{page}.json"
        self.write(f"data/hyprbro/customize/{page}.json", json.loads(source.read_text()))
        page = next(p for p in self.command("model", "--structure")["pages"] if p["id"] == page)
        return {opt["key"]: opt for section in page["sections"] for opt in section["options"]}

    def test_arcade_group_undo_preserves_missing_and_explicit_sound_choices(self):
        conf = self.home / "config/hyprbro/arcade.conf"
        key = "arcade.sound"
        for lines, state in (("", "---"), ("survivors.sound = off\ncartridges.sound = on\n", "-01"),
                             ("sound = off\nsurvivors.sound = on\ncartridges.sound = on\n", "011")):
            conf.write_text(lines)
            fields = self.structured("arcade", "arcade")
            self.assertEqual(fields[key]["arcade_sound_state"], state)
            self.assertEqual(fields[key]["inherited_default"], state == "---")
            for action, after in ((["set", "true"], "111"), (["set", "false"], "000"), (["unset"], "---")):
                verb, *args = action
                reply = self.command(verb, "arcade", key, *args, "--expected-sound=" + state)
                self.assertEqual(self.calls()[-1], ["arcade", verb, "sound", *args, "--expect-sound", state])
                saved = reply["sound_undo"]
                self.assertEqual(saved, {"expected": after, "restore_sound": state})
                self.command("set", "arcade", key, json.dumps(saved))
                self.assertEqual(self.calls()[-1], ["arcade", "--restore-sound", after, state])

    def test_arcade_group_history_rejects_bad_input_and_stays_out_of_individual_controls(self):
        fields = self.structured("arcade", "arcade")
        for key in ("arcade.survivors.sound", "arcade.cartridges.sound", "arcade.cartridges.volume"):
            self.assertNotIn("arcade_sound_state", fields[key])
            self.command("unset", "arcade", key, "--expected-sound=011", ok=False)
            self.assertNotIn("sound_undo", self.command("unset", "arcade", key))
            self.assertEqual(self.calls()[-1], ["arcade", "unset", key.removeprefix("arcade.")])
        before = self.calls()
        for bad in (None, 1, "true", {}, {"expected": "111", "restore_sound": 0},
                    {"expected": "--", "restore_sound": "000"}, {"expected": "111", "restore_sound": "011", "extra": 1}):
            self.command("set", "arcade", "arcade.sound", json.dumps(bad), ok=False)
        self.command("set", "arcade", "arcade.sound", "true", "--expected-sound=bad", ok=False)
        self.assertEqual(self.calls(), before)

    def test_arcade_owner_restores_only_the_approved_group(self):
        self.env["STUDIO_BRO"] = str(ROOT / "bin/bro")
        conf = self.home / "config/hyprbro/arcade.conf"
        keep = "# untouched\ncartridges.volume = 4\n"
        conf.write_text(keep + "survivors.sound = off\ncartridges.sound = on\n")
        state = self.structured("arcade", "arcade")["arcade.sound"]["arcade_sound_state"]
        self.command("unset", "arcade", "arcade.sound", "--expected-sound=011", ok=False)
        self.assertEqual(state, "-01")
        saved = self.command("unset", "arcade", "arcade.sound", "--expected-sound=" + state)
        self.assertEqual(conf.read_text(), keep)
        undo = json.dumps(saved["sound_undo"])
        conf.write_text(keep + "survivors.sound = on\n")
        self.command("set", "arcade", "arcade.sound", undo, ok=False)
        self.assertEqual(conf.read_text(), keep + "survivors.sound = on\n")
        conf.write_text(keep + "music = 1\n")
        self.command("set", "arcade", "arcade.sound", undo)
        self.assertEqual(conf.read_text(), keep + "music = 1\nsurvivors.sound = off\ncartridges.sound = on\n")

    def test_undo_uses_the_edited_layer_even_when_saved_and_inherited_look_alike(self):
        self.write("state/hyprbro/deck.json", {"name": "test", "window": {"rounding": 8}})
        layers = {"all": {"window": {"rounding": 8}}, "decks": {"other": {"window": {"rounding": 9}}}}
        self.write("config/hyprbro/deck-overrides.json", layers)
        inherited = self.structured("longboard", "windows")["window.rounding"]
        self.assertEqual((inherited["current"], inherited["source"], inherited["scope"]), (8, "default", "deck"))
        self.assertFalse(inherited["changed_from_default"])
        self.assertTrue(inherited["inherited_default"])
        self.assertEqual(inherited["unset_label"], "Using shared choice")
        self.assertNotIn("undo_value", inherited)
        layers["decks"]["test"] = {"window": {"rounding": 8}}
        self.write("config/hyprbro/deck-overrides.json", layers)
        saved = self.structured("longboard", "windows")["window.rounding"]
        self.assertEqual((saved["current"], saved["source"], saved["undo_value"]), (8, "local", 8))
        self.assertTrue(saved["changed_from_default"])
        self.assertFalse(saved["inherited_default"])
        self.assertEqual(saved["unset_label"], "Use shared choice")

    def test_undo_preserves_shared_lock_text_and_colors_beneath_a_deck_choice(self):
        colors = {"accent": "#ffba63", "accent2": "#fa627e"}
        self.write("state/hyprbro/deck.json", {"name": "test", "bouncer": {"text_success": "Personal"}})
        self.write("config/hyprbro/deck-overrides.json", {
            "all": {"bouncer": {"text_success": "Welcome", "colors": colors}},
            "decks": {"test": {"bouncer": {"text_success": "Personal"}}},
        })
        opts = self.structured("bouncer", "bouncer")
        text = opts["text.success"]
        self.assertEqual((text["current"], text["undo_value"], text["scope"]), ("Personal", "Welcome", "all-decks"))
        self.assertEqual(opts["background"]["scope"], "deck")
        self.assertTrue(opts["background"]["inherited_default"])
        self.assertEqual(json.loads(opts["colors"]["undo_value"]), colors)
        self.assertNotIn("inherited_default", opts["outputs"])

    def test_deck_edits_ignore_derived_caches_and_preserve_owner_selectors(self):
        self.write("state/hyprbro/deck.json", {"name": "test"})
        self.write("state/hyprbro/drip/settings.json", {
            "enabled": True, "open_pool": ["stardust", "portal"], "weighted_open": True, "fire_style": "custom",
        })
        colors = ["#ffa500", "#bb1144"]
        self.write("config/hyprbro/deck-overrides.json", {"decks": {"test": {
            "drip": {"open": "random", "close": "burn|shatter", "fire": colors},
            "kickflip": {"flick": "calmest"},
        }}})
        cube = self.structured("kickflip", "kickflip")
        self.assertEqual(cube["flick"]["undo_value"], "calmest")
        self.assertEqual(cube["enabled"]["scope"], "deck")
        drip = self.structured("drip", "drip")
        self.assertEqual((drip["enabled"]["source"], drip["enabled"]["scope"]), ("default", "deck"))
        self.assertFalse(drip["enabled"]["changed_from_default"])
        self.assertEqual(drip["fire"]["undo_value"], drip["fire_colors"]["undo_value"])
        self.assertEqual(drip["open_pool"]["undo_value"], drip["weighted_open"]["undo_value"])
        for key in ["weighted_open", "close_pool", "fire"]:
            self.command("set", "drip", key, json.dumps(drip[key]["undo_value"]))
        self.command("set", "drip", "fire_colors", '{"selector":"inferno"}')
        for invalid in ['{"selector":false}', '{"key":"other","selector":"burn"}']:
            self.command("set", "drip", "open_pool", invalid, ok=False)
        self.assertEqual(self.calls(), [
            ["drip", "set", "open_pool", '"weighted"'], ["drip", "set", "close_pool", '"burn|shatter"'],
            ["drip", "set", "fire_colors", json.dumps(colors)], ["drip", "set", "fire", '"inferno"'],
        ])
        self.assertCountEqual(self.command("defaults", "drip")["changed"], ["open_pool", "close_pool", "fire"])
        self.assertEqual(len(self.calls()), 7)

    def test_effective_values_do_not_pin_notice_or_tutorial_preferences(self):
        self.write("state/hyprbro/deck.json", {"name": "test", "walkthrough": {"pace": "relaxed"}})
        self.write("config/hyprbro/notices.json", {"swipe": False, "click": "open"})
        self.write("config/hyprbro/walkthrough/settings.json", {"turns": True})
        for page, owner, local, inherited, origin in [
            ("notices", "notices", "notifications.click", "notices.enabled", "default"),
            ("walkthrough", "tutorial", "turns", "pace", "deck"),
        ]:
            initial = self.structured(page, page)
            readback = self.command("facts", page)["values"]
            for group in (initial, readback):
                saved = group[local]
                self.assertEqual(saved["source"], "local")
                self.assertTrue(saved["changed_from_default"])
                self.assertEqual(saved["current"], saved["undo_value"])
                self.assertEqual(group[inherited]["source"], origin)
                self.assertTrue(group[inherited]["inherited_default"])
                self.assertFalse(group[inherited]["changed_from_default"])
            self.assertEqual(self.calls()[-2:], [[owner, "get"], [owner, "status", "--json"]])
        swipe = self.command("facts", "notices")["values"]["notifications.swipe"]
        self.assertIs(swipe["undo_value"], False)

    def test_wallpaper_history_is_shared_between_galleries_and_bound_to_scope(self):
        self.write("state/hyprbro/deck.json", {"name": "test", "wallpapers": {"mode": "single"}})
        first = self.structured("longboard", "wallpapers")
        modes = first["wallpapers.mode"]
        self.assertEqual(modes["scope"], "deck")
        self.assertFalse(modes["changed_from_default"])
        gallery = first["wallpaper.deck"]["undo_value"]
        self.assertEqual(gallery, first["wallpaper.collection"]["undo_value"])
        self.assertEqual(gallery, first["wallpaper.yours"]["undo_value"])
        self.assertNotEqual(gallery, modes["undo_value"])
        self.command("set", "wallpapers", "wallpaper.yours", json.dumps(gallery))
        self.assertEqual(self.calls()[-1], ["wallpaper", "undo", "--previous", "picture." + gallery["wallpaper"]])
        self.command("set", "wallpapers", "wallpaper.yours", '{"wallpaper":"bad"}', ok=False)
        self.assertEqual(len(self.calls()), 1)
        self.write("config/hyprbro/wallpapers.json", {"follow_deck": False})
        self.write("config/hyprbro/deck-overrides.json", {"all": {"wallpapers": {"mode": "single"}}})
        shared = self.structured("longboard", "longboard")
        self.assertEqual(shared["wallpapers.mode"]["scope"], "all-decks")
        self.assertTrue(shared["wallpapers.mode"]["changed_from_default"])
        self.assertNotEqual(shared["wallpapers.mode"]["undo_value"], modes["undo_value"])
        self.assertEqual(shared["wallpaper.follow_deck"]["current"], "off")
        self.command("unset", "longboard", "wallpaper.follow_deck")
        self.assertEqual(self.calls()[-1], ["wallpaper", "follow-deck", "default"])

    def test_customize_shows_the_saved_way_to_change_things(self):
        bro = self.home / ".local/bin/bro"
        bro.parent.mkdir(parents=True)
        bro.write_text(f'#!/bin/sh\nshift\nexec bash "{ROOT}/studio/bin/bro-studio" "$@"\n')
        bro.chmod(0o700)
        def shown():
            run = subprocess.run([sys.executable, "-I", str(ROOT / "topshelf/plugin/bin/customize-model.py"), "facts",
                                  "--file", str(ROOT / "studio/customize/studio.json")],
                                 env=self.env, capture_output=True, text=True, timeout=10)
            return json.loads(run.stdout)
        self.assertEqual(shown(), {"values": {}})                    # nothing saved: the page's own default
        for value, said in (("now", {"studio.changes": {"value": "now"}}), ("try", {})):
            subprocess.run([str(bro), "studio", "set", "changes", value], env=self.env, check=True, timeout=10)
            self.assertEqual(shown(), {"values": said})
            self.assertEqual(self.structured("studio", "studio")["studio.changes"]["current"], value)

    def test_a_choice_kept_in_a_file_of_its_own(self):
        def fade():
            return self.structured("longboard", "wallpapers")["wallpaper.crossfade"]
        fresh = fade()
        self.assertEqual((fresh["current"], fresh["inherited_default"], fresh["scope"]), ("full", True, "machine"))
        self.assertEqual([c["value"] for c in fresh["choices"]], ["full", "quick"])
        self.write("config/hyprbro/wallpapers.json", {"crossfade": "quick"})
        saved = fade()
        self.assertEqual((saved["current"], saved["inherited_default"], saved["unset_label"]),
                         ("quick", False, "Reset to Full"))
        self.command("set", "wallpapers", "wallpaper.crossfade", '"full"')
        self.assertEqual(self.calls()[-1], ["wallpaper", "crossfade", "full"])
        self.command("unset", "wallpapers", "wallpaper.crossfade")
        self.assertEqual(self.calls()[-1], ["wallpaper", "crossfade", "default"])

    def test_wallpaper_panels_save_only_onto_the_deck_they_were_read_on(self):
        # Golden Era showed Zalgo's panels after an order read while Zalgo rode was saved after a ride.
        self.write("state/hyprbro/deck.json", {"name": "golden-era", "wallpapers": {"mode": "continuation"}})
        marker = self.home / "state/hyprbro/longboard/current"
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text("golden-era")
        fields = self.structured("longboard", "wallpapers")
        for key in ("wallpapers.continuation", "wallpapers.variants", "wallpaper.deck"):
            self.assertEqual((fields[key]["scope"], fields[key]["deck_bound"]), ("deck", True), key)
        panels = json.dumps(["/zalgo/wallpaper.jpg", "/zalgo/wallpaper-2.jpg"])
        self.command("set", "wallpapers", "wallpapers.continuation", panels, "--expected-deck", "zalgo", ok=False)
        self.assertEqual(self.calls(), [])
        self.command("set", "wallpapers", "wallpapers.continuation", panels, "--expected-deck", "golden-era")
        self.assertEqual(self.calls(), [["deck", "set", "wallpapers.continuation", panels]])

    def test_deck_ride_checks_saved_state_even_when_the_command_fails(self):
        self.structured("longboard", "longboard")
        self.write("state/hyprbro/deck.json", {"name": "golden-era"})
        marker = self.home / "state/hyprbro/longboard/current"
        marker.parent.mkdir()
        marker.write_text("golden-era")

        def ride(name, before="golden-era", ok=False):
            return self.command("set", "longboard", "name", json.dumps(name), "--expected-deck", before, ok=ok)

        self.assertNotIn("saved", ride("business"))  # Refused before the save.
        self.assertEqual(ride("zalgo")["error"], "")  # "Not now" on its question.
        self.assertNotIn("saved", ride("hellfire"))  # Exited zero without saving.
        partial = ride("hyperborea")
        self.assertTrue(partial["saved"] and partial["partial"])
        self.assertNotIn("saved", ride("vaporwave"))  # Stale choice.
        self.assertNotIn("saved", ride("not listed", "hyperborea"))
        self.assertEqual(len(self.calls()), 4)
        self.assertTrue(ride("golden-era", "hyperborea", ok=True)["saved"])
        marker.write_text("business")
        self.assertNotIn("saved", ride("vaporwave"))
        self.assertEqual(len(self.calls()), 5)

    def test_personal_deck_edits_use_longboard_and_require_a_current_confirmation(self):
        self.env["STUDIO_BRO"] = str(ROOT / "bin/bro")
        self.write("config/hyprbro/decks/mine/deck.json", {"name": "mine", "extends": "hellfire"})
        self.write("state/hyprbro/deck.json", {"name": "hellfire"})
        expected = ("--expected-deck", "hellfire")
        self.command("deck-delete", "hellfire", *expected, "--confirmed", ok=False)
        self.command("deck-delete", "mine", *expected, ok=False)
        self.command("deck-delete", "mine", "--expected-deck", "zalgo", "--confirmed", ok=False)
        self.command("deck-rename", "mine", "Vaporwave", *expected, ok=False)
        self.command("deck-rename", "mine", "Night Owl", *expected)
        folder = self.home / "config/hyprbro/decks/night-owl"
        self.assertTrue((folder / "deck.json").is_file())
        self.command("deck-delete", "night-owl", *expected, "--confirmed")
        self.assertFalse(folder.exists())
        self.assertTrue((self.home / "state/hyprbro/longboard/deleted/night-owl/deck/deck.json").is_file())

    def test_every_deck_of_ours_has_its_filmed_desktop(self):
        for deck in (ROOT / "longboard/decks").glob("*/deck.json"):
            for name in ("desktop.jpg", "desktop.mp4"):
                self.assertTrue((deck.parent / name).is_file(), f"{deck.parent.name}: {name}")
        self.write("config/hyprbro/decks/mine/deck.json", {"name": "mine", "title": "Mine", "extends": "golden-era"})
        ask = ("import json, sys; sys.path[:0] = sys.argv[1:]; import model; "
               "print(json.dumps([model.deck_sample(name)['film'] for name in ('golden-era', 'mine')]))")
        process = subprocess.run([sys.executable, "-c", ask, str(ROOT / "studio"), str(ROOT)],
                                 env=self.env, capture_output=True, text=True, timeout=120)
        ours, mine = json.loads(process.stdout)
        self.assertEqual(ours, str(ROOT / "longboard/decks/golden-era/desktop.mp4"))
        self.assertEqual(mine, "")  # A person's own Deck keeps the drawn one.

    def test_a_deck_shows_its_own_moving_wallpaper(self):
        def film(deck):
            self.write("state/hyprbro/deck.json", {"name": deck, "_resolved": {"dir": str(ROOT / "longboard/decks" / deck)}})
            page = next(p for p in self.command("model")["pages"] if p["id"] == "wallpapers")
            motion = next(o for s in page["sections"] for o in s["options"] if o["key"] == "live.wallpaper")
            return next(c for c in motion["choices"] if c["value"] == "auto")["preview"]["loop"]
        self.write("data/hyprbro/customize/wallpapers.json",
                   json.loads((ROOT / "longboard/customize/wallpapers.json").read_text().replace("{root}", str(ROOT))))
        for deck in ("abracadabro", "moonshine"):
            self.assertEqual(film(deck), str(ROOT / "longboard/decks" / deck / "moving.mp4"))
        self.assertTrue(film("hackerman").endswith("rain-live.mp4"))

    def test_nullable_window_gradients_restore_only_their_saved_deck(self):
        self.write("state/hyprbro/deck.json", {"name": "test"})
        for field in ("glow_colors", "border_colors"):
            key = "window." + field
            self.write("config/hyprbro/deck-overrides.json",
                       {"all": {"window": {field: ["#abcdef"]}}, "decks": {"test": {"window": {field: None}}}})
            marker = self.structured("longboard", "windows")[key]["undo_value"]
            self.assertEqual(marker, {"deck": "test", "restore_null": key})
            self.command("set", "windows", key, json.dumps(marker))
            self.assertEqual(self.calls()[-1], ["deck", "set", key, "null", "--deck", "test"])
            for bad in (None, "null", dict(marker, deck="other"), dict(marker, extra=True)):
                self.command("set", "windows", key, json.dumps(bad), ok=False)
        self.assertEqual(len(self.calls()), 2)

    def test_window_presets_remember_only_this_decks_group_fields(self):
        self.write("state/hyprbro/deck.json", {
            "name": "test", "_resolved": {"looks": {"shape": None, "glow": "halo", "glass": "clear"}},
        })
        layers = {"all": {"window": {"gaps_in": 8, "blur": False}},
                  "decks": {"test": {"window": {"rounding": 13, "glow_colors": None, "glow": True}}}}
        self.write("config/hyprbro/deck-overrides.json", layers)
        rows = self.structured("longboard", "windows")
        shape, glow, glass = (rows["_resolved.looks." + name] for name in ("shape", "glow", "glass"))
        self.assertIsNone(shape["current"])
        self.assertEqual(shape["undo_value"], {"group": "shape", "deck": "test", "overrides": {"rounding": 13}})
        self.assertTrue(shape["can_unset"] and shape["changed_from_default"])
        self.assertEqual(glow["undo_value"]["overrides"], {"glow_colors": None, "glow": True})
        self.assertEqual(glass["scope"], "deck")
        self.assertTrue(glass["inherited_default"])
        self.assertEqual(glass["unset_label"], "Using shared settings")
        self.assertEqual(glass["undo_value"]["overrides"], {})
        self.command("set", "windows", "_resolved.looks.shape", json.dumps(shape["undo_value"]))
        self.assertEqual(self.calls()[-1][:3], ["window", "look", "shape"])
        self.assertEqual(json.loads(self.calls()[-1][-1]), shape["undo_value"])
        self.command("unset", "windows", "_resolved.looks.glow")
        self.assertEqual(self.calls()[-1], ["window", "look", "glow", "default"])

    def test_overviews_use_only_saved_choices_and_cached_checks(self):
        rows = self.structured("core", "privacy")
        self.assertTrue(all(row["current"] is None for row in rows.values()))
        self.write("settings.json", {"saved": {"pictures": None, "weather": "on", "plugin_updates": "official"},
                                     "values": {"pictures": "on"}})
        saved = self.command("facts", "privacy")["values"]
        self.assertFalse(saved["privacy.pictures"]["can_set"])
        self.assertIsNone(saved["privacy.pictures"]["current"])
        self.assertEqual(saved["privacy.weather"]["current"], "on")
        registration = json.loads((ROOT / "core/customize/privacy.json").read_text())
        for subset in (list(rows), list(rows)[:3], list(rows)[1:2]):
            page = dict(registration, sections=[
                dict(section, options=[o for o in section["options"] if o["key"] in subset])
                for section in registration["sections"]])
            self.write("data/hyprbro/customize/privacy.json", page)
            rendered = next(p for p in self.command("model", "--structure")["pages"] if p["id"] == "privacy")
            self.assertEqual(rendered["main_controls"], subset)
        self.structured("core", "updates")
        state = {"update": {"channel": "stable", "auto": "off", "source": "https://example.invalid",
                            "version": "v1", "result": "Update available (v2)", "summary": "New tools"},
                 "_overrides": {"update." + k: False for k in ("auto", "source", "channel")},
                 "checked_at": 1797448500, "available": True, "packages": ["one", "two"],
                 "graphics": "Includes new graphics files for Steam, about 300 MB."}
        self.write("settings.json", state)
        result = self.command("facts", "updates")["values"]["update.result"]
        self.assertEqual(result["checked_at"], state["checked_at"])
        self.assertTrue(result["available"])
        self.assertEqual(result["package_count"], 2)
        self.assertEqual(result["graphics"], state["graphics"])
        self.write("settings.json", dict(state, checked_at=None, error="offline"))
        result = self.command("facts", "updates")["values"]["update.result"]
        self.assertIsNone(result["checked_at"])
        self.assertTrue(result["failed"])
        self.assertFalse(result["available"])
        self.assertEqual(result["package_count"], 0)
        self.assertEqual(self.calls(), [["privacy", "status", "--json"]] + 2 * [["update", "status", "--json"]])

    def test_private_settings_reject_unlisted_choices_before_dispatch(self):
        for component, page, key, invalid in (("report", "report", "report.enabled", "now"),
                                                ("report", "report", "report.include_name", "status"),
                                                ("core", "updates", "update.channel", "check"),
                                                ("core", "privacy", "privacy.weather", "default")):
            self.structured(component, page)
            previous = self.calls()
            self.command("set", page, key, json.dumps(invalid), "--confirmed", ok=False)
            self.assertEqual(self.calls(), previous)

    def test_machine_resets_follow_the_owner_and_preserve_an_explicit_default(self):
        rows = self.structured("send", "saving")
        self.assertTrue(all(row["can_unset"] for row in rows.values() if row["can_set"]))
        self.assertEqual(rows["send.thermal"]["source"], "pending")
        self.assertEqual(self.calls(), [])
        facts = {key: row["default"] for key, row in rows.items() if row["can_set"]}
        facts["_overrides"] = {key: key == "send.thermal" for key in rows if key.startswith("send.")}
        facts["zone.chill"] = "skip"
        facts["pacer.covered_cull"] = True
        self.write("settings.json", facts)
        values = self.command("facts", "saving")["values"]
        self.assertIs(values["send.thermal"]["undo_value"], False)
        self.assertEqual(values["send.thermal"]["source"], "local")
        self.assertTrue(values["send.keep.gaming"]["inherited_default"])
        self.assertEqual(values["pacer.covered_cull"]["unset_label"], "Reset to Off")
        self.assertEqual(values["zone.chill"]["undo_value"], "skip")
        self.assertEqual(self.command("choices", "saving", "zone.chill")["current"], "skip")
        self.assertCountEqual(self.command("defaults", "saving")["changed"],
                              ["send.thermal", "pacer.covered_cull", "zone.chill"])
        self.assertEqual(self.calls()[-4:], [["send", "settings"], ["send", "unset", "thermal.enabled"],
                                             ["zone", "behavior", "chill", "half"],
                                             ["border", "set", "covered_cull", "false"]])
        for missing in ("_overrides", "zone.chill"):
            self.write("settings.json", {k: v for k, v in facts.items() if k != missing})
            previous = len(self.calls())
            self.command("defaults", "saving", ok=False)
            self.assertEqual(self.calls()[previous:], [["send", "settings"]])

    def test_plasma_resets_only_one_setting_and_restores_the_previous_look(self):
        self.write("data/hyprbro/customize/fluid.json", json.loads((ROOT / "fluid/customize/fluid.json").read_text()))
        self.write("state/hyprbro/deck.json", {"name": "business", "plasma": {"enabled": False}})
        base = {"brush": 0.3, "brightness": 87, "swirl": 8, "linger": 8.3}
        knobs = {"brush": 0.3, "brightness": 150}
        self.write("plasma.json", {**base, **knobs, "look": "silk", "_base": base, "_knobs": knobs})
        page = next(p for p in self.command("model", "--structure")["pages"] if p["id"] == "fluid")
        opts = [opt for section in page["sections"] for opt in section["options"]]
        self.assertEqual(len(opts), 7)
        for opt in opts:
            self.assertTrue(opt["can_unset"])
            self.assertEqual(opt["scope"], "deck" if opt["key"] in ("enabled", "palette") else "machine")
        values = self.command("facts", "fluid")["values"]
        self.assertTrue(values["brush"]["changed_from_default"])  # explicitly equal to Silk
        self.assertFalse(values["swirl"]["changed_from_default"])
        self.assertEqual(values["brightness"]["current"], 150)
        self.assertIn("87", values["brightness"]["unset_label"])
        self.assertIn("Silk", values["brightness"]["unset_label"])
        enabled = next(opt for opt in opts if opt["key"] == "enabled")
        self.assertFalse(enabled["current"])
        self.assertTrue(enabled["inherited_default"])
        self.command("unset", "fluid", "brush")
        self.command("unset", "fluid", "enabled")
        self.command("unset", "fluid", "look")
        self.command("set", "fluid", "look", json.dumps(values["look"]["undo_value"]))
        self.command("set", "fluid", "look", '{"look":"fake","knobs":{}}', ok=False)
        self.assertEqual(self.calls(), [["fluid", "get", "--json"], ["plasma", "unset", "brush"],
            ["deck", "unset", "plasma.enabled"], ["plasma", "unset", "look"],
            ["plasma", "set", "look", "silk", "--knobs", json.dumps(knobs)]])

    def test_owner_argv_and_defaults(self):
        value = "{json}; literal"
        self.command("set", "test", "mytext", '"ééé"', ok=False)
        self.command("set", "test", "switch.flag", json.dumps(value))
        self.command("unset", "test", "switch.flag")
        self.assertEqual(self.command("defaults", "test")["changed"], ["switch.flag"])
        self.command("action", "test", "play")
        self.command("unset", "test", "play", ok=False)
        self.command("import", "test", "/test/file one", "/test/file two")
        self.assertEqual(self.calls(), [
            ["set", "switch.flag", json.dumps(value), value], ["unset", "switch.flag"],
            ["unset", "switch.flag"], ["action"], ["drop", "--", "/test/file one", "/test/file two"],
        ])

    def test_a_page_reset_reaches_what_only_the_owner_reports(self):
        self.env["STUDIO_BRO"] = str(ROOT / "bin/bro")
        self.write("data/hyprbro/customize/workspaces.json", json.loads(
            (ROOT / "core/customize/workspaces.json").read_text()))
        count = lambda: self.command("facts", "workspaces")["values"]["count"]["current"]
        before = count()
        self.command("set", "workspaces", "count", "7")
        self.assertEqual(count(), 7)
        self.assertEqual(self.command("defaults", "workspaces")["changed"], ["count"])
        self.assertEqual(count(), before)
        # Customize's button runs the same reset through the command.
        self.assertIn('{ "bro", "studio", "defaults", pg.id }',
                      (ROOT / "topshelf/plugin/panel_customize.luau").read_text())
        self.command("set", "workspaces", "count", "7")
        subprocess.run([ROOT / "studio/bin/bro-studio", "defaults", "workspaces"], env=self.env, check=True, timeout=20)
        self.assertEqual(count(), before)

    def test_resetting_the_screensaver_page_resets_the_saver(self):
        page = json.loads((ROOT / "zone/customize/zone.json").read_text())
        self.assertNotIn("reset", page)  # `bro zone reset` is the timings alone

    def test_text_can_store_empty_as_a_distinct_override(self):
        self.page["sections"][0]["options"].append({"key": "exclude", "type": "text", "empty_is_value": True})
        self.write(self.page_file, self.page)
        self.command("set", "test", "exclude", '""')
        self.command("unset", "test", "exclude")
        self.command("set", "test", "mytext", '""')
        self.assertEqual(self.calls(), [["set", "exclude", '""', ""], ["unset", "exclude"], ["unset", "mytext"]])

    def test_live_facts_and_confirmation(self):
        self.page["store"]["get"] = self.argv("facts")
        section = self.page["sections"][0]
        section["collapsed"] = True
        section["options"][0]["confirm"] = "Change this setting?"
        section["options"] += [
            {"key": "release.version", "type": "readonly"},
            {"key": "check", "type": "action", "argv": self.argv("check-now")},
            {"key": "undo", "type": "action", "argv": ["bro", "update", "undo", "--confirm"]},
        ]
        self.write(self.page_file, self.page)
        page = next(page for page in self.command("model", "--structure")["pages"] if page["id"] == "test")
        facts = self.command("facts", "test")["values"]
        self.assertEqual(self.calls(), [["facts"]])
        self.assertTrue(page["sections"][0]["collapsed"])
        opts = {opt["key"]: opt for opt in page["sections"][0]["options"]}
        self.assertTrue(facts["switch.flag"]["current"])
        self.assertEqual(facts["release.version"]["current"], "BrOS test")
        self.assertFalse(opts["release.version"]["can_set"])
        self.assertFalse(opts["release.version"]["can_unset"])
        self.command("set", "test", "release.version", '"wrong"', ok=False)
        self.command("set", "test", "switch.flag", "false", ok=False)
        # A test session never starts it. bro update undo asks the question itself.
        self.assertIn("sandbox", self.command("action", "test", "undo", ok=False)["error"])
        self.assertEqual(self.calls(), [["facts"]])
        self.command("set", "test", "switch.flag", "false", "--confirmed")
        self.assertIn("Update available", self.command("action", "test", "check")["output"])
        self.assertEqual(self.calls(), [["facts"], ["set", "switch.flag", "false", "false"], ["check-now"]])

    def test_structure_does_not_wait_for_owner_facts(self):
        self.page["store"]["get"] = self.argv("broken")
        self.write(self.page_file, self.page)
        page = next(p for p in self.command("model", "--structure")["pages"] if p["id"] == "test")
        self.assertEqual(self.calls(), [])
        self.assertEqual(page["fact_error"], "")
        reply = self.command("facts", "test")
        self.assertEqual(reply["values"], {})
        self.assertIn("owner rejected", reply["fact_error"])
        self.assertEqual(self.calls(), [["broken"]])

    def test_an_action_page_asks_its_owner_what_is_true_now(self):
        self.page["action_page"] = {"sign": "bell", "color": "#bd94ff", "cards": ["play", "future"],
                                    "state": self.argv("page-state")}
        self.page["window"] = "toggles"
        self.page["sections"][0]["options"][3]["window"] = "studio"
        self.write(self.page_file, self.page)
        page = next(p for p in self.command("model", "--structure", "--window", "toggles")["pages"] if p["id"] == "test")
        self.assertEqual(page["action_page"]["cards"], ["play"])
        self.assertTrue(page["reads"])
        self.assertEqual(self.calls(), [], "the page asks after it is drawn")
        said = {"title": "Quiet until 9:30 PM", "detail": "Pop-ups wait.", "lamps": [1, 7], "hide": ["play", "gone"],
                "off": {"play": "Nothing to play.", "gone": "x"}, "until": 1700000000}
        self.write("said.json", {"page": said})
        self.assertEqual(self.command("facts", "test")["state"],
                         {**said, "warn": False, "lamps": [1, 1], "hide": ["play"], "off": {"play": "Nothing to play."}})
        for bad in ({}, [], {"page": {"title": " "}}, {"page": "ready"}):
            self.write("said.json", bad)
            self.assertIsNone(self.command("facts", "test")["state"], bad)
        self.page["action_page"]["state"] = self.argv("broken")
        self.write(self.page_file, self.page)
        self.assertIsNone(self.command("facts", "test")["state"])

    def test_a_page_with_its_own_build_gets_the_whole_answer(self):
        self.page["own_page"] = {"build": "energy", "state": self.argv("page-state")}
        self.write(self.page_file, self.page)
        said = {"title": "Plugged in", "effects": [{"key": "drip", "at": {}}], "pinned": False}
        self.write("said.json", {"page": said})
        self.assertEqual(self.command("facts", "test")["state"], said)
        self.write("said.json", {"page": {"effects": []}})
        self.assertIsNone(self.command("facts", "test")["state"])

    def test_validated_typed_text(self):
        self.page["sections"][0]["options"] += [
            {"key": "colors", "type": "text", "format": "color-list", "max_items": 2},
            {"key": "tuning", "type": "text", "format": "json-object"},
            {"key": "identifier", "type": "text", "pattern": "[a-z]+"},
        ]
        self.write(self.page_file, self.page)
        self.command("set", "test", "colors", '["red"]', ok=False)
        self.command("set", "test", "tuning", '[]', ok=False)
        self.command("set", "test", "identifier", '"invalid7"', ok=False)
        self.assertEqual(self.calls(), [])
        self.command("set", "test", "colors", '["#12345678","#aabbcc"]')
        self.command("set", "test", "tuning", '{"intensity":0.5}')
        self.assertEqual([json.loads(args[2]) for args in self.calls()],
                         [["#12345678", "#aabbcc"], {"intensity": 0.5}])

    def test_dynamic_provider(self):
        result = self.command("choices", "test", "dynamic")
        self.assertEqual(result["current"], "answer")
        self.assertEqual(result["source"], "now")
        self.assertTrue(result["changed_from_default"])
        self.assertEqual(result["choices"], [{"value": "answer", "label": "Answer", "pick": True, "opt_in": True}])
        for owner, message in (("broken", "owner rejected this choice"), ("malformed", "invalid JSON")):
            self.choices["choices_from"]["argv"] = self.argv(owner)
            self.write(self.page_file, self.page)
            self.assertIn(message, self.command("choices", "test", "dynamic", ok=False)["error"])

    def test_declarative_live_argv_prefix(self):
        owner = str(self.home / "owner.py")
        self.page["live_preview"] = [sys.executable, "-IS", owner, "live-fixture", "fixed argument"]
        self.write(self.page_file, self.page)
        session = "studio-124-567"
        reply = self.command("live", "test", session, "mytext", '"a b"', "--replay")
        self.assertEqual(reply["image"], owner)
        self.command("live-close", "test", session)
        self.assertEqual(self.calls(), [
            ["live-fixture", "fixed argument", session, "mytext", '"a b"', "--replay"],
            ["live-fixture", "fixed argument", session, "--close"],
        ])

    def test_the_pet_page_reaches_the_pet(self):
        """`bro bruddy` is the guide now. The pet's page may still say it, and must never act on the guide."""
        self.write("data/hyprbro/customize/bruddy.json", json.loads((ROOT / "bruddy/customize/bruddy.json").read_text()))
        self.command("set", "bruddy", "height", '"64"')
        self.command("set", "bruddy", "interactivity", '"edges"')
        self.command("set", "bruddy", "screen_awareness", "false")
        self.command("unset", "bruddy", "screen_awareness")
        self.command("set", "bruddy", "bubble_style", '"glass-cartridge"')
        self.command("set", "bruddy", "speaker_name", "false")
        self.command("unset", "bruddy", "bubble_style")
        self.command("action", "bruddy", "hide")
        calls = self.calls()
        self.assertIn(["desktop-pet", "set", "height", "64"], calls)
        self.assertIn(["desktop-pet", "set", "interactivity", "edges"], calls)
        self.assertIn(["desktop-pet", "set", "screen_awareness", "false"], calls)
        self.assertIn(["desktop-pet", "unset", "screen_awareness"], calls)
        self.assertIn(["desktop-pet", "set", "bubble_style", "glass-cartridge"], calls)
        self.assertIn(["desktop-pet", "set", "speaker_name", "false"], calls)
        self.assertIn(["desktop-pet", "unset", "bubble_style"], calls)
        self.assertIn(["desktop-pet", "hide"], calls)
        self.assertFalse([call for call in calls if call[0] == "bruddy"])

    def test_saved_pet_choices_open_the_pet_page(self):
        self.write("config/hyprbro/bruddy.json", {"enabled": "on", "height": 80, "talk": "chatty"})
        values = self.structured("bruddy", "bruddy")
        self.assertEqual([values[key]["current"] for key in ("enabled", "height", "talk")], ["on", 80, "chatty"])
        self.assertEqual({values[key]["source"] for key in ("enabled", "height", "talk")}, {"local"})
        self.assertEqual(values["head"]["source"], "default")

    def test_candidate_cache_follows_release_and_rollback(self):
        current = self.home / "current"
        self.env["HYPRBRO_ROOT"] = str(current)
        opt = {"key": "amount", "type": "number", "min": 0, "max": 1,
               "preview": {"argv": ["cp", "{root}/{value}.png", "{output}"]}}
        self.page["sections"][0]["options"].append(opt)
        self.write(self.page_file, self.page)
        for name, image in (("old", "boombox/customize/off.png"), ("new", "drip/assets/window-web.png")):
            release = self.home / name
            release.mkdir()
            (release / "welcome").symlink_to(ROOT / "welcome")
            (release / "1.png").symlink_to(ROOT / image)

        cached = []
        for name in ("old", "new", "old"):
            current.unlink(missing_ok=True)
            current.symlink_to(self.home / name)
            image = Path(self.command("candidate", "test", "amount", "1")["image"])
            self.assertEqual(image.read_bytes(), (current / "1.png").read_bytes())
            cached.append(image)
        self.assertEqual(cached[0], cached[2])
        self.assertNotEqual(cached[0], cached[1])

    def test_plasma_cache_tracks_settings_under_the_preview(self):
        page = json.loads((ROOT / "fluid/customize/fluid.json").read_text())
        opt = next(o for s in page["sections"] for o in s["options"] if o["key"] == "swirl")
        (self.home / "50.png").symlink_to(ROOT / "boombox/customize/off.png")
        opt["preview"]["argv"] = ["cp", str(self.home / "{value}.png"), "{output}"]
        self.write("data/hyprbro/customize/fluid.json", page)

        def sample():
            return self.command("candidate", "fluid", "swirl", "50")["image"]

        initial = sample()
        previous = initial
        for name in ("config", "config.look", "config.effect", "config.level"):
            self.write(f"config/cursor-fluid/{name}", name)
            current = sample()
            self.assertNotEqual(current, previous)
            self.assertEqual(sample(), current)
            previous = current
        for name in ("config", "config.look", "config.effect", "config.level"):
            (self.home / "config/cursor-fluid" / name).unlink()
        self.assertEqual(sample(), initial)

    def test_owner_preview_decisions(self):
        self.assertTrue(self.command("preview-status", "test")["preview_active"])
        self.command("keep", "test", "dynamic", '"answer"')
        self.command("revert", "test", "dynamic")
        self.assertEqual(self.calls(), [["status"], ["keep", "dynamic", '"answer"'], ["revert", "dynamic", "null"]])
        self.page.pop("after_try")
        self.write(self.page_file, self.page)
        self.assertFalse(self.command("preview-status", "test")["preview_active"])
        self.command("keep", "test", "dynamic", '"answer"', ok=False)
        self.command("revert", "test", "dynamic", ok=False)
        self.assertEqual(len(self.calls()), 3)

    def test_offscreen_lock_frame_cache(self):
        self.page["id"] = "bouncer"
        self.page["sections"][0]["options"] += [
            {"key": "background", "type": "choice", "choices": [{"value": "wallpaper"}]},
            {"key": "ambient", "type": "choice"},
        ]
        self.write(self.page_file, self.page)
        model_page = next(page for page in self.command("model", "--structure")["pages"] if page["id"] == "bouncer")
        opts = {opt["key"]: opt for opt in model_page["sections"][0]["options"]}
        self.assertTrue(opts["background"]["can_render"])
        self.assertNotIn("can_render", opts["background"]["choices"][0])
        self.assertTrue(opts["ambient"]["can_render"])
        first = self.command("render", "bouncer", "background", '"plasma"')
        self.assertEqual(Path(first["image"]).read_bytes(), (ROOT / "boombox/customize/off.png").read_bytes())
        self.assertEqual(self.command("render", "bouncer", "background", '"plasma"'), first)
        self.assertEqual(len(self.calls()), 1)
        call = self.calls()[0]
        self.assertEqual(call[:3], ["lock", "preview", "--shot"])
        self.assertEqual(call[4:], ["--size", "960x540", "--preview-state", "idle", "--background", "plasma"])
        self.command("render", "bouncer", "background", '"wallpaper"')
        self.assertEqual(len(self.calls()), 2)
        self.command("render", "bouncer", "background", '"broken"', ok=False)

    def test_pack_preview_is_explicit_and_off_is_silent(self):
        self.page["id"] = "boombox"
        self.page["sections"][0]["options"] = [
            {"key": "pack", "type": "choice", "default": "off",
             "try": ["bro", "boombox", "preview", "pack", "{value}"],
             "choices": [{"value": v, "label": v} for v in ("jazz", "off")]}]
        self.write(self.page_file, self.page)
        pages = self.command("model", "--structure")["pages"]
        page = next(p for p in pages if p["id"] == "boombox")
        self.assertTrue(page["sections"][0]["options"][0]["can_audition"])
        self.assertTrue(self.command("sound", "boombox", "pack", '"jazz"')["playable"])
        self.assertIn("silent_reason", self.command("sound", "boombox", "pack", '"off"'))
        self.command("audition", "boombox", "pack", '"off"', ok=False)
        self.assertEqual(self.calls(), [])
        self.command("audition", "boombox", "pack", '"jazz"')
        self.assertEqual(self.calls(), [["boombox", "preview", "pack", "jazz"]])
        (self.home / "config/hyprbro/boombox.toml").write_text('volume = 0\n')
        self.assertIn("silent_reason", self.command("sound", "boombox", "pack", '"jazz"'))

    def test_event_waveform_and_audition(self):
        self.page["id"] = "boombox"
        self.page["sections"][0]["options"].append({"key": "lock", "type": "toggle"})
        self.write(self.page_file, self.page)
        result = self.command("sound", "boombox", "lock")
        self.assertGreater(result["duration_ms"], 0)
        self.assertIn("<path", Path(result["image"]).read_text())
        self.assertEqual(self.calls(), [])
        self.command("audition", "boombox", "lock")
        self.assertEqual(self.calls(), [["boombox", "try", "lock"]])

    def test_switched_off_event_still_auditions(self):
        self.page["id"] = "boombox"
        self.page["sections"][0]["options"].append({"key": "lock", "type": "toggle"})
        self.write(self.page_file, self.page)
        cfg = self.home / "config/hyprbro/boombox.toml"
        for pack in ("glass", "off"):
            config = f'pack = "{pack}"\nvolume = 20\n[events]\nlock = "off"\n'
            cfg.write_text(config)
            sample = self.command("sound", "boombox", "lock", "false")
            self.assertTrue(sample["playable"])
            self.assertTrue(Path(sample["image"]).is_file())
            self.command("audition", "boombox", "lock", "false")
            self.assertEqual(cfg.read_text(), config)
        cfg.write_text(config.replace("volume = 20", "volume = 0"))
        self.assertEqual(self.command("sound", "boombox", "lock", "false")["silent_reason"],
                         "Boombox volume is zero.")
        self.command("audition", "boombox", "lock", "false", ok=False)
        self.assertEqual(self.calls(), [["boombox", "try", "lock"]] * 2)

    def test_sound_controls_only_audition_owner_supported_values(self):
        self.page["id"] = "boombox"
        self.page["sections"][0]["options"].extend([
            {"key": "login", "type": "toggle"}, {"key": "volume", "type": "slider"},
            {"key": "custom-login", "type": "text"}, {"key": "import-directory", "type": "text"}])
        self.write(self.page_file, self.page)
        clip = str(ROOT / "boombox/packs/glass/login.wav")
        (self.home / "config/hyprbro/boombox.toml").write_text(
            'pack = "glass"\nvolume = 20\n[custom]\nlogin = ' + json.dumps(clip))
        for key, candidate in (("volume", 25), ("volume", True),
                               ("custom-login", "/no/such/file"), ("import-directory", "")):
            self.command("audition", "boombox", key, json.dumps(candidate), ok=False)
        self.assertEqual(self.calls(), [])
        for key, candidate in (("volume", 20), ("login", True), ("custom-login", clip)):
            self.command("audition", "boombox", key, json.dumps(candidate))
        self.assertEqual(self.calls(), [["boombox", "try", "volume-tick"], ["boombox", "try", "login"],
                                       ["boombox", "preview", "sound-login", "custom"]])

    def test_owner_draft_audition_preserves_path_and_gain(self):
        self.page["id"] = "boombox"
        self.page["sections"][0]["options"].extend([
            {"key": "volume", "type": "slider", "try": ["bro", "boombox", "preview", "volume", "{value}"]},
            {"key": "custom-login", "type": "text",
             "try": ["bro", "boombox", "preview", "custom-login", "--", "{value}"]}])
        self.write(self.page_file, self.page)
        clip = self.home / "Chime été.wav"
        clip.write_bytes((ROOT / "boombox/packs/glass/login.wav").read_bytes())
        self.command("audition", "boombox", "volume", "35")
        self.command("audition", "boombox", "custom-login", json.dumps(str(clip)))
        self.command("audition", "boombox", "volume", "0", ok=False)
        self.assertEqual(self.calls(), [["boombox", "preview", "volume", "35"],
                                       ["boombox", "preview", "custom-login", "--", str(clip)]])

    def test_event_stage_tracks_named_custom_and_muted_sources(self):
        self.page["id"] = "boombox"
        self.page["sections"][0]["options"].append({"key": "login", "type": "toggle"})
        self.write(self.page_file, self.page)
        cfg = self.home / "config/hyprbro/boombox.toml"
        custom = str(ROOT / "boombox/packs/skate/login.wav")
        def preview(extra="", volume=20):
            cfg.write_text(f'pack = "glass"\nvolume = {volume}\n' + extra)
            return self.command("sound", "boombox", "login", "true")

        glass = preview()["image"]
        named = preview('login_chime = "jazz"')["image"]
        actual = preview('[sounds]\nlogin = "custom"\n[custom]\nlogin = ' + json.dumps(custom))["image"]
        self.assertEqual(len({glass, named, actual}), 3)
        self.assertEqual(preview('[sounds]\nlogin = "custom"')["silent_reason"], "Your own sound for login is missing.")
        self.assertEqual(preview(volume=0)["silent_reason"], "Boombox volume is zero.")

    def test_pack_default_explains_absent_cues(self):
        self.page["id"] = "boombox"
        config = self.home / "config/hyprbro"
        pack = config / "boombox-packs/lock-only"
        pack.mkdir(parents=True)
        (pack / "pack.toml").write_text('name = "lock-only"\n')
        (pack / "lock.wav").write_bytes((ROOT / "boombox/packs/glass/lock.wav").read_bytes())
        (config / "boombox.toml").write_text('pack = "lock-only"\n')
        for key, event in (("welcome_chime", "welcome"), ("sound-login", "login"), ("sound-lock", "lock")):
            self.page["sections"][0]["options"].append({"key": key, "type": "choice"})
            self.write(self.page_file, self.page)
            result = self.command("sound", "boombox", key, '"pack"')
            if event == "lock":
                self.assertTrue(Path(result["image"]).is_file())
            else:
                self.assertEqual(result["silent_reason"], f"The current pack has no {event} sound.")
                self.assertNotIn("image", result)
        self.assertEqual(self.calls(), [])

    def test_named_sound_uses_owner_preview_command(self):
        self.page["id"] = "boombox"
        self.page["sections"][0]["options"].append({
            "key": "welcome_chime", "type": "choice", "default": "pack",
            "try": ["bro", "boombox", "preview", "{key}", "{value}"],
        })
        self.write(self.page_file, self.page)
        cue = self.command("sound", "boombox", "welcome_chime", '"strings"')
        self.assertGreater(cue["duration_ms"], 0)
        self.command("audition", "boombox", "welcome_chime", '"strings"')
        self.assertEqual(self.calls(), [["boombox", "preview", "welcome_chime", "strings"]])

    def test_foreground_preview_ends_if_ui_is_killed(self):
        self.check_ends_with_ui("try", "test", "dynamic", '"answer"')

    def test_audio_player_ends_if_ui_is_killed(self):
        self.page["id"] = "boombox"
        self.page["sections"][0]["options"].extend([
            {"key": "login", "type": "toggle"},
            {"key": "pack", "type": "choice", "try": ["bro", "boombox", "preview", "pack", "{value}"]},
            {"key": "volume", "type": "slider", "try": ["bro", "boombox", "preview", "volume", "{value}"]},
        ])
        self.write(self.page_file, self.page)
        (self.home / "simulate-player").touch()
        for key, value in (("login", True), ("pack", "glass"), ("volume", 35)):
            with self.subTest(key=key):
                self.check_ends_with_ui("audition", "boombox", key, json.dumps(value))

    def check_ends_with_ui(self, *request):
        args = [*MODEL, *request]
        parent = subprocess.Popen([sys.executable, "-c", "import subprocess, sys; subprocess.run(sys.argv[1:])", *args],
                                  env=self.env, stdout=subprocess.DEVNULL)
        demo_file = self.home / "demo-pid"
        self.addCleanup(demo_file.unlink, missing_ok=True)
        try:
            deadline = time.monotonic() + 30
            while not demo_file.exists() and time.monotonic() < deadline:
                time.sleep(.02)
            self.assertTrue(demo_file.is_file(), "preview failed to start")
            # Watch this exact child before killing the UI. Looking it up again
            # by PID can race its exit (or observe a replacement process).
            child = os.pidfd_open(int(demo_file.read_text()))
            self.addCleanup(os.close, child)
            exits = select.poll()
            exits.register(child, select.POLLIN)
            self.assertFalse(exits.poll(0), "preview ended before the UI closed")
        finally:
            parent.kill()
            parent.wait(timeout=5)
        events = exits.poll(3000)
        self.assertTrue(any(fd == child and flags & select.POLLIN for fd, flags in events),
                        "preview child survived the UI")
        demo_file.unlink()


if __name__ == "__main__":
    unittest.main()
