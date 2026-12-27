"""Little Bro's speech director for the desktop and the plugin-free outing: events in, one bubble out.

It joins the rules (speech.py), the drawing and berth (bubble.py) and a companion surface (companion.py) to the
session in desktop.py. The session reports what happened (a clip finished, he woke from a doze, a window
opened) and what the world looks like; this module decides whether he speaks, picks the row, keeps the berth
reserved, runs the timeline and clears the bubble the moment anything is unsafe.

The timeline of one line (SPEECH-PRISM "A thought in two bubbles", paced arrival, Still under Reduced motion):

    reserve the union of all pages, wait 400 ms of clear berth
    page 1: form and reveal in at most 1.2 s, hold min(9 s, max(3.5 s, 1.5 s + words / 2.5)), fade out 150 ms
    120 ms with nothing on screen
    page 2: the same. A `gap-then` row waits here for its Then emote to finish
    the Then emote starts as the last bubble leaves

Every veto clears at once: focus loss, lock or output sleep, a game, Talk Off, his moving, the pointer
or the window geometry taking the berth. Nothing is retried after a veto or an expiry.
"""
from dataclasses import dataclass, field
import datetime
import math
from pathlib import Path

import bubble
import climb
from bruddy_settings import DESKTOP_PET
from companion import Companion
import speech

CLEARANCE = 0.4        # a berth must stay clear this long before the first frame
FADE = 0.15
CLEAR_BEAT = 0.12      # nothing on screen between two pages
MOVE_TOLERANCE = 6     # px his anchor may drift before the bubble is dropped
THEN_PATIENCE = 2.0    # seconds past a Then clip's length to wait for it before giving up


@dataclass
class Line:
    choice: object
    shown: list                    # [(text, hold)] pages that will show
    plates: list
    placement: object
    point: tuple
    steps: list = field(default_factory=list)   # [(at, kind, arg)] sorted by time
    window_plan: climb.Plan | climb.Inspection | None = None
    then_started: bool = False
    then_done: float | None = None
    waiting: str | None = None     # the Then clip a gap-then pair is waiting on
    awaiting: bool = False
    give_up: float = 0.0
    frame: str = "blank"
    frames: dict = field(default_factory=dict)
    settled: object = None
    settled_page: int | None = None


def deck_on(deck):
    """The Deck a line may name: the one that is on, while its own pictures are up. Behind somebody's own picture
    he can't see its sun or its rabbit, so he has nothing to say about them."""
    if not isinstance(deck, dict) or (deck.get("_resolved") or {}).get("wallpaper_pick"):
        return None
    return deck.get("name")


