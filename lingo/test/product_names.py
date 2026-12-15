"""Check display names and the stable commands they resolve to, without running sentences."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
from pathlib import Path
import runpy
import sys
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / name / "lib") for name in ("lingo", "welcome", "walkthrough")]
from lingo import catalog, complete, grammar, settings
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
    resolves(name, "bruddy")
    for value in ("on", "off"):
        resolves(f"turn {name} {value}", f"bruddy set enabled {value}")
        resolves(f"turn {value} {name}", f"bruddy set enabled {value}")
    resolves(f"bring {name} back", "bruddy return")
    resolves(f"bring back {name}", "bruddy return")
    resolves(f"pick up {name}", "bruddy pick")
    assert products.pet_args([*name.split(), "get", "height"]) == ["bruddy", "get", "height"]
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
assert cat.command("bruddy set")["path"] == "bruddy set"
resolves("turn off lil bro", "welcome set guide plain")
resolves("bring back lil bro", "welcome set guide lilbro")
assert cli.build_parser().parse_args(["--guide", "lilbro"]).guide == "lilbro"
assert cli.build_parser().parse_args(["--guide", "plain"]).guide == "plain"
assert guide in model.resolve_chapter("hello", state.fresh())["lilbro"]
assert not model.resolve_chapter("hello", dict(state.fresh(), guide="plain"))["lilbro"]
assert guide in chapters.build("files", {})["chapter"]["kicker"]
with patch.object(chapters.factsmod, "collect", return_value={}):
    assert guide.upper() in text.render(["files"], color=False)
assert products.command("bro set sound 'bruddy moves' off") == f"bro set sound {pet.lower()} moves off"
assert grammar.display_run("bruddy set idle_moments {bruddy_toggle}") == f"bro set {pet.lower()} idle moments <on or off>"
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
    swapped = changes(ROOT, dict(products.NAMES, tutorial_guide=pet, desktop_pet=guide))
    assert json.loads(swapped[ROOT / "bruddy/component.json"])["title"] == guide
    assert pet in swapped[ROOT / "welcome/data/chapters.json"]
    renamed = changes(ROOT, dict(products.NAMES, tutorial_guide="Coach Fern", desktop_pet="Pip"))
    assert "Coach Fern" in renamed[ROOT / "welcome/data/chapters.json"]
    assert '"value": "lilbro"' in renamed[ROOT / "welcome/data/chapters.json"]
    assert json.loads(renamed[ROOT / "bruddy/component.json"])["name"] == "bruddy"
    assert json.loads(renamed[ROOT / "bruddy/customize/bruddy.json"])["title"] == "Pip"
