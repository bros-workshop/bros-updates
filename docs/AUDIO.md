# Audio: the Mixer, its operations and temporary moves

The Mixer is where BrOS sets **how loud each app is** and **where each app plays**. In the owner's words, a mixer
means "firefox at 80% volume, game at 50% volume, etc etc": per-app levels come first, and routing (Discord to the
headset, everything else on the speakers) is a feature of the mixer, not its definition.

There is one implementation, `mixer/mixer.py` (the component `mixer/`; its human title lives only in
`mixer/component.json`). Three things call it and nothing else changes audio state:

| Caller | How |
|---|---|
| The panel | Top Shelf's audio panel (`topshelf/plugin/panel_audio.luau`), opened from the volume capsule in the bar (below). It reads `bro mixer state --json` and acts through `bro mixer … --json`. |
| Sentences | `mixer/lingo.toml`: "set firefox to 80 percent", "move discord to my headset", "put my sound back", "mute my mic" and the rest (see below). |
| The command | `bro mixer …`, for scripts and for anyone who prefers it. People are taught sentences, not this command. |

The audio stack it drives ships in the base set: PipeWire 1.6.11, WirePlumber 0.5.19, pipewire-pulse and libpulse
(`installer/factory/target-packages.txt`). Nothing new is installed and nothing new stays running.

## The bar's volume capsule and the panel

The bar shows one capsule for sound (`topshelf/plugin/volcap.luau`): a speaker, the master level and a chevron.
Clicking the speaker or the level opens the Mixer at its first view (the apps); the chevron opens it with Details
(every device). The volume bars and the speaker open the same per-app mixer. The wheel steps the master by 5, never
past 100; right click mutes or unmutes. Every one of these is a `bro mixer … --json` call, and the capsule repaints
from the verified reply, not from the request. It replaces Noctalia's volume widget only when `replace_panels` is on.

What the panel promises:

- **Pending versus confirmed.** A level being changed shows in the accent color until the mixer's reply verifies it;
  a default change or a move shows "Moving to …" with a spinner and then the mixer's own reply. If the reply cannot
  be read, the panel says it could not confirm the change instead of claiming it.
- **A typed number goes where it was typed.** Digits typed on a row are applied with Enter only to that same app or
  device. If the row changed underneath (the app closed, the default output changed), nothing is set and the panel
  says so. Numbers above 150 are refused; Escape drops what was typed.
- **Ending a move says what happened.** "End now" reports whether the app went back, or whether someone had already
  moved it (the later change wins) or it had stopped playing.
- **An unplugged device is named.** An app that wants an unplugged device says so, and where it plays instead.
- **A row has a reason.** The first view leads with what plays now, then a connected phone, then one closed line of quiet
  apps somebody set something for. A quiet app at 100% on the default output isn't listed. `bro` can still set it by name.
  Details starts with the outputs.
- **Only outputs a person can use.** An HDMI or DisplayPort socket with nothing in it is left out, unless sound is going
  there. A display goes by its own name.
- **Closed means quiet.** The panel reads the graph about every two seconds only while open; the read is gated on a
  file in the runtime directory that closing removes, so no read starts after it closes.

## What the audio service remembers (and what that means for a person)

WirePlumber remembers, **per app**, its level, its mute and the output it was last moved to (`mixer/NOTES.md` has
the evidence). So:

- Setting Firefox to 80% means Firefox plays at 80% **from now on**, including after it restarts. Other apps and
  the master volume are unchanged, and the master does not change Firefox's own level.
- Moving Discord to the headset means Discord **keeps** using the headset next time, until it is moved again or told
  to follow the default. Every move says so on screen and in its reply.
- An app with several streams (a browser with several tabs) is **one** app: its level and route apply to all of its
  streams.
- An app that is silent now but has played before can still be set; the change applies the next time it plays.
  An app that has never played cannot be set (the mixer would have to guess its exact name).
