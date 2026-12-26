"""The words that wake Big Bro, reviewed like any other setting. wake_phrase.py decides what is allowed."""
import shlex

from controls import Control, INHERIT, Observed, Unavailable
import voice_setting
import wake_phrase
import words as w

# Never woke him by mistake in the WAKE-PHRASE.md trials, and were heard best.
EXAMPLES = ("Hey Computer", "Okay Computer", "Hey Max")


class WakePhrase(Control):
    @property
    def kind(self):
        return "text"

    def choices(self):
        return [*EXAMPLES, wake_phrase.DEFAULT]

    def coerce(self, value):
        try:
            return wake_phrase.check(value)
        except wake_phrase.Refused as error:
            raise Unavailable(str(error)) from error

    def label(self, value):
        return wake_phrase.DEFAULT if value is INHERIT else value

    def preview(self, value):
        return {}

    def say(self, moment, **facts):
        # He hears the phrase only while the Hey Bro switch is on and its kit is there, so he never promises more.
        try:
            hears = bool(voice_setting.read().get("hey_bro")) and voice_setting.wake_available()
        except (ValueError, OSError):
            hears = False
        off = "" if hears else w.WAKE_PHRASE_OFF
        swap = " ".join(filter(None, (w.WAKE_PHRASE_SWAP, off)))
        spoken, body = {
            "read": (w.WAKE_PHRASE_IS, off or w.WAKE_PHRASE_HOW),
            "same": (w.WAKE_PHRASE_SAME, off or w.WAKE_PHRASE_HOW),
            "refused": (w.WAKE_PHRASE_NO, None),
            "review": (w.WAKE_PHRASE_ASK, swap),
            "back": (w.WAKE_PHRASE_RETURN, swap),
            "done": (w.WAKE_PHRASE_SET if hears else w.WAKE_PHRASE_SET_OFF, off or w.WAKE_PHRASE_NOW),
            "undone": (w.WAKE_PHRASE_BACK, off or w.WAKE_PHRASE_NOW),
        }[moment]
        return dict(spoken=spoken.format(**facts), **({} if body is None else dict(body=body.format(**facts))))

    def command(self, verb="get", value=None):
        # Keep the person's capitals: “Hey HAL” is not “hey hal”.
        words = ["bro", verb, self.area, *self.key.split("-")]
        return shlex.join([*words, *value.split()] if verb == "set" else words)

    def read(self):
        saved = voice_setting.read()
        return Observed(wake_phrase.current(saved), saved.get("wake_phrase", INHERIT), wake_phrase.DEFAULT)