class Talk:
    def __init__(self, session, speaker, directory, *, wall=None):
        self.session = session
        self.speaker = speaker
        self.directory = Path(directory)
        self.companion = Companion(session.selector, self.directory)
        self.wall = wall or datetime.datetime.now
        self.desktop_guard = None
        self.watched = None
        self.env = None
        self.name = DESKTOP_PET
        self.pending = None            # (family, ctx, expires)
        self.reserved = None           # (Line, since)
        self.line = None
        self.here = False
        self.deadline = None
        self.cache = {}
        self.reduced = False
        self.style = bubble.STYLES[0]
        self.restyle = False

    # -- what the session tells it ------------------------------------------------------------------------

    @property
    def active(self):
        return self.line is not None or self.reserved is not None

    @property
    def fileno_owner(self):
        return self.companion.stdout

    def configure(self, talk, speaker_name, motion, style=bubble.STYLES[0]):
        old = self.style, self.name
        self.style = style
        self.speaker.set_level(talk)
        self.name = DESKTOP_PET if speaker_name == "on" else None
        if self.active and self.reduced != (motion == "reduced"):
            self.clear("motion")
        self.reduced = motion == "reduced"
        if self.active and old != (self.style, self.name):
            self.restyle = True
        if self.speaker.level == 0:
            self.clear("off")

    def watch(self, box, shell, bounds, pointer):
        """The window he sits in, what the shell covers, the output and the pointer, as of this poll."""
        self.env = {"box": tuple(box), "shell": list(shell or ()), "bounds": tuple(bounds), "pointer": pointer}

    def desktop(self, guard):
        """Only use geometry on the output containing the current support."""
        self.desktop_guard = guard
        old = self.env
        self.env = None
        s = self.session
        if self.speaker.level and s.world and not s.menu[0]:
            world = s.world
            snap = world.snapshot
            if (snap.get("speech_clear") is True and not any(w.get("fullscreen") for w in world.windows)
                    and s.events_allowed and world.shell is not None):
                anchor = (world.monitor["id"], snap.get("focus"))
                if old and old.get("anchor") != anchor:
                    self.clear("focus")
                self.watch(world.bounds, world.shell, world.bounds, None)
                self.env["anchor"] = anchor
                self.env["windows"] = world.windows
                if self.pending and (plan := self.pending[1].get("window_plan")) and not climb.valid(s, plan):
                    self.pending[1].pop("window_plan")  # ordinary commentary is still possible
        if not self.env:
            if old or self.active or self.pending:
                self.clear("occupied")
            self.here = False
            self.speaker.forget_completions()

    def released(self, now):
        if self.desktop_guard and self.present() and self.speaker.level:
            # Both are first-party input cues, not animation qualifications.
            self.speaker.completions.update(held=now, touch_ends=now)
            self.offer("kindness", {}, now)

    def completed(self, name, now):
        self.speaker.completed(name, now)
        if self.line and self.line.waiting == name and self.line.then_done is None:
            self.line.then_done = now
        if name == "camp_idle" and not self.desktop_guard:
            self.offer("idle", {}, now)

    def performed(self, moment, now):
        """A stretch, a trick or a trip with his board is over. He only speaks of it when he has a line for that very
        moment."""
        self.speaker.completed(moment, now)
        if any(moment in row.after for row in self.speaker.bank.rows):
            self.offer("idle", {}, now)

    def doze_woke(self, now, short=False):
        self.speaker.completed("doze", now)
        self.offer("doze_wake", {"short": short}, now)

    def window_opened(self, now, opens_right=False, address=None):
        self.offer("window_open", {"opens_right": bool(opens_right), "window_plan": climb.bind(self.session, address)}, now)

    def offer(self, family, ctx, now):
        """A moment he might speak at. Lower rank wins; he never interrupts a visible line."""
        if self.speaker.level == 0 or self.active:
            return
        if self.pending:
            held = speech.RANK[self.pending[0]]
            if speech.RANK[family] > held:
                return
        self.pending = (family, ctx, now+speech.LIFETIME)

    def event_surface(self):
        """A status line from the companion binary: lock or output sleep clears the bubble at once."""
        alive = self.companion.event()
        if not alive or self.companion.hidden:
            self.clear("surface")

    # -- clearing -----------------------------------------------------------------------------------------

    def clear(self, reason=""):
        """Take the bubble down now, with no animation, and forget anything waiting."""
        self.line = self.reserved = self.pending = None
        self.cache = {}
        self.companion.close()
        self.watch_bubble(None)
        self.restyle = False
        self.deadline = None

    # -- placement ----------------------------------------------------------------------------------------

    def watch_bubble(self, canvas):
        """Reserve the union of both pages, padding and tail during a sampled visit."""
        register = getattr(self.desktop_guard, "bubble", None)
        if not register:
            return True
        if canvas and (not self.env.get("windows") or self.session.inside_mode == "edges"):
            canvas = None
        if self.watched == canvas:
            return True
        self.watched = None
        if not register(canvas):
            return False
        self.watched = canvas
        return True

    def _placement(self, plates):
        session, env = self.session, self.env
        contact = session.contact
        if not (env and contact):
            return None
        shell = env["shell"]
        if contact.home == "column":
            # Include the granted half-tile on each side of the measured
            # center span. A wide plate must never spill into the chat.
            pad = session.world.canvas[0]/2
            left, right = contact.span
            x, y, w, h = env["bounds"]
            box = next((w["box"] for w in session.world.windows if w["id"] == contact.window), None)
            if not box:
                return None
            top, bottom = box[1]+box[3]*.10+8, box[1]+box[3]*.98-8
            shell = [*shell, (x, y, left-pad-x, h), (right+pad, y, x+w-right-pad, h),
                     (x, y, w, top-y), (x, bottom, w, y+h-bottom)]
        return bubble.place(plates, contact.point, session.height, env["box"], shell, env["bounds"],
                            env["pointer"], contact.facing, desktop=env.get("desktop"),
                            density=round(session.world.monitor["scale"]*120)/120)

    def fits(self, bubbles):
        key = tuple(bubbles)
        if key not in self.cache:
            density = round(self.session.world.monitor["scale"]*120)/120
            widths = ((bubble.DESKTOP_WIDTH, 220, bubble.GUTTER_WIDTH)
                      if self.desktop_guard else (bubble.GUTTER_WIDTH,))
            for width in widths:
                plates = [bubble.plan(text, self.name, style=self.style, density=density,
                                      max_width=width) for text in key]
                placement = None if None in plates else self._placement(plates)
                if placement:
                    break
            self.cache[key] = (plates, placement) if placement else None
        return self.cache[key] is not None

    def present(self):
        s = self.session
        if self.desktop_guard and (not s.contact or s.contact.gap or s.contact.lean or s.peek
                                   or s.waiting_for_camp or s.pending_world):
            return False
        return bool(s.contact and s.surface_visible and not s.suppressed and s.world and self.env
                    and s.events_allowed and not s.sleeping)

    def veto(self):
        """Why the bubble must go now, or None."""
        s, line = self.session, (self.line or (self.reserved[0] if self.reserved else None))
        if self.speaker.level == 0:
            return "off"
        if not self.present():
            return "absent"
        if not self.companion.alive or self.companion.hidden:
            return "surface"
        if line is None:
            return None
        motion = s.animation
        riding = (self.desktop_guard and s.contact.home and s.contact.route == "ride"
                  and (not motion or (motion.name == "wander" and motion.passage.name == "ride")))
        if not riding:
            if (not self.desktop_guard and not s.contact.camp) or math.dist(s.contact.point, line.point) > MOVE_TOLERANCE:
                return "moved"
            if motion and not ((line.then_started and motion.then == line.choice.then) or self.overlay(motion.name)):
                return "moved"
        # The hat, power or stage may change during clearance or the reading hold.
        if (line.choice.then and not line.then_started
                and not s.can_play(line.choice.then, line.choice.row.family, line.window_plan)):
            return "then"
        placement = self._placement(line.plates)
        if placement is None:
            return "berth"
        if riding and line.point != s.contact.point:
            # The existing frames, including their tails, may only translate.
            # Recheck the whole berth against the current guard before moving.
            dy = s.contact.y-line.point[1]
            x, y, w, h = line.placement.canvas
            if (line.point[0] != s.contact.x or abs(dy) > s.height*.4 or
                    placement.side != line.placement.side or placement.canvas != (x, y+dy, w, h)):
                return "berth"
            ox, oy = s.world.bounds[:2]
            if not self.watch_bubble(placement.canvas):
                return "terrain"
            self.companion.show(line.frame, x-ox, y+dy-oy)
            line.point, line.placement = s.contact.point, placement
        elif placement.canvas != line.placement.canvas:
            return "berth"
        return None

    @staticmethod
    def overlay(name):
        from moves import is_overlay
        return is_overlay(name)

    # -- the timeline -------------------------------------------------------------------------------------

    def _schedule(self, line, index, start):
        """Steps for page `index` beginning at `start`. A page that follows is scheduled when this one leaves."""
        steps, last = line.steps, index == len(line.shown)-1
        frames = speech.arrival(line.shown[index][0], line.choice.delivery, self.reduced)
        for k, (at, visible) in enumerate(frames):
            name = f"p{index}_{k}"
            line.frames[name] = (index, at, visible, 1.)
            steps.append((start+at, "show", name))
        full = start+frames[-1][0]
        leave = full+line.shown[index][1]
        paired = len(line.shown) > 1
        gap = line.choice.gap_then and paired and not last
        # a gap-then pair plays its emote between the pages; any other line plays it as the last bubble leaves
        if line.choice.then and (gap or (last and not (line.choice.gap_then and paired))):
            steps.append((leave, "then", line.choice.then))
        end = leave
        if not self.reduced:
            for k in range(4):
                name = f"out{index}_{k}"
                line.frames[name] = (index, 1., len(line.shown[index][0]), (4-k)/5)
                steps.append((leave+k*FADE/4, "show", name))
            end = leave+FADE
        steps.append((end, "show", "blank"))
        if last:
            steps.append((end, "end", None))
        elif gap:
            steps.append((end, "await", line.choice.then))
        else:
            self._schedule(line, index+1, end+CLEAR_BEAT)
        steps.sort(key=lambda step: step[0])

    def _then_seconds(self, name):
        from authored import duration
        try:
            return duration(name) if name else 0.0
        except (OSError, KeyError, ValueError):
            return 0.0

    # -- the loop -----------------------------------------------------------------------------------------

    def tick(self, now):
        s = self.session
        here = self.present()
        if here and not self.here:
            self.speaker.begin(now)
        self.here = here
        self.deadline = None
        if self.speaker.level == 0 or not here:
            if self.active or self.pending or self.companion.child:
                self.clear("absent" if not here else "off")
            return
        if self.desktop_guard and not self.speaker.settled(now):
            self.deadline = self.speaker.started + speech.SETTLE
        wall = self.wall()
        if self.desktop_guard and s.action in ("pickup", "held", "release"):
            self.clear("held")
            return
        if not self.active and s.animation is None and not self.pending and self.speaker.daypart_due(now, wall):
            self.offer("daypart", {"part": speech.part_of_day(wall)}, now)
        if self.desktop_guard and (self.active or self.pending):
            state = self.desktop_guard(*self.env["anchor"])
            if not state:
                self.clear("interrupted")
                return
            self.env["pointer"] = state["pointer"]
            self.env["desktop"] = dict(state, windows=self.env["windows"], focus=self.env["anchor"][1])
        if self.active:
            reason = self.veto()
            if reason:
                self.clear(reason)
                return
        if self.restyle and self.active:
            # Recheck the new footprint under the same guard. Never replay a
            # line, charge a second quota or move to the other side mid-page.
            line = self.line or self.reserved[0]
            key = tuple(text for text, _ in line.shown)
            self.cache = {}
            if not self.fits(key) or self.cache[key][1].side != line.placement.side:
                self.clear("berth")
                return
            line.plates, line.placement = self.cache[key]
            self.companion.close()
            try:
                self._open(line)
            except (OSError, ValueError):
                self.clear("surface")
                return
            self.restyle = False
            if self.reserved:
                self.reserved = line, now
        if self.pending and not self.active:
            self._reserve(now, wall)
        if self.reserved:
            line, since = self.reserved
            if now >= since+CLEARANCE:
                self._reveal(line, now, wall)
            else:
                self.deadline = since+CLEARANCE
        if self.line:
            self._run(now)
        if self.desktop_guard and self.active:
            # Recheck the pointer only during the short lifetime of a bubble.
            self.deadline = min(self.deadline or now+.2, now+.2)

    def _reserve(self, now, wall):
        family, ctx, expires = self.pending
        s = self.session
        if now > expires or s.animation is not None or s.asked:
            if now > expires:
                self.pending = None
            else:
                self.deadline = now+.1
            return
        self.pending = None
        self.cache = {}
        ctx = {**ctx, "deck": deck_on(s.deck)}
        choice = self.speaker.choose(family, now, wall, ctx, fits=self.fits,
                                     playable=lambda name: s.can_play(name, family, ctx.get("window_plan")))
        if choice is None:
            return
        plates, placement = self.cache[tuple(choice.bubbles)]
        then_seconds = self._then_seconds(choice.then) if choice.gap_then else 0
        shown, paired = speech.pages(choice, then_seconds, self.reduced)
        if not paired and len(choice.bubbles) > 1:
            plates = plates[:1]
            placement = self._placement(plates)
            if placement is None:
                return
        line = Line(choice, shown, plates, placement, s.contact.point)
        if choice.then in {"climb_top", "inspect"}:
            line.window_plan = ctx["window_plan"]
        try:
            self._open(line)
        except (OSError, ValueError):
            self.clear("surface")
            return
        self.reserved = line, now

    def _open(self, line):
        s = self.session
        scale120 = round(s.world.monitor["scale"]*120)
        density = scale120/120
        ox, oy = s.world.bounds[0], s.world.bounds[1]
        x, y, w, h = line.placement.canvas
        if not self.watch_bubble(line.placement.canvas):
            raise ValueError("Bubble terrain unavailable")
        self.companion.directory.mkdir(parents=True, exist_ok=True)
        self.companion.put(bubble.render(line.placement, line.plates, None, 0, density), "blank")
        line.settled = line.settled_page = None
        if line.frame != "blank":
            self._paint(line, line.frame)
        self.companion.open(s.world.monitor["name"], x-ox, y-oy, w, h, scale120,
                            "bottom" if s.contact.gutter or (self.desktop_guard and not self.env["windows"]) else "overlay",
                            line.frame)

    def _paint(self, line, name):
        """Only encode the due frame. Keep the complete page for its exit."""
        if name == "blank":
            line.settled_page = line.settled = None
            return True
        index, at, visible, alpha = line.frames[name]
        density = round(self.session.world.monitor["scale"]*120)/120
        if alpha == 1 or line.settled_page != index:
            frame = bubble.entry(line.placement, line.plates, index, at, visible, density,
                                 self.name, self.session.deck.get("palette"), self.reduced)
            if visible == len(line.plates[index].text):
                line.settled, line.settled_page = frame, index
        if alpha < 1:
            frame = bubble.fade(line.settled, alpha)
        self.companion.put(frame, name)
        return True

    def _reveal(self, line, now, wall):
        self.reserved = None
        self.speaker.commit(line.choice, now, wall)
        self.line = line
        self._schedule(line, 0, now)

    def _run(self, now):
        line = self.line
        due = None
        while line.steps and line.steps[0][0] <= now+1e-6:
            _, kind, arg = line.steps.pop(0)
            if kind == "show":
                due = arg                       # a late frame jumps to the newest one, never replays
            elif kind == "then":
                played = self.session.play_then(arg, now, line.window_plan)
                gap = line.choice.gap_then and len(line.shown) > 1
                if not played:
                    self.clear("then")
                    return
                line.then_started = True
                if gap:
                    line.waiting = arg
                    duration = self.session.animation.duration if self.session.animation else 0
                    line.give_up = now+duration+THEN_PATIENCE
                    if played == "cut":     # Reduced motion: the emote is a cut, so it is finished already
                        line.then_done = now
            elif kind == "await":
                line.awaiting = True
            elif kind == "end":
                self.companion.close()
                self.watch_bubble(None)
                self.line = None
                self.cache = {}
                return
        if due:
            try:
                if self._paint(line, due):
                    line.frame = due
                    self.companion.show(due)
            except (OSError, ValueError):
                self.clear("surface")
                return
        if line.awaiting:
            if line.then_done is not None:
                line.awaiting = False
                line.waiting = None
                self._schedule(line, 1, max(now, line.then_done)+CLEAR_BEAT)
            elif now > line.give_up:
                self.clear("then")
                return
            else:
                self.deadline = now+.05
                return
        if line.steps:
            self.deadline = line.steps[0][0]
