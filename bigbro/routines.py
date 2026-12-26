"""A short plan for a film, a talk or bedtime. Questions select from observed, typed choices."""
from dataclasses import dataclass, replace
import re
import time

from actions import Cards
from changeset import Changes, Receipt, Step, ERRORS
from notices import quiet
import awake
import backlight
import battery
import changeset
import mixer
import playback
import players
import screen
import sound
import words as w


LENGTHS = {"movie": (90, 120, 150), "present": (30, 60, 120), "bed": (60, 240, 480)}
PHRASES = {
    "movie": (r"(?:(?:we are|we're|i am) (?:going to watch|watching)|let us watch) (?:a |the )?(?:movie|film)(?: tonight)?|"
              r"(?:start |set up |get ready for )?(?:movie night|film night)|make it good for watching a film|"
              r"set it up like a cinema|set up for (?:a |the )?(?:film|movie)"),
    "present": (r"i am presenting(?: (?:now|to (?:a client|the team)))?|i am giving a (?:talk|presentation)|"
                r"(?:start |set up |turn on )?presentation mode|set up for (?:my |a )?presentation"),
    "bed": r"let me sleep|i am going to (?:sleep|bed)|time for bed|it is bedtime|(?:start |set up )?bedtime mode",
}
END = {"end movie night": "movie", "stop movie night": "movie", "end the presentation": "present",
       "stop presenting": "present", "end presentation mode": "present", "end bedtime mode": "bed"}
BACK = {"put the room back", "end the routine", *END}
VIDEO = {"mpv", "vlc", "vlc media player", "haruna", "celluloid", "kodi", "plex", "showtime", "videos",
         "jellyfin", "smplayer", "dragon player", "totem"}
BROWSER = {"firefox", "chromium", "chrome", "google chrome", "zen", "brave", "librewolf"}


def intent(text):
    plain = text.removeprefix("bro ")
    if plain in BACK:
        return "routine.restore", {}
    if plain in {"show my checklist", "check movie night", "which routine is running", "check my routine",
                 "how long is left on movie night"}:
        return "routine.status", {}
    goal, sep, length = plain.rpartition(" for ")
    for mode, pattern in PHRASES.items():
        if re.fullmatch(pattern, plain):
            return "routine.start", dict(mode=mode, minutes=0)
        if sep and re.fullmatch(pattern, goal):
            minutes = awake.length_in_minutes(length.removeprefix("the next "))
            if minutes:
                return "routine.start", dict(mode=mode, minutes=minutes)
    return None


def launch(value):
    match = re.fullmatch(r"(movie|present|bed)(?::([1-9][0-9]{0,3})m?)?", value)
    if match and int(match[2] or 0) <= awake.MAX_MINUTES:
        return "routine.start", dict(mode=match[1], minutes=int(match[2] or 0))
    if value in ("status", "restore"):
        return "routine." + value, {}


@dataclass(frozen=True)
class Pause:
    player: players.Player | None
    receipt: Receipt
    others: tuple = ()
    key: str = "media.pause"

    @property
    def ability(self):
        return "media.pause" if self.player else "media.resume"


@dataclass(frozen=True)
class Film:
    source: playback.Route
    level: sound.Level
    outputs: tuple
    minutes: int = 0
    needs_choice: bool = False
    browser: bool = False


def command(mode, minutes):
    code = w.SET_COMMANDS[mode]
    if minutes:
        return w.SET_FOR.format(command=code, length=playback.duration(minutes * 60))
    return code


def name(app):
    text = app.casefold().removesuffix(".exe")
    return "vlc" if text == "vlc media player" else text


