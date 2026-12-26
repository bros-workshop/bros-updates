"""One offscreen renderer. No session lock, authentication or video player."""
import json
import time

from PIL import Image, ImageOps

from desktops import UI, client, frame, publish, wait_for
from showoff import reel


class Market:
    def __init__(self, show):
        self.show = show
        self.primed = self.proc = self.addr = None
        self.path = show.out / "market.json"
        self.cue = {}

    def prepare(self):
        show = self.show
        start = show.clock.now()
        deck = show.out / "vaporwave.json"
        publish(deck, reel._lb()[0].resolve("vaporwave", use_overrides=False))
        publish(self.path, {})
        width, height = show.deck_size
        # The doors open on the Deck that's next. The renderer only takes a picture of exactly its own size.
        behind = show.out / "behind-the-doors.jpg"
        with Image.open(show.cards["zalgo" if show.glitch else "business"]["wallpaper"]) as picture:
            ImageOps.fit(picture.convert("RGB"), (width, height)).save(behind, quality=95)
        cmd = [str(show.decks[0].binary("bouncer/bouncer")), "render-test", "--out", ":film:",
               "--size", f"{width}x{height}", "--scale", "1", "--quality", "0", "--background", "nightmarket",
               "--nightmarket-walk", "true", "--nightmarket-props", "true", "--only", "nightmarket-live",
               "--capture", str(behind), "--media", "Vaporwave (ADHD Remix)|BrOS"]
        log = show.outer.run_dir / "market.log"
        self.proc = show.outer.spawn(["qs", "-p", str(UI / "previews.qml")], log_name=log.name, extra_env={
            "FILM_COMMAND": json.dumps(cmd), "FILM_MARKET": str(self.path), "HYPRBRO_DECK": str(deck),
            "HYPRBRO_MOTION": "full", "QT_LOGGING_RULES": "qml.debug=true"})
        self.addr = wait_for(show, lambda: client(show.outer, self.proc.pid), "Night Market", 24)
        wait_for(show, lambda: log.exists() and "FILM primed" in log.read_text(errors="replace"), "walk", 26)
        before = frame(show.outer, self.addr)
        # The compositor may already have received the decoded buffer. Require
        # a real texture, including when the worker parks until the start cue.
        surface = before or wait_for(show, lambda: frame(show.outer, self.addr), "lock texture")
        self.primed = show.clock.now()
        show.say(f"first-paint Night Market {surface} after={self.primed-start:.3f}s")

    def ready(self, t):
        return self.primed is not None and self.primed <= t-2 and self.proc.poll() is None

    def start(self, t):
        self.cue = dict(start=round((time.time()+t-self.show.clock.now())*1000))
        publish(self.path, self.cue)

    def reveal(self):
        publish(self.path, dict(self.cue, reveal=True))

    def stop(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
