"""Only this boundary turns an explicit, reversible request into an immediate action.

Abilities and matches can propose, never grant permission. A choice must come
from the currently visible set, and the owner still checks the exact snapshot.
"""
from dataclasses import dataclass
import re

from lingo import grammar
from preferences import Change, match, TEXT_STEP
from playback import Move
import awake
import routines
import backlight
import desk
import screenshots
import windows
import sound
import microphone
import power
from screen import Timed
from quiet_time import Change as QuietChange, Restore as QuietRestore
from scene import Release
from plans import Plan
from jobs import Stop


# "Do not" starts these three requests. They are not refusals.
REQUESTS = (
    (re.compile(r"(?:please )?(?:go (?:on|into|in) )?do not disturb(?: me)?(?: mode)?\b"), "turn on dnd"),
    (re.compile(r"(?:please )?do not (?:sleep|fall asleep|go to sleep|let (?:it|(?:the |my |this )?(?:screen|display|computer|"
                r"laptop|pc)) (?:sleep|fall asleep|go to sleep|go dark|turn off|lock))\b"), "stay awake"),
    (re.compile(r"(?:please )?do not listen(?: to me)?$"), "stop listening"),
)
NO = {"no", "nope", "nah", "no thank you", "not now", "not yet"}
YES = {"yes", "yeah", "yep", "yes please", "do it", "go ahead", "sure", "okay", "save it", "approve", "approve it", "confirm"}
THANKS = {"thanks", "thank you", "thanks bro", "cheers"}
UNDO = {"put it back", "undo", "undo that", "put that back", "undo my last change"}


def normalized(raw):
    return " ".join(grammar.normalize(raw.replace("’", "'")))


def split(raw):
    # Split before Lingo removes punctuation. Never process the first clause
    # as an independent imperative without asking which job was intended.
    parts = re.split(r"(?:[;&|+\n]+|[,.!?]\s+|\b(?:and(?: then)?|then|also|or|plus|but)\b)", raw, flags=re.I)
    return tuple(s for part in parts if (s := normalized(part)) and s != "please")


@dataclass(frozen=True)
class Request:
    mode: str
    text: str = ""
    parts: tuple = ()


def negated(text):
    return re.search(r"\b(?:not|never|cannot|unable to|no longer|leave it|without (?:turning|changing))\b|n't\b", text)


def parse(raw):
    text = normalized(raw)
    for spoken, request in REQUESTS:
        if m := spoken.match(text):
            text = request + text[m.end():]
    plain = re.sub(r"^(?:please )?(?:(?:could|can|would|will) you )?(?:please )?", "", text)
    plain = plain.removesuffix(" please")
    # "Don't change it" is an instruction. "It doesn't change" is evidence.
    # Only a refusal addressed to us can end the investigation here.
    if (re.fullmatch(r"(?:let us )?leave it(?: alone| be| there| as (?:it is|is)| unchanged)?|"
                     r"cancel that|no thanks|stop yourself", plain)
            or re.match(r"^(?:do not|never|avoid|let us not|no need to|i (?:would )?rather not)\b", plain)
            or plain.startswith("not ") and re.match(r"^(?:please )?(?:could|can|would|will) you\b", text)):
        return Request("leave")
    if "command" in text.split():
        return Request("teach", text)
    # Do this before splitting clauses or matching a visible choice. A complaint
    # can reveal a reading or a picker, never authorize any part of the text.
    # The name of a switch can follow an affirmative verb. Keep every
    # negation outside that exact name in the read-only path.
    evidence = re.sub(r"\b(turn on|start|enable) do not disturb\b", r"\1 dnd", text)
    if negated(evidence):
        return Request("question", text)
    # A presentation preference is part of the same disk reading.
    if re.fullmatch(r"how much (?:disk )?space is (?:free|left) (?:and )?(?:show|use) (?:me )?a pie chart", text):
        return Request("question", text)
    if re.fullmatch(r"is (?:my |the )?(?:controller|game ?pad|joystick) connected and "
                    r"(?:are (?:its |the )?buttons (?:working|reaching bros)|do (?:its |the )?buttons work)", text):
        return Request("question", text)
    if re.fullmatch(r"am i connected to wi[ ‐‑-]?fi or is (?:the )?(?:radio|it) just on|"
                    r"(?:am i (?:on|using)|is it) wi[ ‐‑-]?fi or ethernet", text):
        return Request("question", text)
    if re.fullmatch(r"\s*o+h+,\s*(?:yes|that one)[.!]?\s*", raw, re.I):
        return Request("request", text)
    if " and " in text and power.intent(text) in (("power.level", {}), ("power.options", {})):
        return Request("question", text)
    if ("+" in text or " and " in text) and (shot := screenshots.intent(text)) and shot[0] == "screenshots.folder":
        return Request("question", text)
    if " and " in text and text in windows.ALL:
        return Request("question", text)
    # One name with "and" in it, not two requests.
    parts = split(re.sub(r"\b(claude) and (codex usage)\b", r"\1 \2", raw, flags=re.I))
    if len(parts) > 1:
        return Request("several", text, parts)
    if re.search(r"[;&|$\n]|[<>\x00-\x08]", raw):
        return Request("invalid")
    text = plain
    if request := re.fullmatch(r"(?:preview|show me a preview of|what would|what will|how would) (.+?)(?: look like| look| work)?", text):
        return Request("preview", request[1])
    if text.startswith("review "):
        return Request("review", text.removeprefix("review "))
    if text in {"the one before", "the one before that"}:
        return Request("request", text)
    if re.fullmatch(_CLEAR["privacy.forget"], text):  # its "when" names the setting, not a time to act
        return Request("request", text)
    if re.search(r"\b(if|except|unless|later|after|before|tomorrow|when|instead of|maybe|might|should i|could i)\b", text):
        return Request("question", text)
    if re.fullmatch(r"(?:can i see|show me) (?:the )?(?:true|real|normal) colors for .+", text):
        return Request("request", text)
    if re.match(r"^(?:what|is|do|are|why|how|where|which|can i|would|does|did|will|show me|tell me|explain)\b", text):
        return Request("question", text)
    return Request("request", text)


