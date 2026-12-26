"""One collection of checked changes. Each owner still decides if its own return is safe."""
from dataclasses import dataclass, field, replace
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import stat
import time

from notices import quiet
from readings import clock
import awake
import backlight
import mixer
import playback
import players
import private_json
import screen
import sound
import words as w


ERRORS = (OSError, ValueError, TypeError, KeyError, IndexError, OverflowError, quiet.Error, screen.afterglow.Stop,
          mixer.MixerError, players.Unavailable)
MODES = ("movie", "present", "bed")
KEYS = ("awake.hold", "screen.backlight", "screen.time", "notices.quiet", "sound.set", "playback.move", "media.pause")
PAUSES = ("media.pause", *(f"media.pause/{n}" for n in range(2, 9)))


@dataclass(frozen=True)
class Step:
    ability: str
    value: str
    change: object = None
    state: str = "ready"

    def row(self, state=None):
        ability = self.ability.partition("/")[0]
        return dict(ability=ability, title=w.SET_LABELS[ability], value=self.value, state=state or self.state)


def problem(key, reason="unknown"):
    return dict(Step(key, w.SET_FAILURE[reason], state="failed").row(), reason=reason)


@dataclass(frozen=True)
class Changes:
    ability = "routine.start"
    mode: str
    minutes: int
    steps: tuple
    offers: tuple = ()
    note: str = ""
    joining: "Receipt | None" = None
    expires: float = field(default_factory=lambda: clock() + 45)


@dataclass(frozen=True)
class Receipt:
    ability = "routine.restore"
    mode: str
    token: str
    until: int
    # A proof is a return ticket or a fingerprint of a specific owner's reply.
    # No serialized programs, media titles, device names or editable steps.
    proofs: dict
    # A failed step must stay visible after a restart, but it never grants
    # authority to put anything back. Retain only the ability ID and outcome.
    failed: dict = field(default_factory=dict)

    @classmethod
    def begin(cls, change):
        return cls(change.mode, secrets.token_hex(12), int(time.time()) + change.minutes * 60, {})

    def save(self):
        private_json.write(path(), vars(self))

    def pauses(self):
        return {k: v for k, v in self.proofs.items() if k in PAUSES}

    def remaining(self):
        if self.until > time.time():
            return self
        # A pause made by hand never starts playing at the end of a timer.
        paused = self.pauses()
        if paused and self.until + 3600 > time.time():
            return replace(self, proofs=paused, failed={})
        return None


def path():
    runtime = Path(os.environ.get("XDG_RUNTIME_DIR", ""))
    meta = runtime.lstat()
    if (not runtime.is_absolute() or not stat.S_ISDIR(meta.st_mode) or meta.st_uid != os.getuid()
            or meta.st_mode & 0o077):
        raise PermissionError
    return runtime / "bros-bigbro-scene.json"


def valid_mark(key, value):
    if key == "sound.set":
        return re.fullmatch(r"[0-9a-f]{64}/[0-9a-f]{64}/[1-9][0-9]{0,2}/[1-9][0-9]?", value)
    if key == "playback.move":
        return re.fullmatch("[0-9a-f]{16}", value)
    if key in PAUSES:
        return re.fullmatch(players.UNIQUE.pattern + r"/[0-9a-f]{64}/[0-9]{1,19}", value)
    return key in KEYS and re.fullmatch("[0-9a-f]{64}", value)


def saved():
    try:
        item = Receipt(**private_json.read(path()))
        if isinstance(item.failed, list):
            # A running timer from the first checklist only listed failed IDs.
            item = replace(item, failed=dict.fromkeys(item.failed, "unknown"))
        if (item.mode in MODES and re.fullmatch("[0-9a-f]{24}", item.token)
                and type(item.until) is int and 0 < item.until <= int(time.time()) + 86400
                and isinstance(item.proofs, dict) and item.proofs
                and isinstance(item.failed, dict) and len(item.failed) <= len(KEYS)
                and all(key in KEYS and key not in item.proofs and reason in w.SET_FAILURE
                        for key, reason in item.failed.items())
                and all(valid_mark(key, value) for key, value in item.proofs.items())):
            return item
    except ERRORS:
        pass
    return None


def current():
    record = saved()
    return record and record.remaining()


def fingerprint(*parts):
    return hashlib.sha256(json.dumps(parts, sort_keys=True, allow_nan=False).encode()).hexdigest()


