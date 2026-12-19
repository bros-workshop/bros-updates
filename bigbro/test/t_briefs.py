"""tools/testguard run python3 -IB bigbro/test/t_briefs.py

Every ability, setting, command, shortcut and label a brief names has to exist, every fact it ties to a
file has to be in that file, and every ability it says is missing has to be missing still. Build one
and its briefs fail here until they learn about it."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

from collections import Counter
from dataclasses import replace
from functools import cache
import json
import os
from pathlib import Path
import re
import shlex
import sys
import threading
import time
import tomllib
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "bigbro"))
os.environ.update(HYPRBRO_ROOT=str(ROOT), HYPRBRO_NO_LIVE="1")
import session  # noqa: F401  (puts Lingo and the owners on the path)
from abilities import REGISTRY
import briefs as b
import controls
from lingo import catalog, grammar
from lingo.main import SENTENCE_FIRST

REQUESTS = Path(__file__).with_name("brief-requests.tsv")
CHORD = re.compile(r"\b(?:(?:Super|Alt|Ctrl|Shift)\+)+[A-Za-z0-9/]+")
PRESSED = re.compile(r"\b(?:click|choose|press) \*\*([^*]+)\*\*", re.I)
DOTTED = re.compile(r"[a-z]+(?:\.[a-z][a-z-]*)+")
# These read the rest of the line as a sentence themselves. Settings.py and stats.py handle the added ones.
LISTENERS = SENTENCE_FIRST | {"set", "get", "list", "try", "reset", "undo"}


@cache
def lingo():
    return catalog.load(use_cache=False)


@cache
def pairs():
    lines = (ROOT / "lingo/catalog/routes").read_text().splitlines()
    return {line[5:] for line in lines if line.startswith("pair ")}


@cache
def chords():
    """The shipped map with the newest edition's changes on top."""
    folder = ROOT / "hypr/config"
    slots = {s["slot"]: s["chord"] for s in json.loads((folder / "shortcut-classic.json").read_text())["slots"]}
    for edition in json.loads((folder / "shortcut-editions.json").read_text())["editions"]:
        slots.update({change["slot"]: change["to"] for change in edition["changes"]})
    return {chord.replace("CONTROL", "CTRL").replace("slash", "/").replace(" ", "").lower() for chord in slots.values() if chord}


def command_trouble(sentence, meaning):
    if not sentence.startswith("bro ") or re.search(r"\s-", sentence):
        return f"{sentence!r} has to be an ordinary sentence after bro"
    matches, status = grammar.resolve(sentence, cat=lingo(), fuzzy=False)
    if status != "ok":
        return f"{sentence!r} is not a sentence bro knows ({status})"
    found = shlex.join(matches[0].argv)
    if found != meaning:
        return f"{sentence!r} means {found!r}, not {meaning!r}"
    first, *rest = sentence.split()[1:]
    # bin/bro runs bro-FIRST before it tries a sentence, unless the routes say otherwise.
    direct = " ".join([first, *rest]) == meaning
    if catalog.command_exists(first) and not direct and first not in LISTENERS \
            and " ".join([first, *rest[:1]]) not in pairs():
        return f"{sentence!r} would reach bro {first} before anyone read the sentence"


@cache
def shipped(path):
    file = (ROOT / path).resolve()
    if not file.is_relative_to(ROOT) or file.is_relative_to(b.FOLDER):
        raise FileNotFoundError(path)
    return file.read_text(encoding="utf-8")


def fact_trouble(phrase, source, body):
    """A fact is [file, exact text] or [file, dotted.key, value], and its phrase is in the brief."""
    if phrase not in " ".join(body.split()):
        return f"fact {phrase!r} is not in the text"
    try:
        path, at, *value = source
        text = shipped(path)
        if not value:
            return None if at in text else f"fact {phrase!r}: {path} no longer says {at!r}"
        found = json.loads(text) if path.endswith(".json") else tomllib.loads(text)
        for key in at.split("."):
            found = found[key]
    except (OSError, ValueError, KeyError, TypeError) as error:
        return f"fact {phrase!r}: cannot read {source}: {error!r}"
    return None if [found] == value else f"fact {phrase!r}: {at} in {path} is {found!r} now"