- Apps are told apart by the name they give the audio service. Two games that report the same generic name (some
  Proton games report the Wine driver's name) share one level and one route. This needs checking on real hardware.

## The names people see

`core/lib/sound_names.py` turns the audio service's name into the one a person knows, for the Mixer, `bro` and Big Bro:
"BigBroVoice" is Big Bro, "discord" is Discord. An ordinary program's name comes from its entry in the app menu, then from
the list of programs Big Bro explains (`bigbro/processes.toml`). A sound engine or web view ("FMOD Audio", "Chromium",
"WEBRTC VoiceEngine") takes the name of the program it is in, and a Steam game's name comes from Steam's own list. When
such a program is closed, a saved volume can't say whose it was, so it reads "Some games", "Web apps" or "Voice calls".
Everything Big Bro says shares the ID `bros.bigbro`, so his two voices are one row with one volume.

## A phone's sound

A phone connected over Bluetooth has its own row while it is connected: how loud, and where it plays. It follows the default
output until it is moved. "Play my phone through the headphones" moves the phone alone, and it stays moved the next time that
phone connects, for music and calls alike. `mixer/wireplumber/phones.lua` makes that hold: WirePlumber would otherwise
file the phone under a name with the codec in it, and a call uses a different codec from music. It starts at the next sign-in.

Calls and Siri stay on the phone, sound included, until somebody presses Allow on its row. Then they come here, with this
PC's mic, and the row says when the phone is listening. Stop sends them back, in later calls too. They come or stay whole, because
Bluetooth carries a call's sound and its microphone as one line. Bluetooth keeps the answer for each phone: the row, the
pairing question and the Bluetooth panel all show and change that one. "Stop my phone using my mic" and "let my phone
use my mic" do the same.

## Operations

Every operation reads the graph, acts, then **reads back** and reports what it verified. Every change returns what
it would take to undo it. Failures say what state things are in, what was tried, and one next step.

| Operation | Command | Inputs | Reads back to verify | Undo | Safety |
|---|---|---|---|---|---|
| `audio.state` | `state [--json]` | — | — | — | read |
| `audio.route` | `route APP` | app | the app's chosen, effective and remembered destination | — | read |
| `audio.level` | `level APP` | app | the app's level and where it plays | — | read |
| `audio.default.set` | `default output\|input DEVICE` | device | chosen and effective default | previous default | changes |
| `audio.jack.set` | `jack headset\|headphones` | — | the kept answer and the microphone in use | the other answer | changes |
| `audio.device.volume` | `volume DEVICE N\|up\|down` | device, 0–150 or a 10-point step | the device's level | previous level | changes |
| `audio.device.mute` | `mute DEVICE on\|off\|toggle` | device | the device's mute | previous mute | changes |
| `audio.app.volume` | `app-volume APP N\|up\|down` | app, 0–150 or a 10-point step | every stream of the app, and the remembered level | previous level | changes |
| `audio.app.mute` | `app-mute APP on\|off\|toggle` | app | every stream, and the remembered mute | previous mute | changes |
| `audio.app.move` | `move APP DEVICE\|default` | app, device or "default" | every stream's chosen and effective device; the default and all other apps unchanged; the remembered route | previous route | changes |
| `audio.override.start` | `move APP DEVICE for DURATION` | app, device, duration | as move, plus the stored record and an armed timer | `back` | changes |
| `audio.override.end` | `back [APP\|all]` | app or all | as move | — | changes |
| `audio.override.list` | `overrides` | — | — | — | read |

Words resolve the way a person says them: "my headset", "headphones", "the speakers", "hdmi" pick a device by its
type (from PipeWire's own type information, never from its name); otherwise by its name. Apps by name. When a word
matches nothing or more than one thing, the reply lists what exists and nothing changes. "The game" works only if an
app is called that: the mixer does not guess which app is a game.

Levels run from 0 to 150 percent. Above 100 is shown as the real number (it can distort) and is reached only by
asking for the number; a relative "up" never crosses 100.

### Sentences (one taught form each; reasonable alternatives are accepted)

"set firefox to 80 percent" · "turn firefox down" · "turn firefox up" · "how loud is firefox" · "mute discord" ·
"unmute discord" · "move discord to my headset" · "move discord to my headset for an hour" · "put my sound back" ·
"let discord follow the default" · "where is discord playing" · "what is my audio doing" · "what moves are active" ·
"make my headset the default output" · "use the usb mic as my microphone" · "which mic are you using" ·
"my headset has a mic" · "these are just headphones" · "mute my mic" · "unmute my mic" ·
"set the volume to 50" · "mute the sound" · "unmute the sound" · "play my phone through the headphones" ·
"phone quieter" · "stop my phone using my mic" · "let my phone use my mic".

`bro sound …` belongs to Boombox (desktop sound packs) and `bro send …` to Send levels; mixer sentences use neither.

## Which microphone everyone hears

Every app that follows the default microphone hears the same one, Big Bro and Speak Easy included. WirePlumber picks
it as things are plugged in and out, with BrOS's rules (`mixer/wireplumber/mics.lua`, started by `bros-mics.conf`):

- **Plug in a headset and its mic takes over; unplug it and the one before is back.** Jack and USB both.
- **A person's own choice wins, and is remembered per device.** A microphone never seen before goes first, except a
  webcam's or a dock's: those never outrank a choice.
- **Bluetooth waits.** Opening a Bluetooth mic turns its music into phone-call sound, so it is offered once per
  headset and used by itself only when there is no other microphone.
- **A jack that can't tell** headphones from a headset gets one small card, "Do your headphones have a mic?". The
  answer is kept for that jack. "My headset has a mic" and "these are just headphones" change it at any time. After
  "They have a mic" the port is used even while the driver says it is not available.

The card comes from a systemd path unit and a one-shot helper (`mixer/mic_question.py`), so nothing stays open to
wait for it. Everything is in the person's own config, nothing runs as root, and if the script cannot start,
WirePlumber's own rules apply. The Mixer's hook installs it; it starts with the next sign-in. "Which mic are you
using" names the microphone in use and the others.

### When the driver has the jack wrong

Some laptops' sockets are described wrongly by their own firmware, and only the kernel's table of corrections, or an
option for the sound driver, can reach the microphone. A report from Bro Signal says which case it is, in its Sound
line: the computer's model number, the chip, how the sockets are wired, the correction the kernel picked and what
each socket feels right now.

**Prepared for Acer Nitro 5 laptops, not installed by anything.** The AN515-57 (model number 1025:1539) has a
correction in our kernel, but its mic socket can read empty after sleep or a replug. A fix was posted to the kernel's
sound list in September 2026 (Rithvik Vibhu, "ALSA: hda/realtek", second version September 15) and is not in 7.3.5.
Owners report that the driver's Dell headset wiring works instead. That is one root-owned file,
`/etc/modprobe.d/bros-headset-mic.conf`, and a restart:

```
options snd-hda-intel model=dell-headset-multi
options snd-sof-intel-hda-generic hda_model=dell-headset-multi
```

The two lines are for the two drivers such a laptop can use; the one not in use does nothing. Removing the file and
restarting undoes it. It replaces the kernel's own correction for that laptop, so check the speakers and the built-in
mic afterward. It has not been tried on a real one.

## Temporary moves: "use my headset for this call, then put me back"

A temporary move is an `audio.app.move` with an end. Rules:

1. **Start.** The app and device must each resolve to exactly one thing. The mixer records where the app was
   (`before`: its chosen device per stream, its remembered route, the default at the time), moves it, and arms one
   **transient, wall-clock systemd user timer** for the deadline (`systemd-run --user --on-calendar=<UTC time>`).
   Nothing stays running. If the timer cannot be armed, the move is taken back at once: a move that cannot end is
   not offered. Starting a second timed move for the same app keeps the original `before`, so "back" returns to
   where the person started.
2. **End (deadline or "put my sound back").** The mixer compares the app's current route with the override's device.
   If it is still the override's device, it restores `before` (a device that still exists, otherwise the default)
   and verifies. If anything else is there, a person or another tool changed it: the mixer leaves routing alone.
   Either way the record and the timer are removed.
3. **A deliberate change wins.** Moving the app by hand through the mixer cancels its timed move first. A change
   made with another tool (pavucontrol) is detected at the end by rule 2.
4. **Suspend.** The timer runs on the wall clock, so a suspend that crosses the deadline ends the move right after
   resume.
5. **Restart.** Transient timers do not survive a reboot or a restart of the user's service manager, so the session
   start (`core/libexec/bro-session`) runs `bro mixer reconcile` when a record exists: overdue moves end, the rest
   are re-armed. When no record exists, that line costs one file test and starts nothing.
6. **Visible.** Every active timed move is shown on its app's row with its end time and "End now", listed by
   "what moves are active", and logged to `$HYPRBRO_STATE/mixer/mixer.log`.

Records live in `$HYPRBRO_STATE/mixer/overrides.json` (written atomically).

**Call-end signal.** None is used yet. The likeliest signal is Discord closing its microphone stream when a call
ends, but that needs a real call to confirm, and watching for it would need a listener that stays running. The
explicit timer comes first; a call-end signal is added only once it is observed to be reliable and cheap.

## The shared contract (for the settings lane to lift)

Any BrOS action that a GUI, a sentence or a later caller can run is a **named operation** with:

- **name**: a dotted id (`audio.app.move`), declared once as a `[[command]]` in the owning component's `lingo.toml`;
- **inputs**: plain words, resolved strictly (no silent guesses; ambiguity lists the candidates and changes nothing);
- **safety**: `read` or `changes` in that `[[command]]`;
- **verify**: what it reads back after acting, and the reply states the verified result, not the request;
- **undo**: what it returns so the change can be reversed;
- **scope**: what the change affects ("this app from now on", "all apps that were not moved"), stated in the reply.

A **temporary override** is an operation plus an end, with these guarantees: it records the prior state; it ends on a
one-shot wall-clock timer with nothing left running; it is reconciled at session start; at its end it restores the
prior state only if the current state is still what it set (a later deliberate change always wins); it can be ended
early; and a failure to arm the end undoes the start.

## Studio

There is no Studio audio page yet (the settings GUI is being redesigned). The mixer declares no settings, so Studio's
check has nothing to flag. A future Studio page would need: the same `bro mixer state --json` read; a **draft** route
or level previewed without touching real streams until Apply (e.g. a draft diagram and draft numbers, then one Apply
that runs the operations); and the same wording about what sticks.

## How it is proven without ears

No test plays sound anywhere but a private null sink. `mixer/test/graph.sh` runs a private PipeWire graph inside a
user and mount namespace that hides the host's system bus, session bus, PipeWire and Wayland sockets and masks
`/dev/snd`, `/dev/rfkill`, `/dev/uinput`, input, USB, HID and camera devices; WirePlumber runs with its policy-only
profile and the run fails if any real device appears. `mixer/test/t_mixer.py` proves by reading the graph: moving
one app changes only that app; levels stay independent of the master and of other apps and survive the app's
restart; an unplugged device is reported as chosen versus effective; timed moves end, are superseded by a manual
move, survive a simulated suspend and a restart; ambiguity changes nothing.

## What only a person can check

1. Play music in Firefox and a video in another app. Set Firefox to 80 and the other to 50 in the Mixer. Both sound
   right, and changing the master does not change their balance.
2. Move one app to headphones: its sound comes out of the headphones and everything else stays on the speakers.
3. Unplug the headphones while that app plays: its sound continues on the speakers, and the Mixer says it wanted the
   headphones. Plug them back in and note whether the sound returns to them.
4. Connect the controller with a headset: note whether output jumps to the controller by itself, and whether the
   Mixer shows where each app plays.
5. In a Discord call, say "move discord to my headset for 30 minutes": the call is in the headset, the game stays on
   the speakers; at the end, Discord comes back. Then leave a call and note whether anything else changed.
6. Launch two Steam games, one after the other, set them to different levels: note whether the Mixer tells them apart.
7. Say whether the levels and meters feel right (does 50% sound like half?).

## For a later assistant (a few lines)

An assistant would call the same operations, show the same verified reply, and need the person's approval for every
`changes` operation: for a temporary move, the approval covers the stated device and end time. It must not call
anything outside these operations to change audio.
