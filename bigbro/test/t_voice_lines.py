"""tools/testguard run python3 -IB bigbro/test/t_voice_lines.py"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import difflib
import itertools
import json
import pathlib
import re

BANK = json.loads((pathlib.Path(__file__).parents[1] / "voice/lines.json").read_text(encoding="utf-8"))
LINES, FACTS = BANK["lines"], BANK["facts"]
WHEN = {"heard": {"command", "question", "worried", "neutral"}, "waking": {"cold-start"},
        "working": {"8s", "20s", "40s", "70s"}, "got-it": {"answer"}, "stuck": {"stuck"}, "done": {"done"}}
# What a kind claims just by playing. Every line of that kind must ask for it.
CLAIMS = {"heard": "turn-over", "waking": "loading", "working": "thinking", "got-it": "answer",
          "stuck": "failed:", "done": "done:", "checking": "check:"}


def spoken(line):
    return re.sub(r"[^a-z0-9 ]", "", line["words"].lower().replace("-", " ")).split()


for line in LINES:
    assert line.keys() == {"id", "words", "kind", "mood", "when", "needs"}, line
    kind, when, needs = line["kind"], line["when"], line["needs"]
    assert line["mood"] in BANK["moods"], line
    assert "check:" + when in needs if kind == "checking" else when in WHEN[kind], line
    assert any(need == CLAIMS[kind] or CLAIMS[kind].endswith(":") and need.startswith(CLAIMS[kind])
               for need in needs), line
    assert set(needs) <= FACTS.keys(), line
    assert when != "worried" or line["mood"] == "calm", line
    assert re.fullmatch(r"[A-Z][A-Za-z ,.?’-]*[.?]", line["words"]), line
    assert len(spoken(line)) <= 6, line  # he mumbles long lines
assert len({line["id"] for line in LINES}) == len(LINES), "an id is used twice"
assert {need for line in LINES for need in line["needs"]} == FACTS.keys(), "a fact has no line"
for a, b in itertools.combinations(LINES, 2):
    ratio = difflib.SequenceMatcher(None, spoken(a), spoken(b), autojunk=False).ratio()
    assert ratio < .8, f"too alike: {a['id']} and {b['id']}: {a['words']} / {b['words']}"
print(f"{len(LINES)} lines, {len(FACTS)} facts: ok")

# People only ever meet Big Bro. The voice's own name stays in the credits its license requires.
TOP = pathlib.Path(__file__).resolve().parents[2]
VOICE = "Je" "an"
named = [str(path.relative_to(TOP)) for folder in ("bigbro", "studio", "core", "lingo", "welcome", "walkthrough", "session")
         for path in (TOP / folder).rglob("*")
         if path.is_file() and (path.suffix in {".py", ".qml", ".json", ".toml", ".md", ".js"} or path.parent.name in {"bin", "hooks"})
         and path != TOP / "bigbro/voice/CREDITS.md" and re.search(rf"\b{VOICE}\b", path.read_text(errors="ignore"))]
assert not named, f"call him Big Bro, not {VOICE}: {named}"