RESTART = (r"(?: (?:when|after|every time|each time) i (?:restart|reboot|sign in)| after restarting|"
           r" (?:on|at|after)(?: a| every| each)? (?:restart|reboot|sign in))")

# Full utterances only. A loose alias can help find the right Studio page or
# offer a review but cannot turn an unrecognized qualifier into permission.
_CLEAR = {
    "style.font-ui-size": TEXT_STEP,
    "copies.check-every-file": (r"(?:bro )?(?:turn (?:on|off) check every file|turn check every file (?:on|off)|"
                                r"(?:check every file|only check file sizes) when copying|reset check every file)"),
    "privacy.forget": (rf"(?:forget|clear|keep|remember) (?:my |the )?clipboard(?: history)?{RESTART}|"
                       rf"turn (?:on|off) forget(?:ting)? (?:my |the )?clipboard{RESTART}?|"
                       r"(?:keep|stop keeping|stop forgetting) (?:my |the )?clipboard history"),
    "mouse.effect": r"(?:turn off|remove|stop) (?:the )?(?:(?:mouse|pointer|cursor) (?:trail|effect)|trail behind (?:my |the )?(?:pointer|mouse|cursor))",
    "bar.show-battery": r"(?:show|hide|remove|bring back|put back) (?:my |the )?battery(?: (?:indicator|icon))?(?: (?:on|from) (?:the )?(?:top shelf|bar))?",
    "bar.show-usage": (r"(?:show|hide|remove|bring back|put back|turn on|turn off) (?:me )?(?:my |the )?"
                       r"(?:(?:weekly )?(?:claude and codex|claude|codex|ai) usage(?: meter| widget)?|usage (?:meter|widget))"
                       r"(?: (?:on|from) (?:the )?(?:top shelf|bar))?"),
    "bar.battery-skin": r"use (?:hearts|a potion|segments) for (?:my |the )?battery(?: level)?",
    "bar.values": r"(?:show|hide) (?:the )?(?:actual )?(?:numbers|values|percentages) (?:next to|on|by) (?:the )?meters",
    "bar.sparklines": r"(?:show|hide|turn on|turn off) (?:the )?sparklines",
    "bar.pause-fullscreen": r"(?:stop|keep) refreshing (?:the )?meters behind a full ?screen game",
    "bar.app-icon-style": r"use (?:each app's own|original|deck) icon colors",
    "bar.island": r"stop (?:the )?island from popping up",
    "bar.prism-motion": r"make notifications appear without that flourish",
    "notices.enabled": r"bring back (?:the )?original notice style",
    "notices.position": r"move (?:the )?(?:notices|notifications) to (?:the )?(?:top|bottom) (?:left|right)(?: corner)?",
    "notices.duration": r"(?:make|set) (?:the )?notices? (?:last|stay|duration)(?: for| to)? \d+ ?(?:%|percent)",
    "style.color-scheme": r"(?:(?:turn|switch) on|use|enable|disable|switch to|turn off) (?:the )?(?:dark|light) mode|(?:turn|switch|set) (?:dark|light) mode (?:on|off)|switch (?:my )?apps to (?:a )?(?:dark|light) appearance",
    "cursor.size": r"(?:set|make|resize) (?:my |the )?(?:cursor|pointer)(?: size)?(?: to)? \d+ ?(?:px|pixels?)?",
    "windows.rounding": r"give (?:the )?windows square corners|make (?:the )?window corners square",
    "windows.blur": r"(?:turn (?:on|off)|disable|enable) (?:the )?blur behind windows",
}