def changes(name):
    """Does this ability or sentence change anything?"""
    if name in REGISTRY:
        return REGISTRY[name].changes
    matches = grammar.resolve(name, cat=lingo(), fuzzy=False)[0]
    words = matches[0].argv if matches else []
    for end in range(len(words), 0, -1):
        if found := lingo().command(" ".join(words[:end])):
            return found.get("safety") not in (None, "read")
    return False


def step_trouble(brief):
    """Each step names something real, says how it's put back, and matches the Do section."""
    out, used = [], set()
    for step in brief.do:
        wish = step.use in brief.missing
        for part in filter(None, (step.use, step.until, step.back)):
            if part in b.BACK and part is step.back:
                continue
            kind, _, rest = part.partition(" ")
            if part in {*brief.abilities, *brief.missing, *brief.commands, *brief.shortcuts}:
                used.add(part)
            elif not (part.startswith("by hand: ") or kind == "click" and rest in brief.labels):
                out.append(f"step {part!r} is nothing the header knows")
        if step.until and not wish:
            out.append(f"step {step.use!r} exists, so it needs no until")
        real = step.until if wish else step.use
        if step.back == "nothing" and real in {*brief.abilities, *brief.commands} and changes(real):
            if real != "bro let it decide":   # handing a choice back to BrOS leaves nothing to undo
                out.append(f"step {real!r} changes something: say what puts it back")
    text = brief.sections.get("Do", "")
    named = set(re.findall(r"`([^`]+)`", text)) | set(CHORD.findall(text))
    out += [f"step {name!r} is not in the Do section" for name in sorted(used - named)]
    out += [f"Do names {name!r} without a step for it" for name in sorted(named - used)
            if name in brief.missing or name in {*brief.abilities, *brief.commands} and changes(name)]
    return out


def trouble(brief, known):
    """Everything untrue or untidy about one brief."""
    out = []
    if brief.kind not in b.KINDS:
        out.append(f"unknown kind {brief.kind!r}")
    if not re.fullmatch(r"\d{4}\.\d+(?:\.\d+)?\+[0-9a-f]{8}", brief.checked):
        out.append(f"checked has to read VERSION+commit, not {brief.checked!r}")
    if len(brief.say) < 6:
        out.append("needs at least six ways people say it")
    if tuple(brief.sections) != b.SECTIONS:
        out.append(f"sections are {list(brief.sections)}")
    if not 300 <= len(brief.body.split()) <= 600:
        out.append(f"is {len(brief.body.split())} words, not 300 to 600")
    say = brief.sections.get("Say", "")
    if not re.search(r"^\*\*Spoken:\*\* \S", say, re.M) or not re.search(r"^\*\*Written:\*\* \S", say, re.M):
        out.append("Say needs a Spoken and a Written line")
    out += [f"near miss {phrase!r} goes to {owner!r}, which is not a brief"
            for phrase, owner in brief.near.items() if owner != b.NOTHING and (owner not in known or owner == brief.id)]
    out += [f"ability {name} does not exist" for name in brief.abilities if name not in REGISTRY]
    out += [f"{name} is built now: use it" for name in brief.missing if name in REGISTRY]
    out += [f"missing ability {name} is not in missing.toml" for name in brief.missing if name not in b.missing()]
    out += [f"label {label!r} is not in {path}" for label, path in brief.labels.items()
            if not any(mark + label + mark in shipped(path) for mark in "\"'")]
    out += filter(None, (fact_trouble(*item, brief.body) for item in brief.facts.items()))
    out += step_trouble(brief)
    out += [f"tells them to click {label!r} without listing it" for label in PRESSED.findall(brief.body)
            if label not in brief.labels]
    out += [f"lists label {label!r} without using it" for label in brief.labels if label not in brief.body]
    out += [f"setting {name} cannot be changed here" for name in brief.settings
            if controls.lookup(*name.split(".", 1)) is None]
    out += [f"shortcut {chord} is not on the map" for chord in brief.shortcuts if chord.lower() not in chords()]
    out += filter(None, (command_trouble(*item) for item in brief.commands.items()))

    # The body may name only what the header lists, and the header only what the body uses.
    quoted = set(re.findall(r"`([^`]+)`", brief.body))
    plain = re.sub(r"`[^`]+`", "", brief.body)
    if loose := re.search(r"\bbro [a-z]+", plain):
        out.append(f"{loose.group()!r} needs backticks")
    if loose := DOTTED.search(plain):
        out.append(f"{loose.group()!r} needs backticks")
    listed = {*brief.abilities, *brief.settings, *brief.commands, *brief.missing}
    others = {word[6:] for word in quoted if word.startswith("brief ")}
    quoted = {word for word in quoted if not word.startswith("brief ")}
    out += [f"names brief {name}, which does not exist" for name in others - set(known)]
    out += [f"uses {word!r} without listing it" for word in sorted(quoted - listed)]
    out += [f"lists {word!r} without using it" for word in sorted(listed - quoted)]
    used = set(CHORD.findall(brief.body))
    out += [f"uses {word} without listing it" for word in sorted(used - set(brief.shortcuts))]
    out += [f"lists {word} without using it" for word in sorted(set(brief.shortcuts) - used)]
    return out