def proof(value):
    if isinstance(value, awake.Timer):
        return fingerprint(value.revision, value.ticket)
    if isinstance(value, backlight.Panel):
        return fingerprint(value.ticket, value.until, value.previous, value.raw, value.maximum)
    if isinstance(value, screen.Reading):
        return fingerprint(value.mode, value.until, value.revision, value.settings)
    if isinstance(value, quiet.Status):
        return fingerprint(value.on, value.until, value.revision)
    raise ValueError


def silent(*args):
    return ""


def checked(view):
    if view.get("kind") != "result":
        raise ValueError


def lower_level(change, receipt):
    # Mixer owns the volume. Arrange an independent, one-shot return before
    # lowering it. A timer that could not be armed must never leave a new level.
    before, after = change.before, change.after
    if before.kind != "app" or before.muted or not 0 < after.level < before.level <= 100:
        raise ValueError
    tag = fingerprint(before.key, before.nodes[0][2])
    nodes = fingerprint([n[:2] for n in before.nodes])
    mark = f"{tag}/{nodes}/{before.level}/{after.level}"
    if os.getenv("HYPRBRO_TEST_SANDBOX") and not os.getenv("MIXER_SYSTEMD_RUN"):
        raise ValueError
    when = time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime(receipt.until))
    cmd = [mixer.tool("MIXER_SYSTEMD_RUN", "systemd-run"), "--user", "--unit=bros-bigbro-level-" + receipt.token,
           "--on-calendar=" + when, "--timer-property=AccuracySec=1s", "--collect", "--", "/usr/bin/python3", "-ISB",
           str(Path(__file__).with_name("session.py")), "return-level", receipt.token]
    if mixer.run(cmd, 5).returncode:
        raise ValueError
    try:
        replace(receipt, proofs={**receipt.proofs, "sound.set": mark}).save()
        checked(sound.Levels(silent, None).commit(change))
    except ERRORS:
        receipt.save()
        stop_level(receipt)
        raise
    return mark


def stop_level(receipt):
    if not os.getenv("HYPRBRO_TEST_SANDBOX") or os.getenv("MIXER_SYSTEMCTL"):
        mixer.stop_timer({"unit": "bros-bigbro-level-" + receipt.token})


def level_state(mark):
    tag, nodes, previous, applied = mark.split("/")
    previous, applied = int(previous), int(applied)
    if not 0 < applied < previous <= 100:
        raise ValueError
    st = mixer.read_state()
    # A route can already have returned. Compare node serials and volume
    # independently of the output. Never write to a replacement stream.
    matches = [app for app in st["apps"] if app["kind"] == mixer.PLAYBACK
               and fingerprint(app["app"], app["wp_key"]) == tag]
    if len(matches) != 1:
        return None
    app, = matches
    if not app["streams"]:
        memory = app["remembered"] or {}
        if memory.get("level") != applied or memory.get("mute"):
            return None
        live = None
    else:
        live = sound.snapshot(st, app)
        if live.level != applied or live.muted or fingerprint([n[:2] for n in live.nodes]) != nodes:
            return None
    return st, app, live, previous


def return_level(mark):
    if not (match := level_state(mark)):
        return False
    st, app, live, previous = match
    if live:
        checked(sound.Levels(silent, None).commit(sound.Change(live, replace(live, level=previous), True)))
    else:
        reply = mixer.op_app_level(st, app["app"], previous)
        if not reply.get("ok") or (mixer.memory_of(app["wp_key"]) or {}).get("level") != previous:
            raise ValueError
    return True


def expire_level(token):
    # The transient user timer has exactly one operation. A canceled, stale
    # or premature call cannot load an arbitrary target or change any device.
    record = saved()
    if not record or record.token != token or record.until > time.time() or "sound.set" not in record.proofs:
        return 0
    try:
        # Mixer can return a timed route at this very second. Wait until
        # the links settle, then consume only this ticket, once.
        with mixer.route_lock():
            if record == saved():
                marks = dict(record.proofs)
                return_level(marks.pop("sound.set"))
                if record == saved():
                    replace(record, proofs=marks).save()
    except ERRORS:
        return 1
    return 0


