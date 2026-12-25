"""A first finding and one next step, drawn from the checks in a selected brief."""
import json
import re
import shutil
import subprocess

from lingo import env, state, stats
import abilities
import controls
import diagnose
import battery
import playback
import preferences
import voice_setting
import words as w

# As grammar.normalize leaves them: it drops the "can you" from "can you hear me".
HEARING = {"are you listening", "are you listening to me", "hear me", "who can hear me", "do you record me",
           "do you send my voice anywhere", "do you save what i say"}
SHARING = {"is this private", "is it private", "does anything leave my computer", "does this send my data anywhere",
           "is this computer spying on me"}
STOP_LISTENING = {"stop listening", "stop listening to me"}


def waiting_for_phrase():
    try:
        return voice_setting.read().get("hey_bro") is True
    except (ValueError, OSError):
        return False


def hearing(session, text):
    """What opens the microphone now, and what becomes of the words. Every line here has to stay true."""
    phrase, waiting, choices = voice_setting.phrase(), waiting_for_phrase(), []
    leaves = w.LEAVES_T3 if shutil.which("t3") else w.LEAVES_NOTHING
    if not voice_setting.kit():
        title, body = w.NO_EARS, f"{w.NO_EARS_BODY} {leaves}"
    else:
        if (env.state_dir() / "mixer/microphone-off").exists():
            title, body = w.MIC_OFF, ""
        elif waiting:
            title, body = w.WAITING.format(phrase=phrase), w.WAITING_BODY
        else:
            title, body = w.ON_REQUEST, w.ON_REQUEST_BODY
        body = f"{body} {w.HEARD_HERE} {leaves}".strip()
        if waiting:
            choices.append(session.plans.button(w.STOP_WAITING.format(phrase=phrase), session.ask, "turn off hey bro"))
    if text in SHARING:
        body += " " + privacy()
        choices.append(session.preferences.item("Open Privacy", ("studio", preferences.PAGES["privacy"]), "apps"))
    return dict(title=title, body=body, choices=choices, guided=True)


def alternative(session, text):
    """A familiar task outside the briefs can still have a useful local shortcut."""
    if text in HEARING | SHARING | STOP_LISTENING:
        return hearing(session, text)
    if re.fullmatch(r"(?:open|launch|start) (?:(?:my|the|a) )?(?:web )?browser", text):
        return dict(title="Press Alt+I to open your browser.")
    if re.fullmatch(r"(?:power off|shut down|(?:power|shut) (?:it|this|the computer|my laptop) (?:off|down))"
                    r"(?: now)?(?: please)?(?: i am done)?", text):
        return dict(title="I can’t shut down from here.", body="Press Super+Alt+C and choose Shut down.")
    if re.fullmatch(r"lock (?:it|(?:the |my |this )?(?:screen|computer|laptop|pc))", text):
        return dict(title=KEYS["Super+L"])
    if re.fullmatch(r"take a screenshot|screenshot(?: this)?", text):
        return dict(title=KEYS["Super+Print"])
    if text in {"who are you", "what are you"}:
        return dict(title=w.WHO.format(name=w.UI["name"]), body=w.WHO_BODY, choices=session.suggestions(here=True))
    if re.match(r"(?:(?:change|replace|pick|choose|set) (?:my |the |a )?(?:new )?|new )"
                r"(?:wallpaper|desktop background|background (?:picture|image|for (?:my|the) desktop))\b", text):
        button = session.preferences.item("Open Wallpapers", ("studio", preferences.PAGES["wallpaper"]), "apps")
        return dict(title="You can pick a new picture in Wallpapers.", choices=[button])
    if (re.fullmatch(r"(?:play|put on) (?:some .+|(?:my |a |the )?(?:music|playlist|song|album)(?: .+)?)", text)
            and not re.search(r"\b(?:games?|videos?|movies?|sound|audio|instead|but|cannot|not)\b", text)):
        return dict(title="I can’t start music here.", body="Press Super+Space and open your music player.")
    if re.match(r"(?:help me )?(?:write|compose|draft) .+\b(?:message|card|poem|letter|email)\b", text):
        return dict(title="I can’t write that for you.", body="Press Alt+W for WordCraft or Alt+N for the Pad.")
    if (re.match(r"(?:search (?:the )?(?:web|internet)|(?:look up|buy|order|shop for) .+ online)\b", text)
            or re.search(r"\b(?:buy|find|choose|pick) (?:\w+ ){0,4}(?:gift|present)s?\b", text)
            or re.search(r"\b(?:weather forecast|forecast for|going to (?:rain|snow))\b", text)
            or re.match(r"(?:what time|when) .+\bkick ?off\b", text)):
        return dict(title="I can’t look that up online.", body="Press Alt+I to open your browser.")
    return None


