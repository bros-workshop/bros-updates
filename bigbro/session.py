"""Private input from the glass. Only this session can commit a current proposal."""
import copy
import json
from functools import cache
import os
from pathlib import Path
import re
import secrets
import select
import shlex
import subprocess
import sys
import threading

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / p) for p in ("bigbro", "lingo/lib", "welcome/lib", "mixer", "fit/lib", "core/lib", "reminders/lib",
                                        "longboard/lib", "send/lib", "")]

from lingo import catalog, grammar
from welcome import env
from readings import Readings
from controls import INHERIT
from preferences import Change, Preferences, natural, setting_request
import abilities
import advice
import awake
import backlight
import bar_clock
import timer_cards
import battery
import backups
import decision
import desk
import t3
import speech
import devices
import doing
import finish_update
import storage
import disks
import investigate
import jobs
import microphone
import mics
import playback
import power
import put_back
import processes
import quiet_time
import pad_answer
import recent
import recent_readings
import routines
import scene
import plans
import plugged
import screen
import screenshots
import sound
import speakers
import speech_kit
import window_words
import windows
import voice_setting
import turns
import words as w


def appearance():
    deck = env.read_json(env.deck_file()) or {}
    font = (deck.get("fit") or {}).get("font_ui") or "Inter"
    motion = os.getenv("HYPRBRO_MOTION")
    for path in (env.wstate() / "state.json", Path("/var/lib/bros-install/welcome-preferences.json")):
        if motion not in ("less", "full"):
            motion = (env.read_json(path) or {}).get("motion")
    calm = motion == "less" or (deck.get("_resolved") or {}).get("less_motion") or env.send_level() != "full-send"
    return dict(palette=env.palette(), face=re.sub(r" [0-9]+$", "", font), calm=bool(calm), words=w.UI,
                powerState=str(recent_readings.power_path()))


def size(value):
    if value < 1024:
        return f"{value} B"
    if value < 2**20:
        return f"{value / 1024:.0f} KiB"
    if value < 2**30:
        return f"{value / 2**20:.0f} MiB"
    return f"{value / 2**30:.1f} GiB"


@cache
def sentences():
    return catalog.load(use_cache=False)


@cache
def setting_examples():
    # Keep slots out. A sample value must never replace a dictated value.
    return {speech.key(phrase.example()): phrase.example() for phrase in grammar.phrases(sentences())
            if "{" not in phrase.run and all(kind == "lit" for kind, _, _ in phrase.patterns[0].toks)
            and setting_request(phrase.command({}))}


def exact_sentence(text):
    matches, status = grammar.resolve(text, cat=sentences(), fuzzy=False)
    return status == "ok" and not matches[0].guessed


def command(path, *args):
    if any(not re.fullmatch(r"[\w][\w .@()+-]{0,89}", a) for a in args):
        return ""
    # These readings have their own Lingo executables and no arguments.
    # Checking those directly avoids compiling every sentence to label a card.
    if path in {"load", "heat", "controller", "battery"} and not args:
        return "bro " + path if catalog.command_exists(path) else ""
    item = sentences().command(path)
    if item and not item.get("planned") and catalog.command_exists(path.split()[0]):
        return shlex.join(["bro", *item["path"].split(), *args])
    return ""


def choice(key):
    text, icon = w.CHOICES[key]
    return dict(id=key, text=text, icon=icon)


def answer(view):
    """Keep the short reply and the complete on-screen finding on one record."""
    title = view.get("title") or w.HELP
    route = w.ROUTE.format(**view) if view.get("source") and view.get("target") else ""
    parts = [title, route, *(view.get(key) for key in ("purpose", "body", "detail", "code", "prompt"))]
    parts.extend(w.ROUTE.format(source=row["title"], target=row["value"]) for row in view.get("checklist", []))
    parts.extend(item.get("written") or item["text"] for item in view.get("choices", []))
    return dict(view, spoken=view.get("spoken") or title, written="\n".join(filter(None, parts)))


