"""What he does next when nobody asks. Everything comes round once before anything does twice, and never two
alike in a row."""
import secrets

# The versions there are of each, and how many kinds they fall into (version % kinds).
VERSIONS = {"stretch": (range(6), 6), "yoga": ((0, 1, 2, 3, 4, 6), 3), "push_ups": (range(4), 4),
            "magic_trick": ((0, 1, 2, 3, 4, 5, 6, 7, 8, 10, 11, 12), 5)}
OFTEN = ("stretch",)*4 + ("yoga",)*3 + ("push_ups",)
MAGIC = ("magic_trick",)*6
LONG_SIT = 600      # seconds in one place before he gets restless
# What just happened, for a line that follows it. SPEECH-LINES.md says what each one looks like.
MOMENTS = {
    "yoga": {0: "yoga_wobble", 3: "yoga_peek", 6: "yoga_floats", 1: "yoga_lunge", 4: "yoga_lunge", 2: "yoga_floats"},
    "push_ups": {0: "push_ups_give_up", 1: "push_ups_no_floor", 2: "push_ups_one_hand", 3: "push_ups_tiny"},
    "magic_trick": {
        0: "trick_cards_burst", 5: "trick_your_card", 10: "trick_card_on_face", 1: "trick_balloon",
        6: "trick_butterfly", 11: "trick_rain_cloud", 2: "trick_board_from_hat", 7: "trick_own_hand",
        12: "trick_scarves", 3: "trick_two_of_him", 8: "trick_two_of_him", 4: "trick_he_floats"},
}
NAMES = frozenset({"stretched", "trick_no_hat", *(m for all_ in MOMENTS.values() for m in all_.values())})


def moment(name, opt):
    if name == "magic_trick" and not opt["hat"]:
        return "trick_no_hat"
    return MOMENTS.get(name, {}).get(opt["turn"], "stretched")


class Bag:
    def __init__(self):
        self.left, self.last = [], None

    def deal(self, items, kinds=None):
        def others():
            return [i for i in self.left if self.last is None
                    or (i % kinds != self.last % kinds if kinds else i != self.last)]
        if not others():
            self.left.extend(items)
        self.last = secrets.choice(others())
        self.left.remove(self.last)
        return self.last


class Repertoire:
    def __init__(self):
        self.acts, self.versions = Bag(), {name: Bag() for name in VERSIONS}
        self.hat = False
        self.spot = self.since = self.last = None
        self.patience = self.wait()

    @staticmethod
    def wait():
        return 240+secrets.randbelow(300)

    def due(self, now, spot):
        """He gets to it in half the time once he has been sitting in one place for long."""
        if spot != self.spot:
            self.spot, self.since = spot, now
        if self.last is None:
            self.last = now
        return (now-self.last)*(2 if now-self.since > LONG_SIT else 1) >= self.patience

    def pick(self, hat, now):
        self.last, self.patience = now, self.wait()
        if hat != self.hat:
            self.hat, self.acts.left = hat, []
        return self.acts.deal(OFTEN+MAGIC if hat else OFTEN)

    def version(self, name, now):
        self.last = now
        return self.versions[name].deal(*VERSIONS[name])
