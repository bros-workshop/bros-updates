"""The live film. One audio transport, two persistent Deck stages, one outer mixer."""
import argparse
from dataclasses import replace
import json
import math
import os
from pathlib import Path
import sys
import threading
import time

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE / "bar"), str(HERE.parent / "lib")]
from showoff import env, reel, stage
import rig
import previews
import take
import soundtrack
import timeline
from desktops import ARROW, Deck, UI, client, frame, publish, wait_for
from timeline import BAR, CENTER_AT, HOME, STRETCH, WIPE_S


class Show:
    def __init__(self, a):
        self.a = a
        self.out = a.out.resolve()
        self.out.mkdir(parents=True, exist_ok=True)
        self._log = open(self.out / "show.log", "w", buffering=1)
        self.glitch = timeline.consent()
        self.market = previews.Market(self) if timeline.has_market(a.score) else None
        self.bars = timeline.plan(self.glitch, market=bool(self.market))
        self.shots = timeline.summary(self.bars)
        self.names = {d["id"]: d for d in json.loads((HERE / "names.json").read_text())["decks"]}
        self.content = json.loads((HERE / "terminal/content.json").read_text())
        self.cards = {b.deck: reel.deck_card(b.deck) for b in self.bars if b.deck}
        reel.write_assets({"decks": self.cards, "motion": "full"}, self.out)
        self.effects = {name: take.mouse_conf(name) for name in self.cards if name != "business"}
        self.clock_file = self.out / "clock" / "bar.json"
        self.clock_file.parent.mkdir(exist_ok=True)
        self.wanted = self.out / "wanted.json"
        publish(self.clock_file, {})
        publish(self.wanted, HOME)
        self.ended = threading.Event()
        self.sync_lock = threading.Lock()
        self.rides, self.late, self.cues, self.threads = [], [], [], []
        self.deck_size = (1280, 720)
        self.current = None
        self.sound, self.takes = False, {}
        self.short = False

    def say(self, msg):
        self._log.write(f"{time.monotonic():.4f} {msg}\n")

    def worker(self, fn, *args):
        def run():
            try:
                fn(*args)
            except Exception as exc:
                self.say(f"{fn.__name__}: {exc}")
        th = threading.Thread(target=run, daemon=True)
        self.threads.append(th)
        th.start()

    def make_rig(self):
        return rig.Rig(self.out)

    def make_outer(self):
        return self.rig.stage("outer", size=self.deck_size, log=self.say, extra={"HYPRBRO_SHOWOFF_STAGE": "1"})

    def on_stage(self):
        pass

    def on_finish(self):
        pass

    def mix(self, *args):
        return self.outer.ctl("showoffmix", *args)

    def prepare(self):
        self.outer = self.make_outer()
        self.outer.start()
        self.say("mixer: " + self.outer.ctl("plugin", "load", str(self.a.plugin.resolve())))
        if "showing" not in self.mix("status"):
            raise stage.StageError("the film mixer did not load")
        width, height = self.outer.size
        # Every script and tile is laid out 1280 wide. The desktops are drawn finer than that where the screen can
        # show it, so their text is sharp. 1920 pixels is the most two of them get.
        self.sharp = 1.5 if width >= 1920 else 1.
        self.deck_size = (1280, 2*round(640*height/width))
        self.deck_pixels = tuple(round(n*self.sharp) for n in self.deck_size)
        self.glow = str(round(3.5*width/1280, 2))       # the wipe's distances, in this picture's pixels
        self.outer.eval('hl.config({ general = { border_size = 0, gaps_in = 0, gaps_out = 0 }, '
                        'decoration = { rounding = 0, shadow = { enabled = false }, blur = { enabled = false } }, '
                        'animations = { enabled = false }, cursor = { inactive_timeout = 1 } })')
        for name, match, size in (("decks", 'class = "^aquamarine$"', self.deck_pixels),
                                  ("market", 'title = "^bro-showoff-nightmarket$"', self.deck_size),
                                  ("curtain", 'title = "^bro-showoff-coldopen$"', self.outer.size)):
            self.outer.eval('hl.window_rule({ name = "showoff-%s", match = { %s }, float = true, '
                            'size = { "%s", "%s" }, move = { "0", "0" } })' % (name, match, *size))
        self.icons = self.out / "icons"
        self.icons.mkdir()
        self.arrows = self.outer.spawn([sys.executable, "-IB", str(HERE / "arrows.py"), str(self.icons), str(round(ARROW*self.sharp)),
                                        *self.cards], log_name="arrows.log")
        # Cold open, cards and tube are independent of both Decks.
        self.curtain = self.outer.spawn(["qs", "-p", str(UI / "coldopen.qml")], log_name="curtain.log", extra_env={
            "FILM_CLOCK": str(self.clock_file), "FILM_WANTED": str(self.wanted),
            "FILM_WORDMARK": str(self.a.score / "brand/BrOS-wordmark-cap128.png"),
            "FILM_CARDS": json.dumps(list(self.cards.values()))})
        self.decks = [Deck(self, i) for i in range(2)]
        deadline = time.monotonic() + 50
        disabled = os.getenv("HYPRBRO_SHOWOFF_NO_DECKS") == "1"
        # The first swap follows Studio. Start after its spin, with room
        # for the first paint, shader warm-up and the gate's .75s lead.
        # A late-starting excerpt still needs both desktops behind the curtain.
        # From the opening, B has the whole Studio act to warm up. Leave its
        # compositor, shell and surfaces out of the double-density tray shot.
        first, last = self.bar_range()
        second = next(b.number for b in self.bars if b.stage == 1)
        warm_at = (second - first) * BAR - 7
        defer_second = not disabled and last >= second and warm_at > 0
        opening = self.decks if last >= second and warm_at <= 0 else self.decks[:1]
        if not disabled:
            for d in opening:
                self.worker(d.start)
        self.ui_addr = wait_for(self, lambda: client(self.outer, self.curtain.pid), "tube")
        wait_for(self, lambda: frame(self.outer, self.ui_addr), "tube texture")
        self.mix("backup", self.ui_addr)
        self.mix("show", self.ui_addr)
        self.mix("wipe", self.ui_addr, str(time.time()*1000-800), "1", self.glow)
        self.score = soundtrack.Score(self.a.score, self.bars, self.takes, self.sound, self.say)
        self.clock = soundtrack.Clock(self.score, self.ended)
        while not disabled and not all(d.start_finished for d in opening) and time.monotonic() < deadline:
            if self.ended.wait(.025):
                return
        self.say(f"E0 painted={[d.name for d in self.decks if d.ready]}")
        if self.decks[1].ready:
            self.decks[1].park(True)
        self.clock.prepare()
        self.mix("dump", str(self.out / "warmup.log"))
        self.on_stage()
        self.worker(self.drive)
        self.clock.start()
        if defer_second:
            self.worker(self.warm_second, warm_at)

    def warm_second(self, when):
        if self.wait(when):
            self.decks[1].start()

    def wait(self, t):
        while not self.ended.is_set():
            left = t-self.clock.now()
            if left <= 0:
                return True
            # Keep the last wakeup independent of Event's shared lock.
            # Recheck the audio clock after longer waits and leave a
            # small scheduling margin before the simultaneous downbeat.
            if left > .004:
                self.ended.wait(min(left-.003, .04))
            else:
                time.sleep(left)
        return False

    def cue(self, t, name, fn=None, *args):
        if not self.wait(t):
            return
        error = (self.clock.now()-t)*1000
        self.cues.append((t, name, round(error, 2)))
        self.say(f"cue {t:.3f} {name} delta={error:+.2f}ms")
        if fn:
            fn(*args)

    def gate(self, i, repeat, t):
        """Choose the music before any of its samples enter the output queue."""
        b = self.bars[i]
        if b.gate == "E6n":
            if self.market.ready(t):
                if self.decks[0].ready:
                    self.decks[0].park(True)
                self.market.start(t)
                return b
            if repeat < 4:
                timeline.insert(self.bars, i, repeat+1, False, False)
                self.say(f"E6n vamp {repeat+1} V1")
                return self.bars[i]
            self.say("E6n skip Night Market after four fills")
            self.market.stop()
            del self.bars[i:i+4]
            return self.gate(i, 0, t)
        if b.stage < 0:
            if b.music == "nightmarket" and b.index == 3:
                next_bar = self.bars[i+1]
                self.decks[next_bar.stage].park(False)
                # The gesture belongs to the music. Only the reveal waits
                # for the next stage, so a V5 hold still shows live rain.
                if self.decks[next_bar.stage].visible(next_bar):
                    self.market.reveal()
            return b
        d = self.decks[b.stage]
        d.park(False)
        ready = d.visible(b)
        if b.gate == "E1":
            ready = ready and d.studio_ready
        if b.gate == "E6":
            ready = ready and d.cube
        if not ready and b.gate and repeat < 4 and self.current and not self.current.card:
            if self.current.stage == -2:
                timeline.insert(self.bars, i, repeat+1, False, False)
                self.say(f"{b.gate} vamp {repeat+1} V5")
                return self.bars[i]
            prev = self.decks[self.current.stage]
            if prev.visible(self.current):
                timeline.insert(self.bars, i, repeat+1, b.gate != "E1", prev.cube)
                self.say(f"{b.gate} vamp {repeat+1} {self.bars[i].fill}")
                return self.bars[i]
        if b.gate == "E1" and d.visible(b) and not d.studio_ready:
            self.say("Studio unavailable after four fills, keep the live terminal")
            ready = True
        if not ready:
            if b.cut or not self.current or not self.current.card:
                self.late.append((i+1, b.deck))
                self.say(f"V4 bar={i+1} deck={b.deck}")
            return replace(b, card=True)
        return b

    def next_ride(self, i, b):
        # No ride can disturb the leaving texture until the entire front has passed.
        if not b.cut:
            return
        if b.music == "nightmarket":
            # A is readying Business (or Zalgo). Use the empty stage B
            # immediately, even if the first roulette bar is later cut.
            incoming = next(x for x in self.bars[i+1:] if x.stage == 1)
            if not self.short and not self.glitch and timeline.prefer_short(self.rides):
                incoming = timeline.plan(False, False)[-6]
            self.decks[1].request(incoming)
            return
        if self.market and b.music in ("business", "zalgo"):
            self.market.stop()
        if b.music == "business":
            if not self.short and (timeline.prefer_short(self.rides) or len(self.rides) < (6 if self.glitch else 5)):
                self.short = True
                self.bars[i+2:] = timeline.plan(self.glitch, False, market=bool(self.market))[-6:]
            self.say(f"E8 rides={self.rides} roulette={not self.short}")
        other = b.stage ^ 1
        incoming = next((x for x in self.bars[i+1:] if x.stage == other), None)
        if incoming and b.music != "studio" and not self.decks[other].visible(incoming):
            self.decks[other].request(incoming)

    def signal(self, b, t):
        spectra = [self.score.spectrum(b, k/60) for k in range(120)]
        payload = dict(music=b.music, deck=b.deck, index=b.index, number=b.number,
                            levels=[x[0] for x in spectra], peaks=[x[1] for x in spectra],
                            card=b.card, fill=b.fill, holdWindow=b.music=="H-studio" and b.number==6)
        self.sync(t, payload)

    def sync(self, t, payload=None):
        with self.sync_lock:
            if payload is None and t != self.serial_time:
                return
            if payload is not None:
                self.payload = payload
            self.serial_time = t
            self.offset = time.time()-self.clock.now()
            publish(self.clock_file, dict(self.payload, start=round((self.offset+t)*1000)))

    def transition(self, b, t):
        if b.stage == -1:
            return
        target = self.market.addr if b.stage == -2 else self.ui_addr if b.card else self.decks[b.stage].addr
        if not self.current or not self.current.card:
            publish(self.wanted, b.deck)
        if not b.cut and self.current and self.current.card==b.card:
            return
        if b.cut == "wipe" and target != self.ui_addr:
            speed = .4 if b.music=="roulette" else 1.
            start = t-CENTER_AT*speed
            colors = [v.lstrip("#") for v in self.cards[b.deck]["palette"]["rainbow"]]
            self.say(f"wipe {b.deck} center={t:.3f} " + self.mix("wipe", target,
                     str((time.time()+start-self.clock.now())*1000), str(STRETCH*speed), self.glow, *colors))
        else:
            # A compositor round trip must not block the director at the
            # bar line. Schedule both the cut and the card on the same clock.
            def cut():
                self.mix("show", target)
                publish(self.wanted, b.deck)
            self.worker(self.cue, t, "cut " + b.deck, cut)

    def drive(self):
        last, zoom = 0, 1.
        while not self.ended.is_set():
            state = self.current
            if not state or state.stage < 0:
                self.ended.wait(.01)
                continue
            t = self.clock.now()
            x, y = position(state, t-self.bar_start)
            sec = state.index * 2 + t-self.bar_start
            z = camera(sec) if state.music=="studio" else 1.
            if z != zoom:
                self.mix("zoom", str(z))
                zoom = z
            for d in self.decks:
                if d.start_finished and d.ready and not d.parked and d.st.alive():
                    try:
                        d.st.dispatch(f"hl.dsp.cursor.move({{ x = {x:.2f}, y = {y:.2f} }})")
                    except OSError:
                        pass
            if t-last > .031:
                last = t
                if state.stage >= 0 and not state.card:
                    d = self.decks[state.stage]
                    try:
                        d.bar.spectrum(self.score.spectrum(state, t-self.bar_start)[0])
                    except OSError:
                        pass
                if self.sound and abs(time.time()-self.clock.now()-self.offset) > .006:
                    self.sync(self.serial_time)
            self.ended.wait(max(.001, t+1/60-self.clock.now()))

    def bar_range(self):
        return tuple(map(int, self.a.bars.split("-"))) if self.a.bars else (1, 999)

    def play(self):
        first, last = self.bar_range()
        i, repeat, t = first-1, 0, 0.
        while not self.ended.is_set() and i<len(self.bars) and self.bars[i].number<=last:
            proposed = self.bars[i]
            cube = proposed.gate=="E6" and not repeat
            # Publish between beats. In particular, do not encode the
            # next spectrum or wake a stage on Studio's fourth Undo.
            lead = 1.55 if cube else .22 if proposed.music=="roulette" else .75
            if not self.wait(t-max(lead, self.clock.latency+.06)):
                break
            b = self.gate(i, repeat, t)
            repeat = repeat+1 if b.fill else 0
            self.signal(b, t)
            for offset, name, fn, args in self.actions(b, t):
                self.worker(self.cue, t+offset, name, fn, *args)
            self.transition(b, t-1 if cube and not b.fill else t)
            self.cue(t, f"bar {i+1} {b.music} {b.index+1}")
            if self.ended.is_set():
                break
            self.bar_start = t
            self.current = b
            if b.music == "nightmarket" and b.index == 2 and self.decks[1].ready:
                self.decks[1].park(True)
            if b.music in ("studio", "gamergirl", "hellfire", "hackerman", "hyperborea") and b.index == b.count-2:
                self.decks[b.stage ^ 1].park(False)
            if b.music == "hyperborea" and b.index == 0 and self.market:
                self.worker(self.market.prepare)
            if b.cut:
                self.worker(self.retire, i, b, t)
            i += 1
            t += BAR
        self.wait(t)
        self.on_finish()

    def retire(self, i, b, t):
        speed = .4 if b.music == "roulette" else 1.
        if self.wait(t+((WIPE_S-CENTER_AT)*speed+.04 if b.cut=="wipe" else .02)):
            self.next_ride(i,b)

    def actions(self, b, t):
        if b.card or b.stage<0:
            return []
        return beats(self, self.decks[b.stage], b, t)

    def run(self):
        with self.make_rig() as r:
            self.rig = r
            try:
                self.prepare()
                if not self.ended.is_set():
                    self.play()
                    self.mix("dump", str(self.out / "mixer.log"))
            finally:
                self.ended.set()
                for th in self.threads:
                    if th.is_alive():
                        th.join(.4)
                for d in getattr(self,"decks",[]):
                    if d.bar:
                        d.bar.stop()
        result = dict(cues=self.cues, rides=self.rides, late=self.late, roulette=not self.short)
        publish(self.out / "run.json", result)
        self.summary(dict(out=str(self.out), late=self.late, cues=len(self.cues), rides=self.rides))
        return 0

    def summary(self,d):
        print(json.dumps(d))