class Session:
    def __init__(self, push=None):
        self.push = push
        self.readings = Readings()
        self.history = recent_readings.History(command)
        self.playback = playback.Playback(command)
        self.meter = microphone.Meter(command)
        self.levels = sound.Levels(command, self.meter)
        self.dictating = False
        self.clipped = False
        self.streak = set()  # abilities that started since he was last woken or answered
        self.latest = None   # who made the last change
        self.shown = None
        self.hands = None    # controllers, open only while the card they answer is up
        self.spoken_choices = {}
        self.pages = []
        self.turns = turns.Turns()
        self.preferences = Preferences(self.plan)
        self.screen = screen.Screen(command)
        self.devices = devices.Devices(command)
        self.backlight = backlight.Backlight(command, self.screen, self.devices)
        self.plans = plans.Plans(self, size)
        self.quiet = quiet_time.Quiet(command)
        self.awake = awake.Awake(command)
        self.timers = timer_cards.Timers(command)
        self.routines = routines.Routines(command, push)
        self.scene = scene.Scene(command)
        self.kit = speech_kit.SpeechKit(command)
        self.jobs = jobs.Jobs(command, self.kit)
        self.backup = backups.Backup(command, size, self.jobs)
        self.recent = recent.Recent(command, self.preferences)
        self.actions = {"jobs": self.jobs, "power": power.Power(command, self.preferences),
                        "battery": battery.Battery(command), "notices": self.quiet, "routine": self.routines, "scene": self.scene,
                        "backup": self.backup, "changes": self.recent, "readings": self.history,
                        "screenshots": screenshots.Screenshots(command, sentences),
                        "do": doing.Doing(command),  # “go to sleep” names no window
                        "plugged": plugged.Plugged(command, sentences),
                        "windows": windows.Windows(command, push), "awake": self.awake,
                        "t3": t3.Inbox(command),
                        "desk": desk.Desks(command, self.devices),
                        "speakers": speakers.Speakers(command), "mics": mics.Mics(command),
                        "process": processes.Processes(self, size), "hush": quiet_time.QuietPlace(command),
                        "backlight": self.backlight, "microphone": self.meter, "sound": self.levels,
                        "barclock": bar_clock.BarClock(command), "timer": self.timers, "kit": self.kit,
                        "words": window_words.WindowWords(command)}
        self.owners = (self.preferences, self.playback, self.screen, self.plans, *self.actions.values())
        page = os.environ.pop("HYPRBRO_BIGBRO_PAGE", "")
        self.launch = (t3.intent(os.environ.pop("HYPRBRO_BIGBRO_T3", "")) or
                       routines.launch(os.environ.pop("HYPRBRO_BIGBRO_ROUTINE", "")) or
                       scene.launch(os.environ.pop("HYPRBRO_BIGBRO_SCENE", "")) or
                       backups.launch(os.environ.pop("HYPRBRO_BIGBRO_BACKUP", "")) or
                       {"storage": ("storage.home", {}),
                        "disks": ("storage.disks", {}),
                        "brightness": ("screen.brightness", {}),
                        "desk": ("desk.status", {}),
                        "kit": ("kit.offer", {}),
                        "screenshots": ("screenshots.folder", {"capture": "all"}),
                        "windows": ("windows.find", {"app": ""}),
                        "browser": ("windows.find", {"app": "browser"})}.get(page))
        self.menus = (*self.owners, self.devices)
        self.connect_pad = pad_answer.connect
        self.selected = None
        self.taught = ""
        self.options = []
        self.labels = {}
        self.clauses = {}
        self.guided = False
        self.survey = None
        self.folders = {}
        self.check = None
        self.inspect_app = None
        self.category = None
        self.pending_item = None

    def sample(self):
        frame = self.readings.sample()
        self.history.samples.observe(frame)
        return frame

    def suggestions(self, *, here=False):
        f = self.readings.frames[-1]
        self.options = ["load"]
        if here and desk.available():
            self.options.append("desk")
        if playback.available():
            self.options.append("sound")
        if f["disk"]:
            self.options.append("space")
        elif f["temp"] is not None:
            self.options.append("heat")
        self.options = self.options[:3]
        return [choice(k) for k in self.options]

    def home(self):
        self.guided = False
        self.playback.clear()
        self.preferences.walk = self.pending_item = None
        self.selected = None
        self.taught = ""
        choices = self.suggestions()
        choices[0] = choice("slow")
        self.options[0] = "slow"
        return dict(kind="home", choices=choices)

    def folders_view(self, start=False, key=None):
        try:
            if start:
                self.survey = storage.Browser(size)
            if key:
                self.survey.choose(self.folders[key])
            return self.survey.view(self.readings.frames[-1]["disk"], self.folders)
        except (OSError, ValueError):
            self.folders.clear()
            return dict(title=w.SIZE_FAILED, body=w.SEE_FILES, choices=[choice("folders"), choice("space")])

    def investigate(self, key):
        before = self.check[1] if self.check and self.check[0] == key else None
        card, app, latest = investigate.result(self.readings.frames, key, size, before)
        self.check = key, latest
        choices = [choice("again")]
        if app:
            frame, process = app
            self.inspect_app = frame, process["pid"]
            choices.append(dict(id="app", text=w.SEE_APP.format(**process), icon="apps"))
        else:
            choices.append(choice("load"))
        if key == "loud" and app and frame is self.readings.frames[-1]:
            self.plans.fan(frame, process, choices)
        if not app and self.history.samples.points:
            choices.append(choice("readings"))
        return dict(card, choices=choices, command=command("heat" if key == "loud" else "load"))

    def inspect(self, frame, pid=None, intent="load"):
        if not frame:
            return dict(title=w.HISTORY, body=w.MISSING)
        self.selected = frame, pid
        info = dict(eyebrow=w.SNAPSHOT.format(**frame), sample=frame["id"])
        if pid is not None:
            p = next((p for p in frame["tasks"] if p["pid"] == pid), None)
            if not p:
                p = next((frame[key] for key in ("resident", "instrument")
                          if (frame.get(key) or {}).get("pid") == pid), None)
            if not p:
                return dict(title=w.HISTORY, body=w.MISSING)
            members = p["members"]
            heading = w.GROUP if len(members) > 1 else w.PROCESS
            rate = w.GROUP_BUSY if len(members) > 1 else w.BUSY
            line = rate.format(count=len(members), **p) if p["cpu"] is not None else w.NO_PROCESS_RATE
            plural = len(members) > 1 or p.get("plural") or p["name"] in w.PLURAL_TASKS
            memory = w.GROUP_MEMORY if plural else w.MEMORY
            what = p.get("what") or (w.UNKNOWN_GROUP if plural else w.UNKNOWN_PROCESS)
            return dict(info, title=p["name"], showSelf=p == frame.get("instrument"),
                        processId=p["pid"], processBirth=p.get("birth"),
                        eyebrow=heading.format(pid=pid, count=len(members), **frame),
                        spoken=what, _why=what, purpose=what,
                        body=line + " " + memory.format(size=size(p["rss"])),
                        detail="\n".join(w.MEMBER.format(raw=raw, pid=n) for raw, n in sorted(members)))
        if intent == "space":
            disk = frame["disk"]
            if not disk:
                return dict(info, title=w.NO_DISK, choices=[choice("disks")])
            values = {k: size(v) for k, v in disk.items()}
            report = w.DISK.format(**values)
            reserve = disk["total"] - disk["used"] - disk["free"]
            if reserve > 0:
                report += " " + w.RESERVED.format(size=size(reserve))
            return dict(title=w.FREE.format(**values), eyebrow=w.HOME_DISK, body=report, disk=disk,
                        diskLabel=w.DRIVE_USAGE.format(percent=round(100 * disk["used"] / disk["total"])),
                        choices=[choice("disks"), choice("folders"), choice("backup"), choice("screenshots")])
        if intent == "memory":
            if not frame["ram"] or not frame.get("resident"):
                return dict(info, title=w.NO_MEMORY, choices=[choice("slow")])
            app = frame["resident"]
            self.inspect_app = frame, app["pid"]
            return dict(info, title=w.MEMORY_USED.format(**{k: size(v) for k, v in frame["ram"].items()}),
                        body=w.MOST_MEMORY.format(app=app["name"], size=size(app["rss"])),
                        choices=[dict(id="app", text=w.SEE_APP.format(**app), icon="apps"), choice("slow")])
        if intent == "heat":
            title = w.NO_TEMPERATURE if frame["temp"] is None else w.TEMPERATURE.format(value=round(frame["temp"]))
            return dict(info, title=title, choices=[choice("load"), choice("loud")], command=command("heat"))
        if frame["cpu"] is None:
            return dict(info, title=w.WAIT)
        busiest = next((p for p in frame["tasks"] if p["cpu"] and p["name"] != w.UI["name"]), None)
        line = w.TOP.format(**busiest) if busiest else w.QUIET
        return dict(info, title=w.CPU.format(**frame), body=line,
                    command=command("load") if intent == "load" else "", choices=[choice("readings")])

    def show_command(self):
        if not self.taught:
            return dict(title=w.NO_COMMAND)
        return dict(kind="teach", title=w.TEACH, code=self.taught)

    def forget_review(self):
        for owner in self.owners:
            owner.review = None

    def reviewer(self):
        return next((owner for owner in self.owners if owner.review), None)

    def plan(self, name, **inputs):
        """A caller can get an observation or a review, never grant permission."""
        self.forget_review()
        abilities.validate(name, inputs)
        if name in ("scene.status", "scene.resume") and self.routines.recover():
            return self.plan("routine.status" if name == "scene.status" else "routine.restore")
        if name.startswith("media."):
            view = self.routines.plan(name, **inputs)
        elif speech_kit.needed(name, inputs):
            return self.plan("kit.offer")
        elif name.startswith("settings."):
            view = self.preferences.plan(name, **inputs)
        elif owner := self.actions.get(name.partition(".")[0]):
            view = owner.plan(name, **inputs)
        elif name == "screen.brightness" or name.startswith("screen.backlight"):
            view = self.backlight.plan(name, **inputs)
        elif name.startswith("screen."):
            view = self.screen.plan(name, **inputs)
        elif name.startswith(("hardware.", "controller.", "network.", "printer.")):
            view = self.devices.plan(name, **inputs)
            if name == "hardware.menu":
                view["choices"].insert(1, microphone.status())
        elif name == "storage.disks":
            self.survey = disks.Explorer(size)
            view = self.folders_view()
        elif name == "storage.home":
            view = self.folders_view(start=True)
        elif name == "performance.self":
            frame = self.readings.frames[-1]
            app = frame.get("instrument")
            view = self.inspect(frame, app["pid"]) if app else dict(title=w.MY_READING)
        elif name in ("performance.slow", "performance.loud"):
            view = self.investigate(name.split(".")[1])
        elif name == "playback.move":
            view = self.playback.request(app=inputs["app"], destination=inputs["output"], seconds=inputs["seconds"])
        elif name == "playback.route":
            view = self.playback.request(app=inputs["app"])
        elif name == "playback.level":
            view = self.levels.plan("sound.levels", target="default")
        elif name in ("playback.list", "playback.restore"):
            view = self.playback.request(back=name == "playback.restore")
        else:
            raise ValueError(name)
        return dict(view, ability=name)

    def job(self, part):
        """Does this part stand on its own as something the session handles?"""
        if part in decision.UNDO or any(owner.intent(part) for owner in self.actions.values()):
            return True
        if playback.complaint(part):
            return True
        if not re.match(r"(?:please |can you |could you )?(?:bro|show|check|how|what|why|where|is|are|am|do|"
                        r"get|set|make|use|enable|disable|hide|remove|move|switch|turn|change|bring|put|"
                        r"start|stop|pause|resume|warm|give|list|reset|preview|review|afterglow|load|heat|hogs)\b", part):
            return False
        if natural(part) or screen.intent(part) or devices.intent(part):
            return True
        matches, status = grammar.resolve(part, cat=sentences(), fuzzy=False)
        if status != "ok":
            return False
        argv = matches[0].argv
        return bool(argv and (argv[0] in {"load", "heat", "hogs"} or playback.intent(argv) or setting_request(argv)))

    def clarify(self, options):
        first, second = options
        self.spoken_choices = {secrets.token_hex(8): phrase for phrase in options}
        return dict(title="Did you mean…?", spoken=f"Did you mean {first}, or {second}? Say first or second.",
                    choices=[dict(id=k, text=v, icon="right") for k, v in self.spoken_choices.items()])

    def setting_match(self, text, matches, status):
        # Resolve the entire sentence before loose topic words such as “loud”.
        if status == "ok" and not matches[0].guessed:
            if parsed := setting_request(matches[0].argv):
                return self.preferences.request(*parsed)
            return None
        if not self.dictating:
            return None
        # Only offer literal examples. Never fill in slots with sample data.
        options = [m.phrase.example() for m in matches if not m.slots and setting_request(m.argv)]
        if not options:
            options = speech.candidates(text, setting_examples())
        if options:
            return self.clarify((options + ["Cancel"])[:2])
        if re.fullmatch(r"(?:turn (?:on|off)|enable|disable) (?:the |your )?(?:voice|speech|reading)", text):
            if re.match(r"(?:turn off|disable)", text):
                return self.clarify(["Stop reading my T3 messages aloud", "Stop speaking while I wait"])
            return self.clarify(["Read my new T3 messages aloud", "Speak while I wait"])
        if (re.search(r"\b(?:read|reading|speak|speaking|announce|announcing)\b", text)
                and re.search(r"\b(?:aloud|out loud|allowed|t3|messages|replies)\b", text)):
            return self.clarify(["Read my new T3 messages aloud", "Stop reading my T3 messages aloud"])
        return None

    def ask(self, text):
        text = " ".join(grammar.normalize(text.replace("’", "'")))
        if text in {"what can you do", "help", "what can i ask", "show me what you can do",
                    "what can you do on this computer", "what can you do here"}:
            return dict(title=w.HELP, choices=self.suggestions(here=True))
        if "command" in text.split():
            request = re.search(r"\bcommand (?:for|to) (.+)$", text)
            if request and request[1] not in ("that", "it", "this"):
                # Teaching can look up a typed setting or a playback proposal,
                # but never keep the proposal alive or open an action link.
                goal = request[1]
                info = self.preferences.ask(goal)
                if info is None:
                    info = self.action_for(goal)
                if info is None and (route := screen.intent(goal)):
                    info = self.plan(route[0], **route[1])
                if info is None:
                    matches, status = grammar.resolve(goal, cat=sentences(), fuzzy=False)
                    if status == "ok" and (route := playback.intent(matches[0].argv)):
                        info = self.plan(route[0], **route[1])
                self.taught = (info or {}).get("command", "")
                self.forget_review()
            return self.show_command()
        if text in {"what happened", "what happened here", "what is this", "why", "tell me more",
                    "what happened at this peak", "what happened at that spike", "what was busy right here"}:
            if self.selected:
                return self.inspect(*self.selected)
            if self.history.samples.points:
                return self.plan("readings.history")
            return dict(title=w.HISTORY, body=w.NO_EARLIER)
        if "yesterday" in text and (route := recent.intent(text)):
            return self.plan(route[0], **route[1])
        if route := recent_readings.intent(text):
            return self.plan(route[0], **route[1])
        if re.search(r"\b(earlier|ago|yesterday)\b", text) and not plans.has_time_clue(text):
            return dict(title=w.HISTORY, body=w.NO_EARLIER)
        for i, ordinal in enumerate(("first", "second", "third")):
            if text in {ordinal, "the " + ordinal, "the " + ordinal + " one",
                        "do the " + ordinal + " one", ordinal + " one", str(i + 1)}:
                if i < len(self.options):
                    return self.choose(self.options[i])
        if text in {"check again", "again", "compare", "how about now", "how is it now"} and self.check:
            return self.choose("again")
        if text in {"stop", "cancel"} and self.jobs.live():
            return self.plan("jobs.stop", job=self.jobs.focus or "")
        if text in {"stop", "stop checking", "cancel", "overview"}:
            return self.home()
        if text in decision.UNDO:
            return self.put_back()
        if disks.intent(text):
            return self.choose("disks")
        if action := self.action_for(text):
            return action
        if view := advice.alternative(self, text):
            return view
        if goal := devices.intent(text):
            return self.plan(goal)
        if goal := playback.complaint(text):
            return self.plan(goal[0], **goal[1])
        if goal := screen.intent(text):
            return self.plan(goal[0], **goal[1])
        if re.fullmatch(r"(?:is (?:my |the )?(?:audio|sound|volume) (?:too )?loud|how loud (?:is it|is (?:my |the )?(?:sound|volume)))", text):
            return self.plan("playback.level")
        catalog_match = None
        if self.dictating or "out loud" in text:
            catalog_match = grammar.resolve(text, cat=sentences(), fuzzy=self.dictating)
            if (view := self.setting_match(text, *catalog_match)) is not None:
                return view
        if (view := self.preferences.ask(text)) is not None:
            return view
        if (re.search(r"\b(big bro|are you using|do you use|your own)\b", text)
                and re.search(r"\b(show|inspect|process|cpu|memory|ram|using|use|cost|usage)\b", text)):
            return self.plan("performance.self")
        if re.search(r"\b(slow|slower|sluggish|lags?|lagging|laggy|freezing|stutters?|stuttering)\b", text):
            return self.choose("slow")
        if (re.search(r"\b(noisy|noise|loud|louder|running hot)\b|"
                      r"\bfans? (?:is |are )?(?:running|racing|spinning|screaming|will not)\b", text)
                and not re.search(r"\b(sound|music|speakers?|audio|volume|headphones?)\b", text)):
            return self.choose("loud")
        if re.search(r"\b(memory|ram)\b", text):
            return self.choose("memory")
        storage = (re.search(r"\b(disk|storage|space|drive|folders?)\b", text)
                   and not re.match(r"(?:eject|unmount|safely remove)\b", text))
        if (storage and re.search(r"\b(largest|biggest|taking|filling|full|eating|using|folders?|clutter)\b", text)
                or text in {"what is taking up the most", "what takes up the most", "drill down", "what is filling it"}):
            return self.choose("folders")
        if storage or "pie chart" in text:
            return self.choose("space")
        # The catalog is a parser only. Never run its result or any words from the field.
        matches, status = catalog_match or grammar.resolve(text, cat=sentences(), fuzzy=False)
        if status == "ok" and not matches[0].guessed:
            argv = matches[0].argv
            if argv == ["battery"]:
                return self.plan("battery.read")
            if argv == ["update", "finish"]:
                return self.finish_update()
            if route := playback.intent(argv):
                return self.plan(route[0], **route[1])
            if argv[:3] == ["mixer", "default", "output"] and len(argv) == 4:
                return self.plan("speakers.use", target=argv[3])
            if argv[:3] == ["mixer", "default", "input"] and len(argv) == 4:
                return self.plan("mics.use", target=argv[3])
            if (view := self.preferences.from_lingo(argv)) is not None:
                return view
            key = {"load": "load", "hogs": "load", "heat": "heat"}.get(matches[0].argv[0])
            if key:
                return self.choose(key)
        if route := sound.intent(text, names=True):
            return self.plan(route[0], **route[1])
        if re.fullmatch(r"(?:(?:show|check) (?:the |my )?)?(?:playback|sound|audio|headset|headphones|speakers|mixer)", text):
            return self.choose("sound")
        if re.search(r"\b(temperatures?|temps?|hot|loud)\b", text):
            return self.choose("heat")
        if re.search(r"\b(cpu|busy|slow|processes)\b", text):
            return self.choose("load")
        if status != "ok" and text and (view := self.plans.find(text)):
            return view
        # Point at what does it. He runs nothing here.
        if status == "ok" and not matches[0].guessed and matches[0].argv[0] in {"lock", "peace", "update", "bar", "mixer", "wifi", "eject"}:
            said = text if re.fullmatch(r"[\w .:%-]+", text) else matches[0].canonical.removeprefix("bro ")
            return dict(kind="teach", title=w.NOT_HERE, body=w.IN_TERMINAL, code="bro " + said)
        if re.match(r"(?:open|launch|start) \w", text):
            return dict(title=advice.KEYS["Super+Space"])
        return dict(title=w.UNKNOWN, choices=self.suggestions())

    def finish_update(self):
        """The updater's own answer, in its own words."""
        level = finish_update.waiting()
        if level == "none":
            return dict(title=finish_update.NOTHING_WAITING)
        row = finish_update.words(level)
        return dict(kind="teach", title=row["line"], body=w.IN_TERMINAL, code=row["say"])

    def action_for(self, text):
        for owner in self.actions.values():
            if route := owner.intent(text):
                return self.plan(route[0], **route[1])
        return None

    def choose(self, key, *, click=False, named=False):
        # Recompute readings on return. Never replay a command or an approval.
        if key in {"memory", "load", "heat", "space", "folders", "slow", "loud"} and self.pages[-1:] != [key]:
            self.pages = self.pages[-7:] + [key]
        if key == "settings":
            return self.preferences.menu()
        if key == "network":
            return self.plan("network.route")
        if key == "quiet-panel" and key in self.options:
            return quiet_time.open_switch() if click else self.plan("notices.status")
        if key == "backup-files" and key in self.options:
            return self.backup.show() if click else self.plan("backup.show")
        if key == "backup-home" and key in self.options:
            return self.backup.show(home=True) if click else self.plan("backup.choices")
        for owner in self.actions.values():
            if goal := owner.shortcuts.get(key):
                return self.plan(goal[0], **goal[1])
            if key in owner.options:
                if owner is self.meter and not (click or named):
                    return self.plan("sound.levels", target="microphone")
                return owner.preview(owner.options[key])
        if key in self.plans.options:
            return self.plans.choose(key, click)
        if key in self.preferences.options:
            return self.preferences.choose(key, click=click)
        if key in self.devices.options:
            item = self.devices.options[key]
            if item.name == "page":
                return self.devices.open_page(key) if click else self.plan("hardware.menu")
            if item.name == "controller.buttons" and not (click or named):
                return self.plan("controller.status")
            return self.plan(item.name, **({"handle": key} if item.pad else {}))
        if key == "screen":
            return self.plan("screen.status")
        if key in self.screen.options:
            item = self.screen.options[key]
            if isinstance(item, screen.Timed):
                return self.screen.preview(item)
            return self.plan("screen.durations", mode=item)
        if key == "sound":
            return self.plan("playback.list")
        if key in self.playback.options:
            return self.playback.request(choice=self.playback.options[key])
        if key in ("load", "heat", "space", "memory"):
            return self.inspect(self.readings.frames[-1], intent=key)
        if key == "disks":
            return self.plan("storage.disks")
        if key == "folders":
            return self.plan("storage.home")
        if key == "again" and self.check:
            key = self.check[0]
        if key in ("slow", "loud"):
            return self.plan("performance." + key)
        if key == "app" and self.inspect_app:
            return self.inspect(*self.inspect_app)
        return self.home()

    def return_card(self, owner):
        """The card that returns what this owner changed last."""
        if owner is self.preferences:
            return owner.put_back() if owner.undo else None
        if owner is self.playback:
            moves = [move for move in owner.receipts.values() if move.source.deadline > playback.mixer.now()]
            return owner.request(choice=moves[-1]) if moves else None
        if owner is self.plans:
            return owner.put_back() if owner.undo else None
        change = owner.active()
        return owner.preview(change) if change else None

    def recover(self):
        """The last change outlives the glass for a while, so “put it back” still works after it closes."""
        try:
            name, change = put_back.kept()
        except put_back.ERRORS:
            return None
        owner = self.keepers()[name]
        if owner is self.playback:
            owner.receipts[change.source.override] = change
        else:
            owner.undo = change
        return self.return_card(owner)

    def keepers(self):
        return dict(self.actions, settings=self.preferences, playback=self.playback, screen=self.screen, plans=self.plans)

    def keep(self, owner):
        name = next(key for key, value in self.keepers().items() if value is owner)
        if owner is self.playback:
            change = next(reversed(owner.receipts.values()), None)
        elif owner in (self.preferences, self.plans):
            change = owner.undo
        else:
            change = owner.active()
        put_back.keep(name, change)

    def put_back(self):
        if self.jobs.focus:
            return self.plan("jobs.stop", job=self.jobs.focus)
        if self.dictating and self.latest and (view := self.return_card(self.latest)):
            return view  # Nobody across the room should have to pick from a list to undo what just happened.
        local = [key for key in self.options if self.labels.get(key) == decision.normalized(w.PUT_BACK)]
        if len(local) == 1 and (self.jobs.live() or local[0] in self.routines.options):
            return self.choose(local[0])
        active = {key: move for key, move in self.playback.receipts.items()
                  if move.source.deadline > playback.mixer.now()}
        self.playback.receipts = active
        pref = self.preferences.undo
        timer = self.screen.active()
        choices = [self.playback.option(move, w.RETURN_APP.format(app=move.source.app), "wave-sine")
                   for move in active.values()]
        if pref:
            choices.insert(0, self.preferences.item(pref.control.title, ("undo",), "undo"))
        if timer:
            choices.append(self.screen.button(timer, w.GLOW, "undo"))
        if group := self.plans.undo:
            choices.append(self.plans.button(group.steps[0].source, self.plans.put_back, icon="undo"))
        for owner in self.actions.values():
            if action := owner.active():
                choices.append(owner.button(owner.label, action, "undo"))
        choices.extend(self.jobs.option(row, True) for row in self.jobs.live())
        if not choices:
            if group := self.routines.recover():
                return self.routines.preview(group)
            for owner in (self.scene, self.awake):
                if receipt := owner.recover():
                    choices.append(owner.button(owner.label, receipt, "undo"))
        if not choices:
            return self.recover() or self.plan("settings.restore")
        if len(choices) == 1:
            return self.choose(choices[0]["id"])
        return dict(title=w.WHICH_RETURN, choices=choices)

    def request(self, request):
        if self.dictating and request.text in decision.DONE | decision.THANKS:  # nobody has to reach Escape
            return dict(title=w.WELCOME if request.text in decision.THANKS else w.LEAVE, last=True, closes=True)
        walk = self.preferences.walk
        if walk and (request.mode == "request" or request.text in {"not that one", "not this one", "show me more"}):
            if response := walk.respond(request.text):
                return self.resolve(decision.Request("choice"), self.preferences.navigate(*response))
        if request.mode == "invalid":
            return dict(title=w.UNKNOWN, choices=self.suggestions())
        if request.mode == "leave":
            return dict(title=w.LEAVE)
        if follow := self.turns.reply(self, request):
            # Resolving a reference can propose a change, never authorize it.
            mode = "preview" if request.mode == "preview" else "choice" if self.aloud() else "review"
            return self.resolve(decision.Request(mode), follow)
        if request.mode == "several":
            # Only offer jobs we know how to do. A single recognized fragment
            # never grants permission to run it without the rest of the sentence.
            jobs = [part for part in request.parts if self.job(part)]
            if len(jobs) < 2:
                if view := advice.alternative(self, request.text) or self.plans.find(request.text):
                    return self.resolve(decision.Request("review"), view)
                return dict(title=w.UNKNOWN, choices=self.suggestions())
            self.clauses = {secrets.token_hex(8): part for part in jobs[:3]}
            return dict(title=w.WHICH_ONE if "or" in request.text.split() else w.ONE_AT_A_TIME, guided=self.dictating and not self.aloud(), choices=[
                dict(id=key, text=part[:1].upper() + part[1:], icon="right")
                for key, part in self.clauses.items()])
        if request.mode == "request" and request.text not in decision.UNDO:
            if hold := (self.routines.reply(request.text) or self.awake.length_reply(request.text)
                        or self.timers.reply(request.text)):
                return self.resolve(decision.Request("choice"), hold)
            selected = [key for key, text in self.labels.items() if text == request.text and
                        any(key in owner.options for owner in self.menus)]
            if len(selected) == 1:
                return self.resolve(decision.Request("choice"), self.choose(selected[0], named=True))
        if request.mode == "request" and self.options and re.fullmatch(
                r"(?:(?:do )?the )?(?:first|second|third)(?: one)?|[123]", request.text):
            if self.clauses:
                key = re.search(r"first|second|third|[123]", request.text)[0]
                pos = ("first", "second", "third").index(key) if key.isalpha() else int(key) - 1
                if pos < len(self.clauses):
                    part = list(self.clauses.values())[pos]
                    self.clauses.clear()
                    self.options.clear()
                    return self.clause(part)
            request = decision.Request("choice", request.text)
        if request.text in decision.NO:  # Nothing on screen asked for it. It is never a symptom to look up.
            return dict(title=w.LEAVE)
        if request.text in advice.STOP_LISTENING and advice.waiting_for_phrase():
            request = decision.Request(request.mode, "turn off hey bro")
        if request.text in decision.THANKS:
            return dict(title=w.WELCOME)
        view = self.ask(request.text)
        if view.get("brief") and request.mode not in ("preview", "teach") and not decision.negated(request.text):
            request = decision.Request("review")
        return self.resolve(request, view)

    def resolve(self, request, view):
        """The registry and the language parser only propose. This is the single execution boundary."""
        # Asked for out loud, a change starts by itself when it's clear, safe and can be put back.
        aloud = self.aloud()
        # Without that, keep the review requirement through intermediate menus, including
        # selecting a duration by name or by position.
        if self.dictating and not aloud and request.mode in {"request", "choice"}:
            request = decision.Request("review")
            view["guided"] = True
        if request.mode == "choice" and self.guided and not aloud:
            view["guided"] = True
            request = decision.Request("review")
        if view.get("scan") and self.backup.job and not self.backup.job.plan:
            self.backup.intent_mode = request.mode
        if not view.get("review"):
            if view.get("ability") == "routine.start" and request.mode in ("review", "preview", "question"):
                view["guided"] = True
            if request.mode == "preview" and view.get("preview"):
                view.update(kind="preview", eyebrow=w.PREVIEW, choices=[])
                view.pop("body", None)
            return view
        owner = self.reviewer()
        if not owner or owner.review[0] != view["review"]:
            return dict(title=w.EXPIRED)
        change = owner.review[1]
        if self.dictating and owner is self.preferences:
            view["voiceReview"] = True
        action = decision.decide(request, change)
        if aloud and action != "preview":
            sure = not self.clipped and (action == "act" or decision.whole(request, change)
                                         or request.mode == "request" and self.exactly(request.text, change))
            if (full := sure and len(self.streak | {change_family(change)}) > STREAK):
                sure = False
            action = decision.aloud(change, sure)
            if action == "ask":
                line = w.SAID_ENOUGH if full else keyless(view.get("spoken") or view["title"])[0]
                return dict(view, asks=True, prompt=w.SAID_YES_OR_NO, spoken=w.SAID_ASK.format(title=line))
            if action != "act":
                # A line that already asks for the key keeps its own words. The card has the reason.
                line, named = keyless(view.get("spoken") or "")
                if named and (button := pad_answer.last()):
                    line += button
                elif named:
                    line = view["spoken"]
                return dict(view, waits=True, prompt=action, spoken=line if named else action)
        if action == "act":
            result = self.apply(owner, view["review"])
            if view.get("ability"):
                result["ability"] = view["ability"]
            return result
        if action == "preview":
            owner.review = None
            return owner.sample(change)
        return view

    def apply(self, owner, token):
        # A Deck ride can take several seconds. While the command loop is
        # waiting on its owner, nothing else can read or update the graph.
        # Keep that one reading alive without accepting a second action.
        def approve():
            proposal = owner.review[1] if owner.review else None
            result = owner.approve(token)
            if owner is self.preferences and result.get("changed") and owner.undo and not proposal.origin:
                self.turns.saved = proposal
            if result.get("kind") == "result" and proposal:
                self.changed(owner, proposal, result)
            return result

        if self.push is None or owner in (self.backup, self.jobs):
            return approve()
        done = threading.Event()

        def sample():
            while not done.wait(1):
                self.push(dict(frame=self.sample()))

        probe = threading.Thread(target=sample)
        probe.start()
        try:
            return approve()
        finally:
            done.set()
            probe.join()

    def changed(self, owner, change, result):
        self.latest = owner
        self.keep(owner)
        if self.dictating:
            self.streak.add(change_family(change))
            if any(item["text"] == w.PUT_BACK for item in result.get("choices", [])):
                result.setdefault("prompt", w.SAID_UNDO)

    def exactly(self, text, change):
        """Is this one whole sentence from the catalog that sets exactly this?"""
        if not isinstance(change, Change):
            return False
        matches, status = grammar.resolve(text, cat=sentences(), fuzzy=False)
        if status != "ok" or matches[0].guessed or not (parsed := setting_request(matches[0].argv)):
            return False
        area, key, verb, value = parsed
        try:
            return (area, key) == (change.control.area, change.control.key) and (
                verb == "reset" and change.value is INHERIT
                or verb == "set" and value is not None and change.control.coerce(value) == change.target)
        except ValueError:
            return False

    def aloud(self):
        """Was this said, with “Do it when I say it” on?"""
        return self.dictating and voice_setting.do_it()

    def clause(self, part):
        request = decision.parse(part)
        if self.guided and not self.aloud() and request.mode == "request":
            request = decision.Request("review", request.text)
        return self.request(request)

    def dictated(self, command):
        previous = self.dictating
        self.dictating = True
        try:
            return self.receive(dict(command, dictated=True))
        finally:
            self.dictating = previous

    def spoken_yes(self, text):
        """A voice answers his own question. A card that waits for a hand stays, and he says what it takes."""
        owner, card = self.reviewer(), self.shown
        if not (owner and card and card.get("review") == owner.review[0]):
            return None
        said = set(decision.split(speech.lead(text) or text))
        if not said or not said <= (decision.YES | {"send it"} if card.get("t3Draft") else decision.YES):
            return None
        if card.get("waits"):  # his own reason, never the question again
            return dict(card, spoken=card["prompt"])
        return dict(card, spoken=speech.NO_VOICE_YES,
                    prompt=card.get("prompt") or w.PRESS_ENTER.format(confirm=card["confirm"]))

    def let_go(self):
        if self.hands:
            self.hands.close()
            self.hands = None

    def receive(self, event):
        kind = event.get("type")
        if kind == "hands":
            # The glass has drawn the card with these buttons on it. Nothing else opens a controller.
            self.let_go()
            if self.shown and self.shown.get("hands") and not pad_answer.playing():
                self.hands = pad_answer.Hands(event.get("card"), self.devices.pads(), connect=self.connect_pad)
            return {}
        if kind == "hands-read":
            told = self.hands.read(event["ready"]) if self.hands else []
            if self.hands and (pad_answer.playing() or not self.hands.open) and not any("done" in e for e in told):
                self.let_go()  # A game started, or the last pad left. The card goes back to Enter alone.
                told = [dict(gone=True)]
            return dict(pad=told) if told else {}
        if kind not in ("sample", "jobs", "power-changed"):
            self.let_go()  # The card is on its way out.
        if kind == "approve":
            pad_answer.remember(event.get("pad"))
        if kind == "dictate":
            # Bind confirmation to the visible, unexpired T3 proposal at key-down.
            inbox = self.actions["t3"]
            token = inbox.review[0] if inbox.review and inbox.review[0] == event.get("review") else None
            command = speech.request(event["text"], token, exact_sentence)
            if not event.get("follow"):
                self.streak.clear()  # Somebody woke him or pressed the key again.
            if (not command or command["type"] != "approve") and (card := self.spoken_yes(event["text"])):
                if card.get("asks") and voice_setting.do_it():
                    self.streak.clear()
                    return self.dictated(dict(type="approve", review=card["review"]))
                return dict(view=card, progress=False)
            if not command:
                return dict(quiet=True)
            if command["type"] == "ask":
                text = decision.normalized(command["text"])
                if text in {"open the biggest one", "open the largest one", "open the biggest folder",
                            "open the largest folder", "open the first one"} and self.survey:
                    first = event.get("firstFolder", next((k for k in self.options if k.startswith("dir-")), None))
                    if first in self.folders and first.startswith("dir-"):
                        return self.receive(dict(type="choose", id=first))
                    view = self.folders_view()
                    view["spoken"] = "I can’t see that folder yet. Try again in a moment."
                    return self.publish(view, progress=False)
                if text == "go back":
                    if "folder-back" in self.folders:
                        return self.receive(dict(type="choose", id="folder-back"))
                    if self.survey:
                        self.pages.clear()
                        return self.receive(dict(type="home"))
                    if len(self.pages) > 1:
                        self.pages.pop()
                        return self.receive(dict(type="choose", id=self.pages[-1]))
                    return self.receive(dict(type="home"))
            self.clipped = event.get("clipped") is True
            try:
                return self.dictated(command)
            finally:
                self.clipped = False
        if self.spoken_choices and kind in {"ask", "choose"}:
            pick = event.get("id")
            if kind == "ask":
                text = decision.normalized(event["text"])
                if match := turns.PICK.fullmatch(text):
                    if not match[1] and match[2] in {"first", "one", "1", "second", "two", "2", "last"}:
                        pick = self.options[int(match[2] in {"second", "two", "2", "last"})]
                else:
                    pick = next((k for k, phrase in self.spoken_choices.items()
                                 if decision.normalized(phrase) == text), None)
            if pick in self.spoken_choices:
                phrase = self.spoken_choices[pick]
                self.spoken_choices.clear()
                if phrase == "Cancel":
                    return self.receive(dict(type="home"))
                return self.dictated(dict(type="ask", text=phrase))
        if kind == "power-changed":
            self.history.samples.power_changed()
            return {}
        if kind == "jobs":
            # Background updates must leave a proposal, list, test, or typed answer alone.
            if action := self.jobs.stop_button(event.get("stop")):
                if decision.decide(decision.Request("choice"), action) == "act":
                    self.jobs.stop(action.job)
            reply = dict(jobs=self.jobs.snapshot(event.get("seen")))
            if self.jobs.focus and event.get("job") == self.jobs.focus:
                view = self.jobs.plan("jobs.status", self.jobs.focus)
                reply.update(self.publish(view, progress=True))
            elif self.jobs.menu and event.get("job") == "list" and (view := self.jobs.refresh()):
                reply.update(self.publish(view, progress=True))
            return reply
        if kind == "sample":
            return dict(frame=self.sample())
        if kind == "controller-started":
            view = self.devices.begin(event.get("token"))
            return self.publish(view, progress=True) if view else {}
        if kind == "controller-ready":
            view = self.devices.check(event.get("ready"))
            return self.publish(view, progress=True) if view else {}
        if kind == "microphone-finished":
            if not self.meter.ticket or self.meter.ticket[0] != event.get("token"):
                return {}
            return self.publish(self.meter.finished(event.get("outcome")), progress=False)
        foreground = bool(self.survey or self.preferences.walk or self.devices.press or self.meter.ticket or self.reviewer())
        if kind != "scan":
            self.devices.stop()
        walk = self.preferences.walk
        if walk and walk.state.saving:
            return dict(busy=True)
        if kind in {"list-started", "list-interrupt", "list-step"}:
            if not walk or event.get("list") != walk.id:
                return {}
            if kind == "list-interrupt" and self.pending_item and self.pending_item[0].generation == event.get("generation"):
                # The first key arrived before the next picture. Keep both the
                # visible picture and its original buttons until it is acknowledged.
                walk.state, self.preferences.options, self.labels, self.options = self.pending_item
                self.pending_item = None
            if not walk.same(event):
                return {}
            if kind == "list-started":
                self.pending_item = None
                walk.state.presented(event["generation"])
                return {}
            if kind == "list-interrupt":
                walk.state.interrupt()
                return {}
            old = copy.copy(walk.state)
            old.starts = old.starts.copy()
            if not walk.state.advance(automatic=True):
                return {}
            self.pending_item = old, self.preferences.options.copy(), self.labels, self.options
        else:
            self.pending_item = None
        if self.backup.job and kind not in {"scan", "fold"}:
            text = decision.normalized(event.get("text", "")) if kind == "ask" else ""
            if (kind == "choose" and event.get("id") == "backup-stop" and "backup-stop" in self.options
                    or text in backups.STOP and not (self.jobs.intent(text) and self.jobs.live("backup"))):
                return self.publish(self.plan("backup.stop"), progress=False)
            self.backup.stop()
        if kind == "scan" and not (self.survey or self.backup.job):
            return {}
        owner = self.reviewer()
        deferred = owner.review[1] if kind == "defer" and owner else None
        if kind != "approve":
            self.forget_review()
        if kind != "scan" and self.survey and not (kind == "choose" and event["id"] in self.folders):
            self.survey.close()
            self.survey = None
            self.folders.clear()
        if kind in ("fold", "open"):
            self.turns = turns.Turns()
            self.pages.clear()
            self.spoken_choices.clear()
        if kind == "fold":
            self.readings.clear()
            for owner in self.menus:
                owner.clear()
            self.playback.receipts.clear()
            self.options = []
            self.labels.clear()
            self.clauses.clear()
            self.selected = None
            self.inspect_app = self.check = None
            self.taught = ""
            return {}
        if kind == "open":
            self.jobs.open()
            self.history.samples.open()
            for owner in self.menus:
                owner.options.clear()
            if self.launch:
                # A launcher can open a specific review. It has no path to approval.
                goal, self.launch = self.launch, None
                frame = self.sample()
                return dict(self.publish(self.plan(goal[0], **goal[1]), progress=False), frame=frame,
                            jobs=self.jobs.snapshot())
            return dict(frame=self.sample(), view=answer(self.home()), jobs=self.jobs.snapshot())
        if kind == "clarify":
            view = self.clarify(event["options"])
        elif kind == "list-step":
            view = walk.view(self.preferences.item)
        elif kind == "list-category" and self.category:
            view = self.plan("settings.list", setting=self.category)
        elif kind == "list-resume" and walk and walk.same(event):
            view = self.preferences.navigate("resume")
        elif kind == "list-pick" and walk and walk.same(event):
            view = self.resolve(decision.Request("choice"), self.preferences.navigate("pick", walk.state.index))
        elif kind == "scan" and self.backup.job:
            view = self.resolve(decision.Request(self.backup.intent_mode), self.backup.advance())
        elif kind == "scan":
            view = self.folders_view()
        elif kind == "approve":
            view = self.apply(owner, event.get("review")) if owner else dict(title=w.EXPIRED)
        elif kind == "expire":
            view = (dict(title=w.EXPIRED, body=w.SETTING_EXPIRED) if owner is not self.playback
                    else playback.retry(w.EXPIRED, w.REVIEW_AGAIN))
        elif kind == "defer":
            if isinstance(deferred, desk.Draft) and deferred.operation == "remember":
                # A second typed row still belongs to the picker. Revoke the old approval immediately.
                view = owner.picker(deferred, typing=True)
            else:
                view = dict(title=w.DEFER, command=self.taught)
        elif kind == "ask":
            raw = event["text"]
            # Keep punctuation and commands inside the message out of the sentence parser.
            if route := t3.intent(raw):
                self.actions["t3"].dictated = event.get("dictated") is True
                return self.publish(self.plan(route[0], **route[1]), progress=False)
            # An example of a clock keeps its capitals, commas and colons.
            if route := bar_clock.intent(raw):
                self.actions["barclock"].dictated = event.get("dictated") is True
                view = self.plan(route[0], **route[1])
                if self.aloud():
                    view = self.resolve(decision.Request("choice"), view)
                return self.publish(view, progress=False)
            # A reminder keeps its day, its “and” and its capitals: “tomorrow” and “when I get back” are times here.
            if view := self.timers.reply(raw):
                return self.publish(self.resolve(decision.Request("choice"), view), progress=False)
            if route := len(raw) <= 240 and self.timers.intent(raw):
                return self.publish(self.resolve(decision.Request("request", raw), self.plan(route[0], **route[1])), progress=False)
            request = decision.parse(raw) if len(raw) <= 240 else decision.Request("invalid")
            # A spoken list owns “stop”. It pauses the list and leaves any job running.
            if (foreground and request.mode == "request" and
                    (request.text == "cancel" or request.text == "stop" and not walk)):
                view = self.home()
            else:
                view = self.request(request)
                if view.get("title") == w.UNKNOWN and (named := self.timers.name(raw)):
                    view = self.resolve(decision.Request("choice"), named)
        elif kind == "job":
            key = event.get("id")
            if key and key == self.jobs.news and event.get("next") is True:
                view = self.jobs.follow(key)
            elif isinstance(key, str) and (key in self.jobs.listed or key == self.jobs.news):
                view = self.plan("jobs.status", job=key)
            else:
                view = self.plan("jobs.list")
        elif kind == "inspect":
            frame = self.readings.find(event["sample"])
            if not frame and self.selected and self.selected[0]["id"] == event["sample"]:
                # A row on a held card can still be selected after the graph moves on.
                frame = self.selected[0]
            view = self.inspect(frame, event.get("pid"), "point")
        elif kind == "command":
            view = self.show_command()
        elif kind == "choose":
            key = event["id"]
            if key in self.clauses:
                part = self.clauses[key]
                self.clauses.clear()
                self.options.clear()
                view = self.clause(part)
            elif key in self.folders:
                view = self.folders_view(key=key)
            else:
                view = self.resolve(decision.Request("choice"), self.choose(key, click=True))
        else:
            view = self.home()
        if self.dictating and view.get("title") == w.UNKNOWN:
            view.update(speech.alternative(event.get("text", ""), choice))
        reply = self.publish(view, progress=kind == "scan" and not view.get("review"))
        if kind in {"approve", "job"} or view.get("jobId"):
            reply["jobs"] = self.jobs.snapshot()
        if kind == "list-step":
            reply["step"] = event["generation"]
        return reply

    def publish(self, view, *, progress):
        if not view.get("meter"):
            self.meter.ticket = None
        self.jobs.focus = view.get("jobId")
        self.jobs.menu = view.get("jobList")
        self.turns.observe(self, view)
        if view.get("changed"):
            self.recent.remember(view)
        if view.get("browsing") and self.preferences.walk:
            # Keep the next picture ready even while showing a checked result.
            view["nextPicture"] = self.preferences.walk.upcoming()
        else:
            self.preferences.walk = None
        self.guided = bool(view.get("guided"))
        self.category = view.get("category")
        self.options = [choice["id"] for choice in view.get("choices", [])]
        if not self.spoken_choices.keys() <= set(self.options):
            self.spoken_choices.clear()
        self.labels = {item["id"]: decision.normalized(item["text"]) for item in view.get("choices", [])}
        self.clauses = {key: part for key, part in self.clauses.items() if key in self.options}
        if not view.get("scan") and self.survey and not self.folders.keys() & set(self.options):
            self.survey.close()
            self.survey = None
            self.folders.clear()
        if not view.get("scan") and self.backup.job:
            self.backup.stop()
        if "again" not in self.options:
            self.check = None
        if "app" not in self.options:
            self.inspect_app = None
        for owner in self.menus:
            owner.options = {key: item for key, item in owner.options.items() if key in self.options}
        if "sample" not in view:
            self.selected = None
        elif "processId" in view and self.selected:
            view["processFrame"] = readings_summary(self.selected[0])
        self.taught = view.get("command") or view.get("code") or ""
        # The same rows the glass numbers. “Put back” under a finished change isn't a question.
        asked = [c for c in view.get("choices", []) if not (c.get("inline") or c.get("footer") or c.get("icon") == "undo")]
        if (view.get("review") or self.dictating and len(asked) > 1) and not pad_answer.playing():
            if pads := pad_answer.usable(self.devices.pads()):
                view["hands"] = pad_answer.buttons(pads[0][1])
        reply = dict(view=answer(view), progress=progress)
        self.shown = reply["view"]
        if view.get("changed") == "deck.name":
            reply["appearance"] = appearance()
        return reply


