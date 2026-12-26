"""Check display names and the stable commands they resolve to, without running sentences."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
from pathlib import Path
import runpy
import sys
import tempfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / name / "lib") for name in ("lingo", "welcome", "walkthrough")]
from lingo import catalog, complete, grammar, setting_catalog, settings, what
from lingo.env import products
from walkthrough import chapters, text
from welcome import cli, model, state

guide = products.TUTORIAL_GUIDE
pet = products.DESKTOP_PET
cat = catalog.load(use_cache=False)


def resolves(sentence, target):
    matches, status = grammar.resolve(sentence, cat, fuzzy=False)
    assert status == "ok" and matches[0].argv == target.split(), (sentence, status, target)


for name in products.spellings(pet):
    resolves(name, "desktop-pet")
    resolves(f"make {name} chunkier", "desktop-pet set build chunkier")
    resolves(f"make {name} thinner", "desktop-pet set build thinner")
    for value in ("on", "off"):
        resolves(f"turn {name} {value}", f"desktop-pet set enabled {value}")
        resolves(f"turn {value} {name}", f"desktop-pet set enabled {value}")
    resolves(f"bring {name} back", "desktop-pet return")
    resolves(f"bring back {name}", "desktop-pet return")
    resolves(f"pick up {name}", "desktop-pet pick")
    assert products.pet_args([*name.split(), "get", "height"]) == ["desktop-pet", "get", "height"]
    if cat.get("setting:boombox.bruddy-level"):
        resolves(f"set {name} sounds to gentle", "boombox set bruddy-level gentle")
        with patch("lingo.say.run_argv", return_value=0) as dispatch:
            settings.resolve("set", [*name.split(), "sounds", "to", "gentle"])
            dispatch.assert_called_once_with(["boombox", "set", "bruddy-level", "gentle"])
for name in products.spellings(guide):
    resolves(f"tutorial with {name}", "tutorial")
    for value, saved in (("on", "lilbro"), ("off", "plain")):
        resolves(f"turn {name} {value}", f"welcome set guide {saved}")
        resolves(f"turn {value} {name}", f"welcome set guide {saved}")
    resolves(f"bring {name} back", "welcome set guide lilbro")
    resolves(f"bring back {name}", "welcome set guide lilbro")
    resolves(f"set welcome guide to {name}", "welcome set guide lilbro")
    assert cli.build_parser().parse_args(["--guide", name]).guide == "lilbro"
    with patch.object(settings, "execute") as execute:
        settings.resolve("set", ["welcome", "guide", "to", *name.split()])
        assert execute.call_args.args[2] == "lilbro"
assert cat.command("desktop-pet set")["path"] == "desktop-pet set" and not cat.command("bruddy")
resolves("turn off lil bro", "desktop-pet set enabled off")
resolves("bring back lil bro", "desktop-pet return")
# Two characters: neither name ever reaches the other one.
assert (guide, pet) == ("Bruddy", "Little Bro")
for sentence in (f"tutorial with {pet}", f"turn off {pet} in welcome", f"set welcome guide to {pet}", f"pick up {guide}"):
    assert grammar.resolve(sentence, cat, fuzzy=False)[1] != "ok", sentence
assert products.guide_value(pet) == pet
for asked, item in ((guide, "concept:lil-bro"), (pet, "component:bruddy"), ("lil bro", "component:bruddy")):
    lines, code = what.explain(cat, asked.split(), None, as_json=True)
    assert code == 0 and json.loads(lines[0])["id"] == item, (asked, item)


def setting(words):
    """The command `bro set|get|reset ...` would run, or None when it only explains."""
    verb, *rest = words.split()
    with patch.object(settings.os, "execv") as run, patch.object(settings, "repair", return_value=64), \
            patch("lingo.say.try_sentence", return_value=None):
        settings.resolve(verb, rest)
        return " ".join(run.call_args.args[1][1:]) if run.called else None


# `bro bruddy` and `bro set bruddy` mean the guide. `bro little bro` and `bro set little bro` mean the pet.
resolves(guide, "tutorial")
resolves(f"{guide} off", "welcome set guide plain")
resolves(f"{guide} settings", "list welcome guide")
resolves(f"{pet} off", "desktop-pet set enabled off")
resolves(f"{pet} settings", "desktop-pet")
for words, ran in (("set NAME off", "set guide plain"), ("set NAME to on", "set guide lilbro"), ("get NAME", "get guide"),
                   ("reset NAME", "unset guide"), ("set NAME height 72", None), ("get NAME height", None),
                   ("set NAME enabled off", None), ("set sound NAME moves off", None)):
    assert setting(words.replace("NAME", guide.lower())) == (ran and "welcome " + ran), words
for name in products.PET_SPELLINGS:
    for words, ran in (("set NAME off", "desktop-pet set enabled off"), ("set NAME height to 72", "desktop-pet set height 72"),
                       ("set NAME idle moments off", "desktop-pet set idle_moments off"),
                       ("set NAME's build to chunky", "desktop-pet set build 100"),
                       ("set NAME’s build to lean", "desktop-pet set build 0"),
                       ("get NAME height", "desktop-pet get height"),
                       ("set sound NAME moves off", "boombox set bruddy-moves off")):
        if name in products.spellings(pet) or "sound" not in words:
            assert setting(words.replace("NAME", name)) == ran, (name, words)
# The saved choices and the pet's own settings page keep their first names.
pet_rows = setting_catalog.load()["areas"]["desktop-pet"]["keys"].values()
assert {"bruddy.enabled", "bruddy.height"} <= {row["full_key"] for row in pet_rows}
assert products.page_argv(["bro", "bruddy", "set", "height", "72"]) == ["bro", "desktop-pet", "set", "height", "72"]
with tempfile.TemporaryDirectory() as folder:
    registry = Path(folder) / "names.json"
    registry.write_text(json.dumps(dict(products.NAMES, tutorial_guide=pet)))
    try:
        products.load(registry)
    except ValueError:
        pass
    else:
        raise AssertionError("two roles may not share a name")
assert cli.build_parser().parse_args(["--guide", "lilbro"]).guide == "lilbro"
assert cli.build_parser().parse_args(["--guide", "plain"]).guide == "plain"
assert guide in model.resolve_chapter("hello", state.fresh())["lilbro"]
assert not model.resolve_chapter("hello", dict(state.fresh(), guide="plain"))["lilbro"]
assert guide in chapters.build("files", {})["chapter"]["kicker"]
with patch.object(chapters.factsmod, "collect", return_value={}):
    assert guide.upper() in text.render(["files"], color=False)
assert products.command("bro set sound 'pet moves' off") == f"bro set sound {pet.lower()} moves off"
assert grammar.display_run("desktop-pet set idle_moments {bruddy_toggle}") == f"bro set {pet.lower()} idle moments <on or off>"
assert guide.lower() in {value for value, _, _ in complete.candidates(cat, ["welcome", "--guide"], "")}
assert pet.lower().split()[0] in {value for value, _, _ in complete.candidates(cat, [], "")}
assert cat.get("concept:lil-bro")["title"] == guide
assert cat.get("component:bruddy")["title"] == pet
assert json.loads((ROOT / "bruddy/component.json").read_text())["title"] == pet

# The source checkout additionally carries release-side templates and private mirrors.
generator = ROOT / "tools/product-names.py"
if generator.exists() and (ROOT / "tools/public-files").is_dir():
    changes = runpy.run_path(str(generator))["changes"]
    assert not changes(ROOT, products.NAMES)
    # A new "Noctalia" or "Quickshell" in people's words fails. Commands, comments and later wordings don't.
    program_names = runpy.run_path(str(generator))["program_names"]
    assert not program_names(ROOT), program_names(ROOT)
    with tempfile.TemporaryDirectory() as folder:
        for file, body, caught in (
            ("a.json", '{"help": "Restart Noctalia to see it."}', 1),
            ("a.toml", 'say = ["keep noctalia\'s colors"]\nsummary = "the Noctalia bar"', 1),
            ("b.toml", 'say = ["keep the bar\'s colors", "keep Noctalia\'s colors"]', 0),
            ("a.py", 'def f():\n    """Ask Noctalia."""\n    print(f"no Quickshell on {1}")  # Noctalia', 1),
            ("a.sh", '# Noctalia\ncat <<E\nNoctalia\'s bar is off\nE\nnoctalia msg status', 1),
            ("a.qml", 'import Quickshell\nText { text: Quickshell.env("HOME") } // Noctalia', 0),
            ("longboard/customize/longboard.json", '{"value": "Noctalia", "label": "Noctalia built-in"}', 1),
        ):
            path = Path(folder, file)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(body)
            assert len(program_names(Path(folder), [file])) == caught, (file, program_names(Path(folder), [file]))
    swapped = changes(ROOT, dict(products.NAMES, tutorial_guide=pet, desktop_pet=guide))
    assert json.loads(swapped[ROOT / "bruddy/component.json"])["title"] == guide
    assert pet in swapped[ROOT / "welcome/data/chapters.json"]
    renamed = changes(ROOT, dict(products.NAMES, tutorial_guide="Coach Fern", desktop_pet="Pip"))
    assert "Coach Fern" in renamed[ROOT / "welcome/data/chapters.json"]
    assert '"value": "lilbro"' in renamed[ROOT / "welcome/data/chapters.json"]
    assert json.loads(renamed[ROOT / "bruddy/component.json"])["name"] == "bruddy"
    assert json.loads(renamed[ROOT / "bruddy/customize/bruddy.json"])["title"] == "Pip"