def power(check_sleep):
    ac, batteries = battery.source()
    facts = []
    if ac is not None:
        facts.append("You’re plugged in." if ac else "You’re unplugged.")
        if check_sleep:
            try:
                settings = json.loads(diagnose.command("zone", "settings"))
                delay = settings["ac.suspend" if ac else "battery.suspend"]
                if type(delay) is int and delay >= 0:
                    if delay:
                        facts.append(f"BrOS is set to sleep after {playback.duration(delay)} of inactivity. That can pause the job.")
                    else:
                        facts.append("Automatic sleep is off on this power source.")
            except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError):
                facts.append("I can’t read your sleep timer.")
    if (pct := stats.battery_reading(batteries).capacity) is not None:
        facts.append(f"Your battery is at {pct}%.")
    return " ".join(facts)


def privacy():
    try:
        snapshot = json.loads(diagnose.command("privacy", "status", "--json"))
        saved = snapshot["saved"]
        if snapshot["shell_running"] is True and saved and set(saved.values()) <= {"on", "off", "official", "none", "all"}:
            on = [k.replace("_", " ") for k, v in saved.items() if v in ("on", "official", "all")]
            if on:
                return "Your desktop can go online for " + ", ".join(on) + "."
            return f"All {len(saved)} desktop sharing switches are off."
    except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError):
        pass
    return "I can’t read your saved privacy switches right now."


def screen_count():
    try:
        rows = json.loads(diagnose.compositor("-j", "monitors") or "null")
        if isinstance(rows, list) and rows:
            return "BrOS sees one active screen." if len(rows) == 1 else f"BrOS sees {len(rows)} active screens."
    except ValueError:
        pass
    return "I can’t count the active screens here."


# A reference is a lookup key, never a command. Only use adapters that can read
# without starting a scan, a live test, a timer or a selection.
READ = {
    "playback.list": "playback.level", "sound.levels": "playback.level",
    "camera.preview": "hardware.camera", "bluetooth.status": "network.bluetooth",
    "network.status": "network.route",
    "screen.backlight": "screen.brightness", "screen.time": "screen.status",
    "notices.quiet": "notices.status", "bro what controllers do i have": "controller.status",
}
# A read-only contract alone is insufficient. Ending a test, opening a menu
# and starting a scan are also registered as non-writing operations.
OBSERVE = {
    "hardware.camera", "hardware.model", "controller.status", "controller.charge", "controller.order",
    "network.route", "network.wifi", "network.ethernet", "network.bluetooth",
    "printer.status", "printer.default", "printer.jobs", "screen.status", "screen.brightness",
    "notices.status", "playback.level", "performance.slow", "performance.loud", "scene.status", "power.level",
}
PAGES = {
    "privacy.read": ("Privacy", "privacy"), "update.status": ("Updates", "updates"),
    "motion.calm": ("Effects", "fx"),
}
KEYS = {
    "Alt+Tab": "Press Alt+Tab. The window just below this one is the last place you were working.",
    "Super+Tab": "Press Super+Tab to find the window before you open a second copy.",
    "Super+Space": "Press Super+Space and type the first few letters of an app’s name.",
    "Alt+N": "Press Alt+N and start typing. The Pad saves as you go.",
    "Super+Print": "Close anything private first. Super+Print saves the whole screen and copies it too.",
    "Super+L": "Press Super+L to lock the screen.",
    "Super+Ctrl+Alt+B": "Press Super+Ctrl+Alt+B to stop the effects.",
    "Super+X": "Press Super+X to open the shelf.",
}


