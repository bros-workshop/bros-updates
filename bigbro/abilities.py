"""Contracts for local checks and proposals. No commands or approvals live here."""
from dataclasses import dataclass

import words as w

# What asking for it out loud does. An ability starts at once only when all four of these hold:
#   1. The words came out as one thing. decision.py judges that for each sentence, and he asks when they didn't.
#   2. “Put it back” returns it.
#   3. Nothing is lost, sent, bought, installed or shown to anyone.
#   4. It doesn't lower a guard: passwords, locking and its timing, privacy, a microphone or camera opening,
#      sharing, who may do what, sound over 100 percent.
# A guard has a direction. Mike, December 24, 2026: “Turning off the mic or the camera should happen without
# confirmation. Turning on should require confirmation”. So tightening one starts, loosening it waits, and
# “put it back” after turning the microphone off waits too: it's judged by where it ends up.
STARTS = "starts"
TIGHTENS = "tightens"  # starts, unless this particular change loosens a guard. The change says so itself (`guard`).
# Anything else is a key of words.WAITS: the short line that says why it waits for a hand.


@dataclass(frozen=True)
class Ability:
    inputs: dict
    needs: str
    changes: bool
    verify: str
    undo: str | None = ""  # None means there is no safe previous state to offer.
    said: str = "unstated"  # STARTS, TIGHTENS or why it waits. One that says nothing waits.