STREAK = 3  # different things one conversation may change before he checks somebody is still talking to him


def keyless(line):
    """A line without its ending about the Enter key, and whether it had one."""
    for end in w.SAID_KEYS:
        if line.endswith(end):
            return line.removesuffix(end), True
    return line, False


def change_family(change):
    return (getattr(change, "ability", "") or "group").partition(".")[0]


def readings_summary(frame):
    """Only the selected card needs system names and descriptions on the glass."""
    summary = {k: v for k, v in frame.items() if k not in ("resident", "tasks", "instrument")}
    summary["tasks"] = [dict(pid=p["pid"], birth=p["birth"], name=p["name"], cpu=p["cpu"], rss=p["rss"],
                             own=p is frame.get("instrument")) for p in frame["tasks"]]
    return summary


def send(message):
    if frame := message.get("frame"):
        message = dict(message, frame=readings_summary(frame))
    print(json.dumps(message, separators=(",", ":"), allow_nan=False), flush=True)


def events(session, fd):
    """Give a queued navigation or Stop priority. Only a visible test adds a second descriptor."""
    pending = b""
    while True:
        press = session.devices.press
        if hands := session.hands:
            ready, _, _ = select.select([fd, *hands.open], [], [], hands.wait())
            if fd not in ready:
                yield dict(type="hands-read", ready=ready)
                continue
        elif press:
            ready, _, _ = select.select([fd, press.fd], [], [], min(1, press.remaining()))
            if fd not in ready:
                yield dict(type="controller-ready", ready=press.fd in ready)
                continue
        block = os.read(fd, 8192)
        if not block:
            return
        *lines, pending = (pending + block).split(b"\n")
        yield from lines


def serve(session, fd, emit):
    try:
        for event in events(session, fd):
            try:
                reply = session.receive(json.loads(event) if isinstance(event, bytes) else event)
            except (ValueError, KeyError, IndexError, OSError, TypeError, OverflowError):
                for menu in session.menus:
                    menu.clear()
                reply = dict(view=answer(dict(title=w.UI["error"], phase="failed")))
            if reply:
                emit(reply)
    finally:
        if session.survey:
            session.survey.close()
        session.let_go()
        session.devices.clear()
        session.backup.clear()
        session.plans.close()
        session.jobs.clear()


def main():
    session = Session(send)
    send(dict(settings=appearance()))

    def emit(reply):
        # The glass owns interruption while this worker is busy.
        if "view" in reply and not reply.get("progress"):
            reply["voice"] = voice_setting.enabled()
        send(reply)

    serve(session, sys.stdin.fileno(), emit)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "return-level":
        sys.exit(routines.changeset.expire_level(sys.argv[2]))
    if sys.argv[1:2] == ["brightness"]:
        sys.exit(backlight.cli(sys.argv[2:]))
    main()