def next_step(brief):
    # Only an unconditional instruction is suitable here. In particular,
    # command examples can contain a different person's app or device.
    for step in brief.do:
        if step.when:
            continue
        use = step.until if step.use in brief.missing else step.use
        if use == "storage.home":
            continue
        if use == "bro quick demo":
            return "Close anything private. Type “bro quick demo” in a terminal. Any key ends the show."
        if use == "bro mute the sound":
            return "The mute key stops sound right away."
        if use.startswith("by hand: ") and step.back != "never":
            task = use.removeprefix("by hand: ")
            # A weak topic match must never tell someone to force a shutdown,
            # erase something or disconnect a device.
            if "power button" in task:
                return "Did liquid get on the computer?"
            if task.startswith(("look ", "check ", "use ", "open ", "save ", "copy ", "say ", "leave the lid ")):
                return task[:1].upper() + task[1:].rstrip(".") + "."
        if use in brief.shortcuts:
            return KEYS.get(use, "")
        break
    if brief.do and brief.do[0].use == "storage.trash":
        return "If it was a file, open Trash in Files. Choose Restore to put it back where it was."
    if "keyboard.layout" in brief.missing and "Alt+N" in brief.shortcuts:
        return "Press Alt+N and try a few letters in the Pad. Which key did you press, and what appeared?"
    if "bro open apps" in brief.commands:
        return "Open Apps and search for what you want to make. You can browse by category, too."
    if "comfort.larger" in brief.missing:
        return "I can show you larger sizes for menus and labels."
    if "Super+Ctrl+Alt+B" in brief.shortcuts:
        return KEYS["Super+Ctrl+Alt+B"]
    return ""