def films(st, playing, blocked=None):
    """Never assume the first sound is the film. A browser without a video role needs a choice."""
    certain, possible = [], []
    # An active but silent player needs a different answer from an idle app.
    blocked = [] if blocked is None else blocked
    for app in sound.playback_apps(st):
        try:
            roles = {str(st["_graph"].nodes[s["id"]]["info"]["props"].get("media.role", "")).lower()
                     for s in app["streams"]}
            if roles & {"communication", "phone", "notification", "alarm", "event"}:
                continue
            # Some players use PipeWire's default Music role for films too.
            # Never lower one of those or a browser without an explicit pick.
            # "mpv Media Player" to a person, "mpv" to itself.
            called = {name(word) for word in (app["app"], *app["_words"])}
            film = bool(roles & {"movie", "video"}) or bool(called & VIDEO) and "music" not in roles
            if not film and not called & (VIDEO | BROWSER):
                continue
            src = playback.route(st, app)
            level = sound.snapshot(st, app)
            if src.override:
                blocked.append(w.SET_MOVIE_PIN)
                continue
            if level.muted or level.level == 0:
                blocked.append(w.SET_MOVIE_MUTED)
                continue
            if level.level > 100:
                blocked.append(w.SET_NO_MOVE)
                continue
            current = next((d for d in st["devices"] if d["name"] == src.current.name), None)
            if not current or current["mute"] or current["volume"] == 0:
                blocked.append(w.SET_OUTPUT_MUTED)
                continue
            outputs = [src.current]
            # A display is a particularly useful alternative to the laptop in a movie.
            for dev in sorted(st["devices"], key=lambda d: d["type"] != "display"):
                if (dev["kind"] == "output" and dev["name"] != src.current.name and not dev["mute"]
                        and 0 < dev["volume"] <= 100 and dev["type"] in {"display", "speakers", "headset", "headphones"}):
                    outputs.append(playback.output(st, dev["name"]))
            matches = [p for p in playing if name(p.app) in called]
            left = matches[0].remaining if len(matches) == 1 else 0
            (certain if film else possible).append(Film(src, level, tuple(outputs), left, not film, bool(called & BROWSER)))
        except ERRORS:
            continue
    return certain or possible


def planned(key, value, change):
    return Step(key, value, change, "waiting")


def screen_steps(mode):
    if mode != "bed":
        state = awake.read()
        if state and state.seconds:
            yield Step("awake.hold", w.SET_EXISTING, state="kept")
        elif state and state.revision and state.ready:
            yield planned("awake.hold", w.SET_AWAKE, awake.Change(state, 0))
        else:
            yield Step("awake.hold", w.SET_UNAVAILABLE, state="failed")
    panel = backlight.message("status")
    if panel and not panel.ticket:
        target = {"movie": min(55, panel.level), "present": max(70, panel.level), "bed": min(25, panel.level)}[mode]
        raw = panel.target(target)
        if raw is not None and panel.percent(raw) != panel.level:
            yield planned("screen.backlight", w.SET_LIGHT.format(old=panel.level, new=panel.percent(raw)),
                          backlight.Change(panel, raw))
        else:
            yield Step("screen.backlight", w.SET_LEVEL.format(value=panel.level), panel)
    else:
        yield Step("screen.backlight", w.SET_EXISTING if panel else w.SET_NO_PANEL, state="kept")
    try:
        st = screen.read()
        warm = mode == "bed"
        if st.mode != "none":
            yield Step("screen.time", w.SET_EXISTING, state="kept")
        elif st.ready and not warm and not st.warm and not st.next_change:
            yield Step("screen.time", w.GLOW_ORIGINAL, st)
        elif st.revision and st.can_time:
            yield planned("screen.time", w.GLOW_LABEL.format(value=st.warmth) if warm else w.GLOW_ORIGINAL,
                          screen.Timed(st, "on" if warm else "off"))
        else:
            yield Step("screen.time", w.SET_UNAVAILABLE, state="failed")
    except ERRORS:
        yield Step("screen.time", w.SET_UNAVAILABLE, state="failed")
    try:
        state = quiet.read()
        if state.on:
            yield Step("notices.quiet", w.SET_ALREADY_QUIET, state="kept")
        else:
            yield planned("notices.quiet", w.SET_QUIET, state)
    except ERRORS:
        yield Step("notices.quiet", w.SET_UNAVAILABLE, state="failed")


def retime(item, minutes):
    """Preserve the observations the person saw, even for a typed duration."""
    def step(s):
        if isinstance(s.change, (awake.Change, backlight.Change, screen.Timed)):
            status = "waiting"
            if isinstance(s.change, screen.Timed):
                old = s.change.before
                if s.change.mode == "off" and not old.warm and old.next_change > time.time() + minutes * 60:
                    status = "ready"
            return replace(s, change=replace(s.change, minutes=minutes), state=status)
        return s
    return replace(item, minutes=minutes, steps=tuple(map(step, item.steps)),
                   note=battery_note(minutes) if item.mode != "bed" else "")


def movie_steps(film, output, minutes):
    source, level = film.source, film.level
    target = output or source.current
    # Cap the film only. Never raise an existing level or unmute an app.
    limit = min(55, level.level)
    if limit < level.level:
        yield planned("sound.set", w.SET_LIGHT.format(old=level.level, new=limit),
                      sound.Change(level, replace(level, level=limit)))
    else:
        yield Step("sound.set", w.SET_LEVEL.format(value=level.level), level)
    if target != source.current:
        yield planned("playback.move", target.label, playback.Move(source, target, minutes * 60))
    else:
        yield Step("playback.move", target.label, source)