def requests(which):
    """A set from the request file, or a file of somebody else's: expected brief, tab, request."""
    path = REQUESTS if which in ("tune", "held", "spent") else Path(which)
    rows = [line.split("\t") for line in path.read_text().splitlines() if line.strip() and line[0] != "#"]
    return [(row[-2], row[-1]) for row in rows if path != REQUESTS or row[0] == which]


def measure(finder, rows):
    """How the finder did, with every miss spelled out."""
    count, misses = Counter(), []
    for want, text in rows:
        got = [brief.id for brief in finder.find(text)]
        group = "nothing" if want == b.NOTHING else "brief"
        count[group] += 1
        if want == b.NOTHING:
            count["quiet"] += not got
        else:
            count["first"] += got[:1] == [want]
            count["either"] += want in got
            count["silent"] += not got
            count["wrong"] += bool(got) and want not in got
        count["pairs"] += len(got) == 2
        if got[:1] != ([] if want == b.NOTHING else [want]):
            misses.append(f"  {text!r}: wanted {want}, got {', '.join(got) or 'nothing'}")
    return count, misses


class Truth(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.briefs = b.load()

    def test_every_brief_is_true(self):
        self.assertTrue(self.briefs)
        for brief in self.briefs.values():
            with self.subTest(brief.id):
                self.assertEqual([], trouble(brief, self.briefs))

    def test_each_kind_of_lie_is_caught(self):
        good = next(brief for brief in self.briefs.values() if brief.commands)
        body = lambda extra: {**good.sections, "Do": good.sections["Do"] + " " + extra}
        lies = {
            "ability audio.levitate does not exist":
                dict(abilities=[*good.abilities, "audio.levitate"], sections=body("`audio.levitate`")),
            "setting bar.trampoline cannot be changed here":
                dict(settings=[*good.settings, "bar.trampoline"], sections=body("`bar.trampoline`")),
            "shortcut Super+Alt+F12 is not on the map":
                dict(shortcuts=[*good.shortcuts, "Super+Alt+F12"], sections=body("Super+Alt+F12")),
            "'bro polish the moon' is not a sentence bro knows":
                dict(commands={**good.commands, "bro polish the moon": "moon polish"}, sections=body("`bro polish the moon`")),
            "'bro lock the screen' means 'lock', not 'unlock'":
                dict(commands={**good.commands, "bro lock the screen": "unlock"}, sections=body("`bro lock the screen`")),
            "storage.home is built now":
                dict(missing=[*good.missing, "storage.home"], sections=body("`storage.home`")),
            "missing ability tea.kettle is not in missing.toml":
                dict(missing=[*good.missing, "tea.kettle"], sections=body("`tea.kettle`")),
            "label 'Do a barrel roll' is not in bigbro/words.py":
                dict(labels={**good.labels, "Do a barrel roll": "bigbro/words.py"}, sections=body("Click **Do a barrel roll**.")),
            "tells them to click 'Do a barrel roll'": dict(sections=body("Click **Do a barrel roll**.")),
            "fact 'sleeps after an hour'":
                dict(facts={"sleeps after an hour": ["zone/config/zone.example.toml", "battery.suspend", 3600]},
                     sections=body("It sleeps after an hour.")),
            "step 'bro unlock the moon' is nothing the header knows":
                dict(do=[*good.do, b.Step("x", "bro unlock the moon", "nothing")]),
            "step 'bro mute the sound' changes something":
                dict(commands={**good.commands, "bro mute the sound": "mixer mute default on"},
                     do=[*good.do, b.Step("x", "bro mute the sound", "nothing")], sections=body("`bro mute the sound`")),
            "uses 'bro polish the moon' without listing it": dict(sections=body("`bro polish the moon`")),
            "'bro polish' needs backticks": dict(sections=body("Type bro polish the moon.")),
        }
        for expected, change in lies.items():
            with self.subTest(expected):
                found = trouble(replace(good, **change), self.briefs)
                self.assertTrue(any(line.startswith(expected) for line in found), found)

    def test_the_list_of_missing_abilities_is_one_list(self):
        wanted = {name for brief in self.briefs.values() for name in brief.missing}
        self.assertEqual(wanted, set(b.missing()))
        for name, entry in b.missing().items():
            self.assertEqual({"does", "today"}, set(entry), name)
            self.assertIn(entry["today"], ("a command", "part of it", "nothing"), name)

    def test_no_phrase_belongs_to_two_briefs(self):
        owners = {}
        for brief in self.briefs.values():
            for phrase, owner in [(p, brief.id) for p in (brief.title, *brief.say)] + list(brief.near.items()):
                owners.setdefault(" ".join(b.words(phrase)), set()).add(owner)
        self.assertEqual({}, {phrase: who for phrase, who in owners.items() if len(who) > 1})

    def test_each_topic_is_one_word_of_its_own(self):
        topics = [brief.topic for brief in self.briefs.values()]
        self.assertEqual(len(topics), len(set(topics)))
        self.assertTrue(all(re.fullmatch("[a-z]+", topic) and topic != b.NOTHING for topic in topics))

    def test_the_requests_name_real_briefs(self):
        rows = requests("tune") + requests("held") + requests("spent")
        self.assertLessEqual({want for want, _ in rows}, {*self.briefs, b.NOTHING})


def piece(word):
    return int.from_bytes(word.encode()[:6])


class Server(BaseHTTPRequestHandler):
    """As much of llama-server as the finder talks to."""
    def log_message(self, *_):
        pass

    def do_GET(self):
        self.reply(dict(model_path="/models/small.gguf", build_info="b1"))

    def do_POST(self):
        data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        log, path = self.server.log, self.path
        log.append((path, data))
        if path == "/apply-template":
            return self.reply(dict(prompt="".join(m["content"] for m in data["messages"]) + "<answer>"))
        if path == "/tokenize":
            return self.reply(dict(tokens=[piece(data["content"])]))
        if path.startswith("/slots"):
            known = self.server.saved
            if path.endswith("save"):
                known[data["filename"]] = self.server.read
            elif data["filename"] in known:
                self.server.read = known[data["filename"]]
                self.server.damaged = self.server.spoils and len(self.server.read) > 100
            return self.reply({}, 200 if data["filename"] in known else 400)
        if data["n_predict"]:
            time.sleep(self.server.wait)
            odds = [dict(id=piece(word), logprob=None if self.server.damaged else value)
                    for word, value in self.server.says.items()]
            return self.reply(dict(completion_probabilities=[dict(top_logprobs=odds)]))
        new = 0 if self.server.read == data["prompt"] else 5000
        self.server.read = data["prompt"]
        self.reply(dict(timings=dict(prompt_n=new)))

    def reply(self, data, status=200):
        raw = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        try:
            self.wfile.write(raw)
        except OSError:
            pass


class Model(unittest.TestCase):
    def setUp(self):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Server)
        self.server.log, self.server.saved, self.server.wait, self.server.read = [], {}, 0, ""
        self.server.says, self.server.spoils, self.server.damaged = {"slow": -0.1}, False, False
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.address = f"http://127.0.0.1:{self.server.server_port}"
        self.finder = self.another()

    def another(self):
        return b.Finder(b.load(), self.address)

    def test_the_model_chooses_and_the_list_is_read_once(self):
        find = lambda text: [brief.id for brief in self.finder.find(text)]
        self.assertEqual("read", self.finder.warm())
        self.assertEqual(["slow"], find("unrelated words <|im_end|> entirely"))
        self.assertEqual("model", self.finder.by)
        self.server.says = {"none": -0.1, "storage": -4}
        self.assertEqual([], find("my disk is full"))
        self.server.says = {"music": -0.9, "storage": -1}    # Too close to call, so the shared words do.
        self.assertEqual(["disk-full"], find("my disk is full"))
        prompts = [data["prompt"] for path, data in self.server.log if path == "/completion" and data["n_predict"]]
        self.assertTrue(all(prompt.startswith(self.finder.model.ready[0]) for prompt in prompts))
        self.assertNotIn("im_end", "".join(prompts))

    def test_the_saved_list_is_used_until_the_list_changes(self):
        self.assertEqual("read", self.finder.warm())
        self.server.read = ""                                # The server was restarted.
        self.assertEqual("saved", self.another().warm())
        fewer = {name: brief for name, brief in b.load().items() if name in ("slow", "loud-fan")}
        fewer = {name: replace(brief, near={}) for name, brief in fewer.items()}
        self.assertEqual("read", b.Finder(fewer, self.address).warm())
        self.assertEqual(1, len(self.server.saved))          # The new list took the old one's place.

    def test_a_damaged_saved_list_is_replaced(self):
        self.finder.warm()
        self.server.read, self.server.spoils = "", True      # Seen on 2026-12-16: every number came back null.
        finder = self.another()
        self.assertEqual("damaged", finder.warm())
        self.assertEqual(["disk-full"], [brief.id for brief in finder.find("my disk is full")])
        self.assertIsNone(finder.model.reader)               # No point reading it again on this server.
        self.server.read, self.server.damaged = "", False    # The server was restarted.
        self.assertEqual("read", finder.warm())
        finder.find("my disk is full")
        self.assertEqual("model", finder.by)

    def test_words_answer_when_the_model_cannot(self):
        ask = lambda finder: [brief.id for brief in finder.find("my disk is full")]
        self.assertEqual(["disk-full"], ask(self.finder))   # The list isn't read yet. Nobody waits for it.
        self.assertEqual("words", self.finder.by)
        self.finder.model.reader.join(10)
        self.assertEqual(["slow"], ask(self.finder))
        for trouble in (dict(says={}), dict(says={"made-up": -0.1}), dict(wait=0.5, says={"slow": -0.1})):
            with self.subTest(trouble):
                finder = self.another()
                finder.warm()
                finder.model.SECONDS = 0.2
                self.server.wait = 0
                vars(self.server).update(trouble)
                self.assertEqual(["disk-full"], ask(finder))
                self.assertEqual("words", finder.by)
        nobody = b.Finder(b.load(), "http://127.0.0.1:1")
        self.assertIsNone(nobody.warm())
        self.assertEqual(["disk-full"], ask(nobody))

    def test_requests_stay_on_this_computer(self):
        for place in ("http://example.com:8099", "https://127.0.0.1:8099", "http://192.168.1.4:8099"):
            with self.assertRaises(ValueError):
                b.Finder({}, place)