def answer(plans, brief):
    session = plans.session
    look = brief.sections["Look first"]
    checks = re.findall(r"`([^`]+)`", look)
    steps = [s.use for s in brief.do if not s.when]
    refs = list(dict.fromkeys(checks + steps + brief.missing + brief.abilities))
    # The current hardware and text checks can cover part of these gaps.
    priority = [key for key in ("bluetooth.status", "camera.preview", "comfort.larger") if key in steps]
    if "screen.mirror" in brief.missing and "second screen" in look:
        priority.append("screen.list")
    search = next((brief.commands[s.use].removeprefix("apps search ") for s in brief.do
                   if brief.commands.get(s.use, "").startswith("apps search ")), "")
    tip = next_step(brief)
    question = re.search(r"Ask(?: two things)?: \*\*([^*]+\?)\*\*", brief.sections["What they're after"])
    facts = []
    button = None
    if not look.startswith("Nothing"):
        if "battery.read" in checks or re.search(r"\b(charger in|low battery|on battery|the plug)\b", look, re.I):
            if line := power("bro when does it sleep" in checks):
                facts.append(line)
                if "battery.read" in checks:
                    button = plans.button(w.BATTERY_NOW, session.plan, "battery.read")
            elif "battery.read" in checks:
                facts.append("I can’t read your battery here.")
        for key in priority + checks + steps:
            if key == "bro why this level":
                send = state.send()
                if label := diagnose.LEVELS.get(send["level"]):
                    facts.append(f"{label} is pinned." if send["pin"] == send["level"] else f"{label} is active.")
                else:
                    facts.append("I can’t read the power level here.")
                button = session.preferences.item("Open Power", ("studio", preferences.PAGES["power"]), "apps")
                break
            if key == "bro which deck is this":
                deck = state.deck()
                if deck["title"]:
                    facts.append(f"You’re using the {deck['title']} Deck.")
                else:
                    facts.append("I can’t tell which Deck is active.")
                button = session.preferences.item("Browse Decks", ("studio", preferences.PAGES["deck"]), "apps")
                break
            if key == "changes.recent" and "changes" in session.actions:
                button = plans.button("See what changed", session.plan, key)
                break
            if key == "storage.home" and key in checks:
                disk = session.readings.frames[-1].get("disk")
                if disk and "free" in disk:
                    facts.append(f"You’ve got {plans.session_size(disk['free'])} free on the drive that holds Home.")
                if "backup.run" in steps:
                    button = plans.button("Choose a folder to back up", session.plan, "backup.choices", icon="folder")
                elif search:
                    tip = f"If you need an app, search for “{search}” in Apps."
                    button = session.preferences.item("Open Apps", ("apps",), "apps")
                elif "awake.hold" not in refs:
                    button = plans.button("See which folders take the most space", session.plan, key, icon="drive")
                break
            if key == "privacy.read":
                facts.append(privacy())
                break
            if key == "screen.list":
                facts.append(screen_count())
                button = session.devices.page("display")
                break
            if key == "comfort.larger":
                try:
                    size = controls.lookup("style", "font-ui-size").read().value
                    facts.append(f"Menus and labels use {size:g} pt text.")
                    button = plans.button("Try larger text", session.preferences.request, "style", "font-ui-size", "set", "larger")
                except preferences.ERRORS:
                    button = session.preferences.item("Open Appearance", ("studio", preferences.PAGES["style"]), "apps")
                break
            name = READ.get(key, key)
            if name in OBSERVE and not abilities.REGISTRY[name].changes:
                view = session.plan(name)
                facts.append(view["title"])
                if name == "screen.status":
                    button = plans.button("Check Afterglow", session.plan, name)
                elif name == "power.level":
                    button = plans.button(w.POWER, session.plan, name, icon="bolt")
                elif name == "playback.level" and "sound.levels" not in steps:
                    button = plans.button("See where each app is playing", session.plan, "playback.list")
                elif name in {"network.bluetooth", "printer.status", "network.route"}:
                    page = {"network.bluetooth": "bluetooth", "printer.status": "printer", "network.route": "wifi"}[name]
                    button = session.devices.page(page)
                    if not tip:
                        tip = view.get("body", "")
                break
    if "awake.hold" in refs:
        button = plans.button(w.AWAKE_MENU, session.plan, "awake.choices", icon="clock")
        tip = w.AWAKE_AWAY if brief.id == "finish-while-away" else w.AWAKE_PLAYING
    if not button:
        for ref in refs:
            if ref in PAGES:
                label, area = PAGES[ref]
                if area in preferences.PAGES:
                    button = session.preferences.item("Open " + label, ("studio", preferences.PAGES[area]), "apps")
                    break
            if ref == "notices.quiet":
                button = plans.button("Choose how long to quiet notifications", session.plan, "notices.choices")
                break
    if not button and brief.settings:
        area, _, key = brief.settings[0].partition(".")
        if control := controls.lookup(area, key):
            try:
                facts.append(f"{control.title} is set to {control.label(control.read().value)}.")
            except preferences.ERRORS:
                pass
            button = plans.button("See " + control.title, session.preferences.request, area, key)
    if not tip and question:
        tip = question[1]
    if not tip and not button and brief.shortcuts:
        tip = KEYS.get(brief.shortcuts[0], "")
    if tip:
        facts.append(tip)
    if not facts and "notices.quiet" in steps:
        facts.append("I can quiet ordinary notifications for a while. Priority alerts can still come through.")
    return dict(eyebrow=brief.title, title=facts[0] if facts else "What happened just before that?",
                body=" ".join(facts[1:]), choices=[button] if button else [], guided=True)