_READINGS = "open instrument"
_SETTING = "Lingo and Studio choice with a verified owner"
_VERIFY_SETTING = "reread the saved layer and effective value from the owner"
_PUT_BACK = "settings.restore"
_SOUND = "Mixer, live playback and an unambiguous output"
_GLOW = "Afterglow in the current desktop shell"
_TIMERS = "reminders/lib"
_SCENE = "the shell’s notification and Afterglow timers"
_PADS = "Hardware controller attachments"
REGISTRY = {
    "t3.follow": Ability({"context": tuple, "action": str, "message": (str, type(None))},
                         "a recent T3 announcement", False, "show the same thread or prepare a reviewed draft"),
    "t3.read": Ability({"brief": bool}, "a running T3 project", False, "show an unseen agent reply"),
    "t3.send": Ability({"draft": str}, "a reviewed T3 thread and message", True,
                       "recheck the destination and verify the T3 delivery receipt", None, said="sends"),
    "storage.disks": Ability({}, "local disk map", False, "check mount identity before counting allocated space"),
    "storage.home": Ability({}, "local Home drive", False, "rank allocated bytes on the same mount"),
    "desk.status": Ability({}, "a recognized external screen", False,
                           "compare the attached screen set with the Hardware rule"),
    "desk.choices": Ability({}, "desktop monitor events and an external screen", False,
                            "show current workspace destinations and a unique playback output"),
    "desk.remember": Ability({"workspaces": tuple, "speaker": bool}, "a reviewed selection on the same desk", True,
                             "recheck the connection, destinations, output and saved revision", "desk.restore",
                             said=STARTS),
    "desk.enabled": Ability({"enabled": bool}, "the same saved Hardware setup", True,
                            "read back whether the rule applies on later connections", "desk.restore", said=STARTS),
    "desk.forget": Ability({}, "the same saved Hardware setup", True,
                           "read back that no rule is saved for this desk", "desk.restore", said=STARTS),
    "desk.restore": Ability({}, "the exact receipt from this editor", True,
                            "confirm the previous rule at the next revision", "desk.remember", said=STARTS),
    "windows.find": Ability({"app": str}, "running compositor", False,
                            "match live app identities with workspaces and connected screens"),
    "windows.focus": Ability({"app": str}, "one live window", False,
                             "confirm the active window, visible workspace and connected screen", said=STARTS),
    "do.pause": Ability({}, "one local player", True, "read back that this player paused on this track", "do.play", said=STARTS),
    "do.play": Ability({}, "one paused local player", True, "read back that this player plays this track", "do.pause", said=STARTS),
    "do.next": Ability({}, "running compositor", False, "read back the desktop in front", "do.desk", said=STARTS),
    "do.previous": Ability({}, "running compositor", False, "read back the desktop in front", "do.desk", said=STARTS),
    "do.desk": Ability({"number": int}, "running compositor", False, "read back the desktop in front", "do.desk", said=STARTS),
    "do.open": Ability({"app": str}, "one installed app by that exact name", False, "start it once", said=STARTS),
    "do.shot": Ability({}, "running desktop shell", False, "save one picture in Pictures on this PC", said=STARTS),
    # Locking, sleep and Phone going off start without a way back by voice: the password, any key and Phone's button are the way back.
    "do.lock": Ability({}, "Bouncer", True, "confirm the lock is up", None, said=STARTS),
    "do.phone-off": Ability({}, "Phone", True, "confirm Phone counts as off, then its own card takes the helper out", None, said=STARTS),
    "do.sleep": Ability({}, "logind and the power menu", True, "sleep only if the same programs hold it back", None,
                        said=TIGHTENS),
    "do.shutdown": Ability({}, "the power menu", True, "the power menu closes apps and says what refuses", None, said="ends-session"),
    "do.reboot": Ability({}, "the power menu", True, "the power menu closes apps and says what refuses", None, said="ends-session"),
    "do.logout": Ability({}, "the power menu", True, "the power menu closes apps and says what refuses", None, said="ends-session"),
    "plugged.wifi": Ability({"on": bool}, "NetworkManager and a Wi-Fi adapter", True, "read the radio back", "plugged.wifi", said=STARTS),
    "plugged.airplane": Ability({"on": bool}, "NetworkManager", True, "read the radios back", "plugged.airplane", said=STARTS),
    # Plugging it in again is the way back. A drive that is in use stays open, so nothing is lost.
    "plugged.eject": Ability({"drive": str}, "UDisks and one removable drive", True, "no part of it is open afterward", None,
                           said=STARTS),
    "windows.recover": Ability({"app": str}, "one stranded or parked window", True,
                               "confirm this same window on the current workspace, visible and active", None,
                               said="no-return"),
    "screenshots.folder": Ability({"capture": str}, "local capture folders and active shortcuts", False,
                                  "identify the latest saved screenshot and show a bounded preview"),
    "screenshots.folders": Ability({"capture": str}, "active shortcuts and local desktop settings", False,
                                   "distinguish clipboard, region and full-screen destinations"),
    "screenshots.open": Ability({"capture": str}, "one saved capture", False,
                                "recheck identity and ask the local image viewer to open it", said=STARTS),
    "screenshots.reveal": Ability({"capture": str}, "one saved capture and Files", False,
                                  "verify the selected file and the FileManager1 reply", said=STARTS),
    "screenshots.copy": Ability({"capture": str}, "one saved capture and the clipboard", True,
                                "compare the image returned by the clipboard with the selected file", None,
                                said="clipboard"),
    "words.window": Ability({}, "the window in use and Word Grab", True,
                            "Word Grab says how many words it copied", None, said="clipboard"),
    "changes.recent": Ability({}, "local change history", False,
                              "time-order recorded changes and offer only the matching live setting receipt"),
    "changes.filter": Ability({"period": str, "category": str}, "local change history", False,
                              "filter by local day and owner, label unavailable records"),
    "backup.personal": Ability({"action": str}, "Backpack", False, "show status or offer the shared review"),
    "backup.ready": Ability({}, "removable drive mounted in Files", False,
                            "check mount identity, write access, room and any failed readback"),
    "backup.choices": Ability({}, "local Home folders", False, "offer available folders and eligible drives"),
    "backup.run": Ability({"folder": str, "drive": str}, "local folder and separate removable drive", True,
                          "flush, compare lengths and source snapshot, recheck every block when enabled", "backup.stop",
                          said="copies"),
    "backup.stop": Ability({}, "active copy or folder check", True,
                           "check the stopped receipt, leave unfinished work labeled", "backup.run",
                           said="starts-over"),
    "backup.show": Ability({}, "completed copy", False, "check the drive and folder before offering Files"),
    "kit.offer": Ability({}, "the pinned speech kit", False, "read what is on the disk and how far its download is"),
    "jobs.list": Ability({}, "local work receipts", False, "check live workers and report progress and results"),
    "jobs.status": Ability({"job": str}, "local work receipt", False, "recheck the worker or its final receipt"),
    "jobs.stop": Ability({"job": str}, "one identified running or queued job", True,
                         "signal only the selected worker and check its final receipt", "jobs.retry",
                         said="starts-over"),
    "jobs.retry": Ability({"job": str}, "a stopped or failed job", False,
                          "inspect the current inputs and offer a fresh review"),
    "power.level": Ability({}, "Send", False, "read the applied level, manual choice, timer and automatic rule"),
    "power.options": Ability({}, "Send", False, "show the three power levels and their effects"),
    "power.set": Ability({"level": str, "minutes": int}, "running Send watcher", True,
                         "confirm the selected rule, deadline and completed effects", "power.restore", said=TIGHTENS),
    "power.restore": Ability({}, "current Send timer or receipt", True,
                             "check the earlier pin or the automatic rule against current inputs", "power.set",
                             said=TIGHTENS),
    "performance.slow": Ability({}, _READINGS, False, "compare recent counters, memory and pressure"),
    "performance.loud": Ability({}, _READINGS, False, "compare fan, temperature and CPU readings"),
    "performance.self": Ability({}, _READINGS, False, "inspect the instrument process group"),
    "process.inspect": Ability({"subject": str}, _READINGS, False,
                               "match one displayed group, process name or PID in the same reading"),
    "process.rank": Ability({"order": str}, _READINGS, False,
                            "use the summed CPU or memory of the programs in the latest reading"),
    "readings.history": Ability({}, _READINGS, False,
                                "show the busiest retained reading, its time and any gaps in coverage"),
    "readings.inspect": Ability({"topic": str, "minutes": int}, _READINGS, False,
                                "select a retained sample or a measured change of external power, never fill a gap"),
    "playback.list": Ability({}, "Mixer", False, "read stream links and saved routes"),
    "playback.level": Ability({}, "Mixer", False, "read the default output level and mute state"),
    "sound.levels": Ability({"target": str}, "Mixer", False,
                            "read device levels and named playback or recording links without opening a stream"),
    "sound.set": Ability({"target": str, "action": str, "value": (int, bool), "exclude": str}, "one current Mixer target", True,
                         "check device and stream serials, levels, mute state and route before and after", "sound.restore",
                         said=TIGHTENS),
    "sound.restore": Ability({}, "a matching Mixer receipt", True,
                             "restore the earlier level or mute state on the same nodes", "sound.set", said=TIGHTENS),
    "microphone.test": Ability({}, "visible meter and an explicitly selected input", False,
                               "match the live input and serial, watch levels for ten seconds and release the meter",
                               said="microphone"),
    "mics.which": Ability({}, "Mixer", False, "read the microphone in use and what else could be"),
    "mics.headphones": Ability({}, "something in the headphone jack", False,
                               "note that it has no microphone, so the jack isn't asked about again"),
    "mics.use": Ability({"target": str}, "Mixer and one connected microphone", True,
                        "read back the microphone in use", "mics.back", said=TIGHTENS),
    "mics.back": Ability({}, "the microphone this session chose, still in use", True,
                         "read back the earlier microphone", "mics.use", said=TIGHTENS),
    "playback.route": Ability({"app": str}, _SOUND, False, "match live stream identities"),
    "playback.move": Ability({"app": str, "output": str, "seconds": int}, _SOUND, True,
                             "reread live links, saved route and Mixer timer", "playback.restore", said=STARTS),
    "playback.restore": Ability({}, "active Mixer override", True, "check links and removal of the timer",
                                "playback.move", said=STARTS),
    "speakers.use": Ability({"target": str}, "Mixer and one connected output", True,
                            "read back the chosen default and the output in effect", "speakers.back", said=STARTS),
    "speakers.back": Ability({}, "the output this session chose, still chosen", True,
                             "read back the earlier output or the automatic choice", "speakers.use", said=STARTS),
    "settings.read": Ability({"setting": str}, _SETTING, False, "read saved and inherited values"),
    "settings.list": Ability({"setting": str}, _SETTING, False,
                             "filter the owner's choices, show the current value and one preview at a time"),
    "settings.choices": Ability({"setting": str, "direction": str}, _SETTING, False,
                                "filter owner choices and bounds against the current value"),
    "settings.change": Ability({"setting": str, "value": (bool, int, float, str)}, _SETTING, True,
                               _VERIFY_SETTING, _PUT_BACK, said=TIGHTENS),
    "settings.reset": Ability({"setting": str}, _SETTING, True, _VERIFY_SETTING, _PUT_BACK, said=TIGHTENS),
    "settings.restore": Ability({}, "unchanged most recent settings receipt", True, _VERIFY_SETTING,
                                "settings.change", said=TIGHTENS),
    "hush.start": Ability({}, "Mixer and Do Not Disturb", True,
                          "verify the reviewed output is muted and notifications are quiet", "hush.restore",
                          said=STARTS),
    "hush.restore": Ability({}, "matching output and notification hold", True,
                            "check only the switches changed by the quiet card", "hush.start", said=STARTS),
    "timer.ask": Ability({"text": str}, _TIMERS, True,
                         "read the day and time in the sentence, ask when it could be two, then set the unit and save", "timer.restore",
                         said=STARTS),
    "timer.list": Ability({}, _TIMERS, False, "read the reminders, timers and alarms that are set"),
    "timer.choices": Ability({}, _TIMERS, False, "offer three lengths and accept a spoken one"),
    "timer.set": Ability({"seconds": int, "label": str}, _TIMERS, True,
                         "set the timer's unit, look whether it waits, then save it", "timer.restore", said=STARTS),
    "timer.cancel": Ability({"which": str}, "matching timers", True, "take the timer out before its unit can ring",
                            "timer.restore", said=TIGHTENS),    # clearing several waits: the change says so
    "timer.restore": Ability({}, "the last change to them", True, "set them again as they were", "timer.ask", said=STARTS),
    "awake.status": Ability({}, "Zone idle watcher", False, "read the current stay-awake timer and its owner"),
    "awake.choices": Ability({}, "Zone idle watcher", False, "offer lengths only when the timer is free"),
    "awake.hold": Ability({"minutes": int}, "available Zone timer on an unlocked screen", True,
                          "verify the new timer, ticket and time remaining", "awake.resume", said=STARTS),
    "awake.resume": Ability({}, "matching stay-awake timer", True,
                            "read back a cleared ticket and the usual timers", "awake.hold", said=STARTS),
    "awake.lock": Ability({}, "active stay-awake timer and Bouncer", True,
                          "ask Bouncer whether the screen locked", None, said=STARTS),
    "barclock.write": Ability({"text": str}, "Top Shelf and an example of a clock", True,
                              "read back what the bar's clock says", "barclock.restore", said=STARTS),
    "barclock.restore": Ability({}, "the bar's clock as this session left it", True, "read back what the bar's clock says",
                                "barclock.write", said=STARTS),
    "notices.status": Ability({}, "notification owner", False, "check Do Not Disturb and its timer"),
    "notices.choices": Ability({}, "notification owner", False, "offer timers only when the switch is free"),
    "notices.quiet": Ability({"minutes": int}, "available Do Not Disturb switch", True,
                             "reread the shell's timer identifier, deadline and active switch", "notices.resume",
                             said=STARTS),
    "notices.resume": Ability({}, "matching notification timer", True,
                              "check the timer ended and read the remaining switch state", "notices.quiet",
                              said=STARTS),
    "routine.menu": Ability({}, "open instrument", False, "list the built-in setups"),
    "routine.status": Ability({}, "local session", False, "read the current checklist receipt"),
    "routine.sound": Ability({}, "running Movie Night and Mixer", False,
                             "offer a current film stream and usable destinations for the remaining time"),
    "routine.start": Ability({"mode": str, "minutes": int}, "the available local owners", True,
                             "check each change separately and keep each verified return ticket", "routine.restore",
                             said=STARTS),
    "routine.restore": Ability({}, "the matching checklist receipt", True,
                               "check each owner's ticket and the result after returning it", "routine.start",
                               said=STARTS),
    "media.pause": Ability({"player": str}, "one visible player with pause and play controls", True,
                          "check the same player and track have paused", "media.resume", said=STARTS),
    "media.resume": Ability({}, "a paused player on this checklist", True,
                           "confirm the same track, position and player before resuming", "media.pause", said=STARTS),
    "scene.status": Ability({}, _SCENE, False, "match both shell timer identifiers and end times"),
    "scene.choices": Ability({"colors": str}, _SCENE, False, "check for an existing timer and stable colors"),
    "scene.hold": Ability({"colors": str, "minutes": int}, _SCENE, True,
                          "check both timer identifiers, common deadline and actual screen colors", "scene.resume",
                          said=STARTS),
    "scene.resume": Ability({}, "an active scene receipt", True,
                            "verify the remaining matching timers ended and the usual settings resumed", "scene.hold",
                            said=STARTS),
    "screen.status": Ability({}, _GLOW, False, "inspect the displayed warmth, schedule and timer"),
    "screen.brightness": Ability({}, "Hardware and optional Afterglow", False,
                                 "compare actual and requested backlight with the shell's displayed light"),
    "screen.backlight": Ability({"level": (int, str), "minutes": int}, "one built-in backlight in Top Shelf", True,
                                "read back the raw step, previous step, ticket and deadline", "screen.backlight.restore",
                                said=STARTS),
    "screen.backlight.choices": Ability({"level": (int, str)}, "one built-in backlight in Top Shelf", False,
                                        "show the target and the supported timer choices"),
    "screen.backlight.restore": Ability({}, "matching panel change", True,
                                        "verify the original step and the cleared ticket", "screen.backlight",
                                        said=STARTS),
    "screen.durations": Ability({"mode": str}, _GLOW, False, "check for a competing timer or a held choice"),
    "screen.time": Ability({"mode": str, "minutes": int}, _GLOW, True,
                           "check the shell timer, schedule, settled color and outputs", "screen.restore", said=STARTS),
    "screen.restore": Ability({}, "matching Afterglow timer", True,
                              "verify the override ended and the current schedule took over", "screen.time",
                              said=STARTS),
    **{"hardware.displays." + action: Ability({}, "Hardware display editor", False,
                                              "show a button to open a timed preview in Displays")
       for action in ("open", "mirror", "extend", "laptop-off", "laptop-on", "restore", "reset", "identify", "fit-tv")},
    "hardware.menu": Ability({}, "Hardware", False, "list available device checks"),
    "battery.read": Ability({}, "system battery counters", False,
                            "check charge, direction, current rate, external power and design capacity"),
    "battery.inspect": Ability({"topic": str, "minutes": int}, "system battery counters", False,
                               "compare current runtime with a duration or inspect charger or battery health"),
    "hardware.model": Ability({}, "Spotter machine record", False, "read only the reported make and model"),
    "hardware.camera": Ability({}, "Hardware", False, "list capture interfaces without opening a camera"),
    "controller.status": Ability({}, _PADS, False, "read controller names and bus types"),
    "controller.charge": Ability({}, _PADS, False, "match a device battery to its controller attachment"),
    "controller.order": Ability({}, _PADS, False, "read kernel joystick order without inferring game assignments"),
    "controller.inspect": Ability({"handle": str}, _PADS, False, "refresh the selected attachment"),
    "controller.buttons": Ability({"handle": str}, "selected joydev attachment and a visible Stop button", False,
                                  "wait for one new button press on the same attachment"),
    "controller.stop": Ability({}, "open controller test", False, "release the input descriptor"),
    "network.route": Ability({}, "kernel routing tables", False, "compare default routes across both IP families"),
    "network.wifi": Ability({}, "Hardware and the NetworkManager cache", False,
                            "check radio blocks, association and comparable signal readings"),
    "network.ethernet": Ability({}, "Hardware and the kernel network driver", False,
                                "compare carrier, negotiated speed, duplex and the current route"),
    "network.bluetooth": Ability({}, "Top Shelf Bluetooth snapshot", False,
                                 "separate active connections from paired and nearby devices"),
    "printer.status": Ability({}, "Hardware and local CUPS", False, "check queue state, accepting flag and reasons"),
    "printer.jobs": Ability({}, "local CUPS", False, "match the current person's active jobs to their queues"),
    "printer.default": Ability({}, "local CUPS", False, "match the scheduler's default to a visible queue"),
}


def validate(name, inputs):
    """Type checking only. Owners still enforce identity, allowed values, scope and freshness."""
    spec = REGISTRY.get(name)
    if spec is None or inputs.keys() != spec.inputs.keys():
        raise ValueError(name)
    for key, value in inputs.items():
        expected = spec.inputs[key]
        if type(value) not in (expected if isinstance(expected, tuple) else (expected,)):
            raise ValueError(key)


def hold(change):
    """Why this change waits for a hand when it was asked for out loud. Nothing means it can start."""
    name = getattr(change, "ability", None)
    if name is None and (steps := getattr(change, "steps", ())):  # a group from a brief: every step has to pass
        return next(filter(None, (hold(step.change) for step in steps)), "")
    said = REGISTRY[name].said if name in REGISTRY else "unstated"
    if said in (STARTS, TIGHTENS):
        said = getattr(change, "guard", "")
    return w.WAITS[said] if said else ""