def check_output(st, app, target):
    # The destination may have disappeared or the volume changed while the
    # timer was being armed. Recheck inside Mixer's own last review.
    levels = sound.snapshot(st, app)
    playback.require(not levels.muted and 0 < levels.level <= 55)
    playback.require(any(d["name"] == target and d["kind"] == "output" and
                         not d["mute"] and 0 < d["volume"] <= 100 for d in st["devices"]))


def run(step, receipt):
    """Use the same typed changes and checked owner calls as the individual cards."""
    change = step.change
    remaining = receipt.until - int(time.time())
    if remaining <= 0:
        raise ValueError
    if isinstance(change, awake.Change):
        owner = awake.Awake(silent)
        checked(owner.commit(change, until=receipt.until))
        return proof(owner.undo.before)
    if isinstance(change, backlight.Change):
        view = backlight.apply(change, deadline=receipt.until)
        checked(view)
        return proof(view["receipt"].before)
    if isinstance(change, screen.Timed):
        owner = screen.Screen(silent)
        checked(owner.commit(change, until=receipt.until))
        return proof(owner.undo.before)
    if isinstance(change, quiet.Status):
        return proof(quiet.hold(change, receipt.until))
    if isinstance(change, playback.Move):
        owner = playback.Playback(silent)
        checked(owner.commit(replace(change, seconds=remaining), clock() + 45, guard=check_output))
        ident, = owner.receipts
        return ident
    if isinstance(change, sound.Change):
        return lower_level(change, receipt)
    raise ValueError


def pause(item):
    paused = players.apply(item)
    if not paused or paused.playing:
        raise ValueError
    return f"{paused.owner}/{paused.track}/{paused.position}"


def held(key, mark):
    """Match a live owner to the return ticket. Never equate a matching percentage with ownership."""
    if key == "playback.move":
        return next((r for r in mixer.load_overrides() if r["id"] == mark and r["kind"] == mixer.PLAYBACK), None)
    if key == "sound.set":
        return level_state(mark)
    if key in PAUSES:
        owner, track, position = mark.split("/")
        now = players.inspect(owner)
        if now.playing or now.track != track or abs(now.position - int(position)) > 250_000:
            return None
        return now
    if key == "awake.hold":
        now = awake.read()
    elif key == "screen.backlight":
        now = backlight.message("status")
    elif key == "screen.time":
        now = screen.read()
    elif key == "notices.quiet":
        now = quiet.read()
    else:
        raise ValueError
    if not now:
        raise ValueError
    if proof(now) == mark and (now.ticket if isinstance(now, (awake.Timer, backlight.Panel)) else now.until):
        return now


def status(record):
    rows = []
    for key, mark in record.proofs.items():
        try:
            now = held(key, mark)
            if not now:
                rows.append(Step(key, w.SET_KEPT, state="kept").row())
                continue
            if key == "awake.hold":
                value = w.SET_AWAKE
            elif key == "screen.backlight":
                value = w.SET_LEVEL.format(value=now.level)
            elif key == "screen.time":
                value = w.GLOW_LABEL.format(value=now.warmth) if now.warm else w.GLOW_ORIGINAL
            elif key == "notices.quiet":
                value = w.SET_QUIET
            elif key == "playback.move":
                st = mixer.read_state()
                if not mixer.still_ours(st, now):
                    rows.append(Step(key, w.SET_KEPT, state="kept").row())
                    continue
                value = playback.output(st, now["device"]).label
            elif key == "sound.set":
                value = w.SET_LEVEL.format(value=mark.rsplit("/", 1)[1])
            else:
                value = w.SET_PAUSED.format(app=now.app)
            rows.append(Step(key, value, state="done").row())
        except ERRORS:
            rows.append(problem(key))
    rows.extend(problem(key, reason) for key, reason in record.failed.items())
    return sorted(rows, key=lambda row: KEYS.index(row["ability"]))


def restore(key, mark):
    """True means verified. False means another choice won. Errors stay retryable."""
    if key == "playback.move":
        with mixer.route_lock(wait=False):
            if not held(key, mark):
                return False
            return mixer.op_expire(mark, "back").get("status") == "ended"
    if key == "sound.set":
        return return_level(mark)
    now = held(key, mark)
    if not now:
        return False
    if key == "awake.hold":
        checked(awake.Awake(silent).commit(awake.Change(now, 0)))
    elif key == "screen.backlight":
        checked(backlight.apply(backlight.Change(now, now.previous, undo=True)))
    elif key == "screen.time":
        checked(screen.Screen(silent).commit(screen.Timed(now, "none")))
    elif key == "notices.quiet":
        quiet.resume(now)
    elif key in PAUSES:
        return bool(players.apply(now))
    return True