def battery_note(minutes):
    ac, packs = battery.source()
    if packs and ac is not True:
        reading = battery.stats.battery_reading(packs)
        if reading.status == "Discharging" and reading.hours is not None:
            left = int(reading.hours * 60)
            if left < minutes + 5:
                return w.SET_CHARGE.format(span=battery.span(left))
    return ""


def choices(mode, minutes, joining=None):
    """One real question. Prefer choosing the source or destination over asking for a length."""
    live = players.playing()
    candidates, blocked = [], []
    if mode == "movie":
        if playback.available():
            try:
                candidates = films(mixer.read_state(), live, blocked)
            except ERRORS:
                blocked.append(w.SET_SOUND_UNAVAILABLE)
        else:
            blocked.append(w.SET_SOUND_UNAVAILABLE)
    film = candidates[0] if len(candidates) == 1 else None
    uncertain = bool(film and film.needs_choice)
    if not minutes and film and not film.browser and 5 <= film.minutes <= 350:
        minutes = min(360, (film.minutes + 9) // 5 * 5)
    usual = minutes or (150 if mode == "movie" else LENGTHS[mode][1])
    base = () if joining else tuple(screen_steps(mode))

    def prepare(n, selected=None, target=None):
        steps = base
        if selected:
            steps += tuple(movie_steps(selected, target, n))
        elif mode == "movie":
            explain = w.SET_NO_MOVE if candidates else blocked[0] if blocked else w.SET_PLAY_FIRST
            steps += (Step("playback.move", explain, state="kept" if candidates else "deferred"),)
        # A player must be independently identifiable. Leave the film and
        # any unrecognized browser tab out of the pause offers.
        background = tuple(p for p in live if mode != "movie" or
                           (name(p.app) not in VIDEO | BROWSER and
                            (not selected or name(p.app) != name(selected.source.app))))
        return retime(Changes(mode, n, steps, background, joining=joining), n)

    if len(candidates) > 1 or uncertain and len(film.outputs) == 1:
        options = [(f.source.app, prepare(usual, f)) for f in candidates[:2]]
        return w.SET_WHICH_FILM, options + [(w.SET_LEAVE_SOUND, prepare(usual))]
    if film and len(film.outputs) > 1:
        options = [(out.label, prepare(usual, film, out)) for out in film.outputs[:3]]
        if uncertain:
            options = options[:2] + [(w.SET_LEAVE_SOUND, prepare(usual))]
        return w.SET_WHICH_SOUND.format(app=film.source.app), options
    if not minutes:
        return w.SET_LENGTH[mode], [(playback.duration(n * 60), prepare(n, film)) for n in LENGTHS[mode]]
    return "", [("", prepare(minutes, film))]


class Routines(Cards):
    shortcuts = {"routine-status": ("routine.status", {}), "routine-sound": ("routine.sound", {}),
                 "scene-movie": ("routine.start", dict(mode="movie", minutes=0))}

    def __init__(self, command, push):
        super().__init__(command)
        self.push = push

    @property
    def label(self):
        return w.SET_NAMES[self.undo.mode]

    def active(self):
        if self.undo:
            self.undo = self.undo.remaining()
        return self.undo

    def recover(self):
        self.undo = changeset.current()
        return self.undo

    def intent(self, text):
        if text in {"check sound", "check the movie sound", "check movie sound", "i pressed play", "the movie is playing now"}:
            if (record := self.recover()) and record.mode == "movie":
                return "routine.sound", {}
        goal = intent(text)
        if goal and goal[0] == "routine.restore" and (mode := END.get(text.removeprefix("bro "))):
            record = self.recover()
            if record and record.mode != mode:
                return "routine.status", {}
            if not record and mode == "movie":
                return None
        return goal

    def plan(self, ability, mode="", minutes=0, player=""):
        if ability == "routine.menu":
            return dict(title=w.SET_CHOOSE, choices=[
                dict(id="routine-" + name, text=w.SET_NAMES[name], icon=icon)
                for name, icon in (("movie", "movie"), ("present", "presentation"), ("bed", "moon"))])
        if ability == "routine.start" and (mode not in LENGTHS or not 0 <= minutes <= awake.MAX_MINUTES):
            raise ValueError
        if record := self.recover():
            if ability == "routine.start" and record.until <= time.time():
                return self.offer_steps(mode, minutes)
            if ability == "routine.restore":
                return self.preview(record)
            if ability == "media.pause":
                # An ability can only select a player already offered on this checklist.
                matches = [p for p in self.options.values() if isinstance(p, Pause) and p.receipt == record
                           and p.player and p.player.app.casefold() == player.casefold()]
                if len(matches) == 1:
                    return self.preview(matches[0])
                return dict(title=w.SET_PAUSE_MISSING)
            if ability == "media.resume":
                buttons = []
                for key, mark in record.pauses().items():
                    try:
                        if now := changeset.held(key, mark):
                            buttons.append(self.button(now.app, Pause(None, record, key=key), "wave-sine"))
                    except ERRORS:
                        continue
                if len(buttons) == 1:
                    return self.preview(self.options[buttons[0]["id"]])
                return dict(title=w.SET_RESUME_WHICH if buttons else w.SET_PAUSE_MISSING, choices=buttons)
            if (ability == "routine.sound" and record.mode == "movie" and record.until > time.time()
                    and not record.proofs.keys() & {"sound.set", "playback.move"}):
                return self.offer_steps("movie", max(1, (record.until - int(time.time())) // 60), record)
            view = self.result(record, changeset.status(record))
            if ability == "routine.start" and mode != record.mode:
                view.update(body=w.SET_DIFFERENT.format(name=w.SET_NAMES[record.mode]))
            return view
        if ability != "routine.start":
            return dict(title=w.SET_NONE, choices=[dict(id="routines", text=w.SET_MENU, icon="clock")])
        return self.offer_steps(mode, minutes)

    def offer_steps(self, mode, minutes, joining=None):
        question, options = choices(mode, minutes, joining)
        first = options[0][1]
        if not joining and not any(s.state == "waiting" for _, c in options for s in c.steps):
            # No timer can be set. Asking how long would serve no purpose.
            return self.result(Receipt.begin(first), [s.row() for s in first.steps], note=first.note)
        if not question:
            if joining and not any(s.state == "waiting" for s in first.steps):
                return self.result(joining, changeset.status(joining) + [s.row() for s in first.steps], offers=first.offers)
            return self.preview(first)
        label = w.SET_NAMES[mode]
        asking_length = question in w.SET_LENGTH.values()
        if not asking_length and not joining:
            label = w.SET_TIMED_NAME.format(name=label, length=battery.span(first.minutes))
        return dict(eyebrow=label, title=question, body=self.intro(first),
                    choices=[self.button(label, change, "clock" if asking_length else "wave-sine")
                             for label, change in options], command="" if joining else command(mode, minutes))

    def reply(self, text):
        if not self.options or not all(isinstance(c, Changes) for c in self.options.values()):
            return None
        if len({c.minutes for c in self.options.values()}) > 1:
            if minutes := awake.length_in_minutes(text.removeprefix("for ")):
                return self.preview(retime(next(iter(self.options.values())), minutes))
            return None
        # "On the TV" or "my headphones" can stand for exactly one visible
        # output. Never read a word in a longer sentence as a choice.
        match = re.fullmatch(r"(?:(?:on|through|use|play it on|send it to) )?(?:(?:the|my) )?([a-z]+)", text)
        if match and (types := mixer.TYPE_WORDS.get(match[1])):
            outputs = []
            selecting_output = False
            for item in self.options.values():
                for step in item.steps:
                    if isinstance(step.change, playback.Move):
                        selecting_output = True
                        outputs.append((step.change.to, item))
                    elif isinstance(step.change, playback.Route):
                        outputs.append((step.change.current, item))
            if selecting_output:
                matches = [item for device, item in outputs if device.form in types]
                if len(matches) == 1:
                    return self.preview(matches[0])
        return None

    def intro(self, item):
        if item.joining:
            return w.SET_SOUND_UNTIL.format(end=awake.end(item.joining.until))
        return w.SET_INTRO[item.mode]

    def sample(self, item):
        if isinstance(item, Receipt):
            return dict(title=w.SET_UNDO.format(name=w.SET_NAMES[item.mode]), body=w.SET_MANUAL,
                        command=w.SET_RESTORE)
        if isinstance(item, Pause):
            if not item.player:
                return dict(title=w.SET_RESUME, body=w.SET_RESUME_LINE)
            return dict(title=w.SET_PAUSE.format(app=item.player.app), body=w.SET_PAUSE_LINE)
        if item.joining:
            return dict(title=w.SET_LABELS["playback.move"], body=self.intro(item), checklist=[s.row() for s in item.steps])
        length = playback.duration(item.minutes * 60)
        return dict(title=w.SET_START.format(name=w.SET_NAMES[item.mode], length=length), body=self.intro(item),
                    checklist=[s.row() for s in item.steps], command=command(item.mode, item.minutes))

    def preview(self, item):
        if isinstance(item, Receipt):
            label = w.PUT_BACK
        elif isinstance(item, Pause):
            label = w.SET_PAUSE.format(app=item.player.app) if item.player else w.SET_RESUME
        else:
            label = w.SET_GO
        return self.offer(item, **self.sample(item), confirm=label)

    def result(self, record, rows, *, undo=False, offers=(), note="", code=""):
        self.undo = record if record.proofs else None
        failed = {}
        for row in rows:
            if row["state"] == "failed":
                failed.setdefault(row.get("reason", "unavailable"), []).append(row["title"].lower())
        title = w.SET_RESULT[record.mode].format(end=awake.end(record.until))
        timed = self.undo and record.until > time.time() and set(record.proofs).difference(changeset.PAUSES)
        if undo:
            title = w.SET_SOME_BACK if failed else w.SET_RETURNED
        elif not timed and record.pauses():
            title = w.SET_STILL_PAUSED
        elif not timed:
            title = w.SET_NOT_SET
        elif failed:
            title = w.SET_SOME.format(end=awake.end(record.until))
        buttons = []
        if offers and self.undo and len(record.pauses()) < len(changeset.PAUSES):
            owners = {value.split("/")[0] for value in record.pauses().values()}
            names = [p.app.casefold() for p in offers]
            offered = tuple(p for p in offers if p.owner not in owners and names.count(p.app.casefold()) == 1)
            for player in offered[:2]:
                action = Pause(player, record, tuple(p for p in offered if p != player))
                buttons.append(dict(self.button(w.SET_PAUSE.format(app=player.app), action, "wave-sine"), footer=True))
        if self.undo:
            buttons.append(dict(self.button(w.PUT_BACK, record, "undo"), footer=True))
        if (timed and not undo and record.mode == "movie" and not record.proofs.keys() & {"sound.set", "playback.move"}
                and not any(row["ability"] == "playback.move" and row["state"] in ("ready", "kept") for row in rows)):
            buttons.append(dict(id="routine-sound", text=w.SET_AUDIO_CHECK, icon="wave-sine", footer=True))
        view = dict(title=title, eyebrow=w.SET_NAMES[record.mode], kind="result", checklist=rows, choices=buttons,
                    body=note, command=w.SET_RESTORE if undo else code or w.SET_CHECK)
        if failed:
            issues = [w.SET_ISSUE[reason].format(steps=w.join_names(names)) for reason, names in failed.items()]
            view.update(spoken=" ".join([title, *issues]), partial=True)
        if timed and not undo:
            view.update(deadline=record.until, deadlineAction="routine-status")
        return view

    def commit(self, item):
        if isinstance(item, Pause):
            old = item.receipt
            if old != changeset.current():
                return dict(title=w.SET_OLD)
            try:
                proofs = dict(old.proofs)
                if item.player:
                    key = next(key for key in changeset.PAUSES if key not in proofs)
                    proofs[key] = changeset.pause(item.player)
                else:
                    changeset.restore(item.key, proofs.pop(item.key))
                record = replace(old, proofs=proofs)
                record.save()
            except ERRORS:
                row = changeset.failure(item.key, item.player, old.proofs.get(item.key) if not item.player else None)
                return self.result(old, changeset.status(old) + [row], offers=item.others)
            return self.result(record, changeset.status(record), offers=item.others)

        undo = isinstance(item, Receipt)

        def progress(record, rows):
            if self.push:
                self.push(dict(checklist=dict(title=w.SET_RETURNING if undo else w.SET_NAMES[record.mode],
                                               body=w.SET_MANUAL if undo else self.intro(item), checklist=rows)))

        try:
            record, rows = changeset.perform(item, progress)
        except ERRORS:
            if not undo and not item.joining:
                return dict(title=w.SET_START_OVER, choices=[dict(id="routine-" + item.mode, text=w.RETRY, icon="restore")])
            return dict(title=w.SET_OLD, choices=[dict(id="routine-status", text=w.RETRY, icon="restore")])
        if undo:
            return self.result(record, rows, undo=True)
        if item.joining:
            joined = {row["ability"] for row in rows}
            rows = [r for r in changeset.status(item.joining) if r["ability"] not in joined] + rows
        return self.result(record, rows, offers=item.offers, note=item.note,
                           code="" if item.joining else command(item.mode, item.minutes))


Routines.shortcuts.update({"routine-" + m: ("routine.start", dict(mode=m, minutes=0)) for m in LENGTHS})
Routines.shortcuts["routines"] = "routine.menu", {}