def decide(request, change):
    """Return act, review or preview. Unsupported or broader changes require review."""
    if request.mode in ("preview", "question", "teach"):
        return "preview"
    if request.mode == "review":
        return "review"
    chosen = request.mode == "choice"
    text = request.text
    if isinstance(change, Plan) and change.undo and (chosen or text in UNDO):
        return "act"
    if isinstance(change, QuietRestore):
        return "act" if chosen or text in UNDO else "review"
    if isinstance(change, desk.Return):
        return "act" if chosen or text in UNDO else "review"
    if isinstance(change, desk.Draft):
        # Selecting a row is never consent to a new rule for future connections.
        if change.operation == "disable" and (chosen or text in desk.OFF):
            return "act"
        return "review"
    if isinstance(change, Stop):
        # Only an exact stop phrase or a live job button identifies a worker.
        return "act" if chosen or request.mode == "request" else "review"
    if isinstance(change, (Timed, QuietChange, Release)):
        # Only a full request with a bounded duration, a duration button
        # or the matching timer receipt can produce this proposal.
        return "act" if chosen or request.mode == "request" else "review"
    if isinstance(change, microphone.Probe):
        if chosen or request.mode == "request" and microphone.intent(text) == ("microphone.test", {}):
            return "act"
        return "review"
    if isinstance(change, screenshots.Pick):
        if chosen:
            return "act"
        # Copy replaces the current clipboard. With a typed request, show the picture first.
        if change.action in {"open", "reveal"} and request.mode == "request":
            goal = screenshots.intent(text)
            if goal and goal[0] == "screenshots." + change.action:
                return "act"
        return "review"
    if isinstance(change, windows.Visit):
        if chosen:
            if change.from_list and change.layout.bring(change.item):
                return "review"
            return "act"
        # A normal visit only changes focus. Show the destination before
        # rescuing one that would have to change workspaces or position.
        if request.mode == "request" and not change.layout.bring(change.item):
            if windows.intent(text) == ("windows.focus", dict(app=change.query)):
                return "act"
        return "review"
    if isinstance(change, awake.Lock):
        return "review"
    if isinstance(change, routines.Pause):
        return "act" if chosen else "review"
    if isinstance(change, routines.Receipt):
        return "act" if chosen or text in UNDO | routines.BACK or text == "end the scene" else "review"
    if isinstance(change, routines.Changes):
        if chosen:
            return "act"
        goal = routines.intent(text)
        if request.mode == "request" and goal and goal[0] == "routine.start" and goal[1]["mode"] == change.mode:
            return "act"
        return "review"
    if isinstance(change, awake.Change):
        if chosen or not change.minutes and text in UNDO:
            return "act"
        goal = ("awake.hold", {"minutes": change.minutes}) if change.minutes else ("awake.resume", {})
        return "act" if request.mode == "request" and awake.intent(text) == goal else "review"
    if isinstance(change, backlight.Change):
        if chosen or change.undo and text in UNDO:
            return "act"
        goal = backlight.intent(text)
        if request.mode == "request" and goal:
            if change.undo and goal[0] == "screen.backlight.restore":
                return "act"
            if (not change.undo and goal[0] == "screen.backlight" and goal[1]["minutes"] == change.minutes
                    and change.before.target(goal[1]["level"]) == change.step):
                return "act"
        return "review"
    if isinstance(change, power.Change):
        # Locked In may also suppress the automatic screen lock.
        if change.target == "locked-in":
            return "review"
        if chosen or change.undo and text in UNDO:
            return "act"
        wanted = power.intent(text)
        if request.mode == "request" and wanted and (
            wanted == ("power.set", dict(level=change.level, minutes=change.minutes))
            or wanted[0] == "power.restore" and (change.undo or change.level == "resume")
        ):
            return "act"
        return "review"
    if isinstance(change, sound.Change):
        old, new = change.before, change.after
        # A live call may hear someone immediately when this input opens.
        if new.kind == "input" and not new.muted and (old.muted or old.level == 0 < new.level):
            return "review"
        if new.level > 100 and not new.muted and (old.muted or new.level > old.level):
            return "review"
        if chosen or change.undo and text in UNDO:
            return "act"
        phrase = sound.intent(text, names=True)
        if phrase and request.mode == "request" and phrase[0] == ("sound.restore" if change.undo else "sound.set"):
            return "act"
        return "review"
    if isinstance(change, Move):
        if chosen:
            return "act" if change.exact else "review"
        if change.source.override:
            return "act" if text in UNDO | {"put my sound back", "put the sound back"} else "review"
        # Mixer accepts a partial app name for discovery. Only a full app name
        # and a single identified destination can move sound without a review.
        app = re.escape(normalized(change.source.app))
        if change.exact and re.fullmatch(rf"(?:bro )?(?:mixer )?move (?:my |the )?{app}(?:'s)?(?: sound| audio)? to .+", text):
            return "act"
        return "review"
    if isinstance(change, Change):
        if change.undo:
            return "act" if chosen or text in UNDO else "review"
        c = change.control
        if c.id in {"bar.profile", "bar.layout", "bar.power-button"}:
            return "review"
        if chosen:
            return "act"
        if parsed := match(text.split()):
            area, key, verb, value = parsed
            if (area, key) == (c.area, c.key) and (verb == "reset" or verb == "set" and value is not None):
                return "act"
        if re.fullmatch(_CLEAR.get(c.id, r"(?!)"), text):
            return "act"
        if c.id == "deck.name" and re.fullmatch(
                r"(?:switch (?:my )?deck to|use the deck|ride|(?:bro )?deck ride) [\w -]+|"
                r"(?:switch to|use|ride) (?:the )?[\w -]+ deck", text):
            return "act"
    return "review"