def camera(t):
    """How close the picture is, `t` seconds into Studio: the click with the shelf above it, then the shelf itself."""
    at = 1.
    for start, end, z in ((7, 8, 1.4), (9.2, 10, 2.), (11.65, 12.4, 1.)):
        if t < end:
            u = max(0, (t-start)/(end-start))
            return at+(z-at)*u*u*(3-2*u)
        at = z
    return at


def position(b, u):
    t = b.index*BAR+u
    if b.fill:
        return 640+360*math.sin(u*math.pi), 380+125*math.sin(2*u*math.pi)
    if b.music=="roulette":
        return 90+1100*t/(2*b.count), 385+110*math.sin(t*math.pi)
    if b.music=="outro":
        return 1190, 385
    if b.music=="studio":
        import pointer
        # Studio's own tiles and buttons, on the right half. Between two of them the effect gets room to bloom.
        return pointer.run([("circle",2,640,440,185,1), ("to",5.6,960,400), ("to",7.6,752,470), ("rest",9.2),
                            ("to",9.7,1202,668), ("rest",9.9), ("to",10.7,1023,372), ("rest",11.2),
                            ("to",11.7,1202,668), ("rest",11.8), ("to",13,1032,589),
                            ("to",13.5,800,330), ("to",14,1183,520), ("to",14.5,820,320), ("to",15,1032,520),
                            ("rest",15.2), ("to",15.5,1100,666), ("to",16,1067,510), ("rest",16.4),
                            ("to",17,831,510), ("rest",17.4), ("to",18,949,627), ("rest",18.4), ("to",19,1067,627),
                            ("rest",20.2), ("to",21,1109,588), ("rest",21.3), ("to",21.75,1203,667), ("rest",21.85),
                            ("to",22.7,640,350), ("rest",26.4), ("to",27.4,1010,640), ("rest",30.7),
                            ("to",31.5,640,380)], t, pointer.PLASMA_START)
    if b.music=="vaporwave" and 3.4<=t<5.6:
        import pointer
        return pointer.run([("to",.6,640,480),("to",.98,860,505),("to",1.42,430,468),
                            ("to",1.8,680,490),("to",2.2,245,304)],t-3.4,(245,456))
    if b.music=="hellfire" and 6<=t<8:
        return 640, 380
    if b.music=="hyperborea" and 4<=t<6:
        return 640, 380
    return 640+414*math.sin(math.pi*t), (540 if b.music=="gamergirl" and 2<=t<4 else 380)+130*math.sin(2*math.pi*t)