def unchanged(change):
    """A green check for a step that needed no write still needs a current reading."""
    if isinstance(change, backlight.Panel):
        return backlight.message("status") == change
    if isinstance(change, screen.Reading):
        return screen.read() == change
    if isinstance(change, screen.Timed):
        return screen.read() == change.before
    if isinstance(change, sound.Level):
        return sound.reread(mixer.read_state(), change) == change
    if isinstance(change, playback.Route):
        return playback.inspect(mixer.read_state(), change.app) == change
    raise ValueError


def failure(key, change, mark=None):
    """A failed write is only a known refusal if we can still see the earlier choice."""
    try:
        if mark:
            same = held(key, mark)
        elif isinstance(change, awake.Change):
            now = awake.read()
            same = now and not now.ticket and not now.seconds
        elif isinstance(change, backlight.Change):
            now = backlight.message("status")
            same = now and not now.ticket and (now.maximum, now.raw) == (change.before.maximum, change.before.raw)
        elif isinstance(change, quiet.Status):
            same = not quiet.read().on
        elif isinstance(change, players.Player):
            same = players.inspect(change.owner) == change
        else:
            before = (change.source if isinstance(change, playback.Move) else
                      change.before if isinstance(change, sound.Change) else change)
            same = unchanged(before)
        if same:
            return problem(key, "refused")
    except ERRORS:
        pass
    return problem(key)


def perform(request, progress):
    """Keep verified steps on a partial failure. Only failed returns stay in the record."""
    undo = isinstance(request, Receipt)
    if undo:
        receipt = request
        if receipt != current():
            raise ValueError
        receipt = replace(receipt, failed={})
        steps = tuple(Step(key, w.SET_RETURNING, state="waiting") for key in reversed(receipt.proofs))
    else:
        previous = current()
        if previous and previous.until <= time.time() and not request.joining:
            # Starting a new evening must not resume a player from yesterday.
            previous = None
        if request.expires <= clock() or request.joining != previous:
            raise ValueError
        if not previous and (old := saved()) and old.until <= time.time() and "sound.set" in old.proofs:
            # A new request can arrive just before the scheduled callback.
            # Finish the due return before replacing the only receipt for it.
            if expire_level(old.token):
                raise ValueError
        receipt = request.joining or Receipt.begin(request)
        if request.joining and any(step.ability in receipt.proofs for step in request.steps):
            raise ValueError
        retrying = {step.ability for step in request.steps}
        receipt = replace(receipt, failed={k: v for k, v in receipt.failed.items() if k not in retrying})
        receipt.save()
        steps = request.steps
    rows = [s.row() for s in steps]
    for i, step in enumerate(steps):
        if step.state == "ready":
            try:
                if not unchanged(step.change):
                    rows[i] = dict(step.row("kept"), value=w.SET_KEPT)
            except ERRORS:
                rows[i] = problem(step.ability)
            continue
        if step.state != "waiting":
            continue
        rows[i] = step.row("working")
        progress(receipt, list(rows))
        try:
            marks = dict(receipt.proofs)
            if undo:
                done = restore(step.ability, marks.pop(step.ability))
                if step.ability == "sound.set":
                    stop_level(receipt)
                rows[i] = dict(step.row("done" if done else "kept"), value=w.SET_BACK if done else w.SET_KEPT)
            else:
                if step.ability == "playback.move" and any(
                        s.ability == "sound.set" and row["state"] == "failed" for s, row in zip(steps, rows)):
                    # Never send full-volume sound to headphones after a failed cap.
                    raise ValueError
                marks[step.ability] = run(step, receipt)
                rows[i] = step.row("done")
            receipt = replace(receipt, proofs=marks)
            receipt.save()
        except ERRORS:
            rows[i] = failure(step.ability, step.change, request.proofs[step.ability] if undo else None)
    if not undo and receipt.proofs:
        failed = {r["ability"]: r.get("reason", "unavailable") for r in rows
                  if r["state"] == "failed" and r["ability"] not in receipt.proofs}
        if failed:
            receipt = replace(receipt, failed=receipt.failed | failed)
            receipt.save()
    return receipt, rows