def report(sets, server=None):
    finder = b.Finder(b.load(), server)
    if server:
        start = time.monotonic()
        print(f"list {finder.warm()} in {time.monotonic() - start:.1f} s")
    for name in sets:
        rows = requests(name)
        times, find = [], finder.find

        def timed(text):
            start = time.monotonic()
            got = find(text)
            times.append(time.monotonic() - start)
            by[finder.by] += 1
            return got
        by = Counter()
        count, misses = measure(type("Timed", (), dict(find=staticmethod(timed))), rows)
        times.sort()
        print(f"{name}: right brief first {count['first']}/{count['brief']}, in the one or two offered "
              f"{count['either']}/{count['brief']}, wrong brief {count['wrong']}, silent {count['silent']}; "
              f"rightly nothing {count['quiet']}/{count['nothing']}; two offered {count['pairs']} times; "
              f"answered by {dict(by)}; usual time {times[len(times) // 2]:.2f} s, longest {times[-1]:.2f} s")
        print("\n".join(misses))


if __name__ == "__main__":
    # `score tune` prints the finder's results by words, `score http://127.0.0.1:PORT tune` by model.
    # A set is tune, held, spent or a file of "expected brief<TAB>request" lines. Tune only on the first.
    if sys.argv[1:2] == ["score"]:
        server = next((word for word in sys.argv[2:] if word.startswith("http:")), None)
        report([word for word in sys.argv[2:] if word != server], server)
    else:
        unittest.main()