def beats(show, d, b, t):
    # QML owns its maps and unmaps. Desktop IPC and other processes follow the same downbeat.
    if b.fill:
        if b.fill == "V3":
            yield 0, "away", d.swipe, (True, 330)
            yield 1, "back", d.swipe, (False, 330)
        return
    if b.music == "studio":
        for when, label, fn, args in (
            # Never make Studio remap during an output mode change. Its
            # window finishes opening at 13.3 s and the camera starts moving
            # at 15 s, so the sharper picture comes in between.
            (13, "Studio split", d.log_tiles, ()), (13.5, "tray resolution", d.closeup, (True,)),
            (17, "twin dials", d.meters, ("dials",)),
            (19, "crystal pills", d.finish, ("phrase",)), (20.5, "wide", d.closeup, (False,)),
            (21, "Sakura", d.mouse, ("gamergirl",)), (22, "Hellfire", d.mouse, ("hellfire",)),
            (23, "Dry Ice", d.mouse, ("hyperborea",)), (23.5, "Plasma", d.mouse, (HOME,)),
            (24, "fire", d.head, ("hellfire",)), (25, "fog", d.head, ("aurora",)),
            (26, "headset", d.head, ("gamergirl",)), (27, "mullet", d.head, ("business",)),
            (28, "prepare crystal", d.crystal, (t+8,)),
            (29, "momentum", d.flick, ("momentum",)), (30, "full spin", d.spin, ()), (31, "home", d.home, ()),
            (32, "undo flick", d.flick, ("one",)), (32.5, "undo head", d.head, ("gamergirl",)),
            (32.575, "undo head", d.head, ("aurora",)),
            (32.65, "undo head", d.head, ("hellfire",)), (32.725, "undo head", d.head, ("match",)),
            (33, "undo pills", d.finish, ("off",)), (33.5, "undo meters", d.meters, ("labels",))):
            offset = when - 8 - b.index*2
            if 0 <= offset < 2:
                yield offset, label, fn, args
    elif b.music == "hackerman" and b.index in (2,4):
        if b.index == 2 and d.game_ready:
            # The SDL process can wake on the same deadline without
            # waiting for the director to run on a loaded machine.
            publish(d.gate, round((time.monotonic()+t-show.clock.now())*1e9))
        yield 0, "Survivors", d.game_visible, (b.index == 2,)
    elif b.music == "hyperborea" and b.index in (4,5):
        yield 0, "cube", d.swipe, (b.index == 4, 1250)
        if b.index == 4:
            # The cube hides the fog while it turns. Between the two turns a whole cloud would blink on and off.
            yield 0, "fog clears", d.mouse, ("business",)
        other = show.decks[b.stage ^ 1]
        if b.index == 5 and other.ready:
            yield 0, "cube across", other.swipe, (False, 1250)
    elif b.music == "vaporwave" and b.index == 2:
        yield 0, "throw", d.throw, ()
    elif b.music in ("business", "roulette"):
        # Ask before the wipe, so he's already at it when his Deck comes in, and again once it's in. A ride can end
        # his trick or hold up the question for a moment, and asking again while he plays changes nothing.
        following = next((n for n in show.bars if n.number == b.number+1), None)
        if b.music == "roulette" and b.index == 2:
            # He's still at the hacky sack over there, out of sight. A nod puts it away for the longboard.
            for offset in (.1, .6):
                yield offset, "sack away", show.decks[following.stage].action, ("nod",)
        elif b.music == "roulette":
            for offset in (.3, .6, .9):
                yield offset, "trick", show.decks[b.stage].action, ("hacky sack" if b.index < 3 else "longboard",)
        if following and following.music == "roulette":
            for offset in (1.1, 1.4, 1.7):
                yield offset, "trick", show.decks[following.stage].action, (
                    "hacky sack" if following.index < 3 else "longboard",)
    elif b.music == "outro":
        if b.index == 1:
            yield 0, "Guest", d.guest, ()
        elif b.index == 3:
            yield 1, "nod", d.action, ("nod",)
        elif b.index == 4:
            # The tube powers off on the final hit. The pointer goes with the picture.
            yield 0, "pointer off", d.st.eval, ("hl.config({ cursor = { invisible = true } })",)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out",type=Path)
    ap.add_argument("--plugin",type=Path,required=True)
    ap.add_argument("--score",type=Path,required=True)
    ap.add_argument("--bars",default="")
    ap.add_argument("--fx",type=Path)
    return Show(ap.parse_args()).run()


if __name__ == "__main__":
    sys.exit(main())
