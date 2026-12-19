+++
id = "no-sound"
kind = "troubleshooting"
topic = "sound"
checked = "2026.12.1+fb110388"
say = [
  "I can't hear the video",
  "there's no sound",
  "the sound isn't working",
  "my headphones are silent",
  "nothing comes out of the speakers",
  "the video has no audio",
  "the sound stopped",
  "I hear music but not the game",
  "why is it muted",
  "the audio disappeared",
  "a song is playing but I hear nothing",
]
near = { "turn the sound down" = "none", "mute the sound" = "none", "the sound moved when I plugged something in" = "sound-jumped", "move the sound to my headset" = "none", "nobody can hear me on calls" = "video-call", "the fan is making a sound" = "loud-fan", "strange noise from the laptop" = "loud-fan" }
abilities = ["playback.list", "playback.route", "playback.level", "playback.move", "playback.restore", "sound.levels", "sound.set", "sound.restore"]
missing = ["sound.test"]
do = [
  { card = "one app", when = "one app is going to the wrong place", use = "playback.move", back = "playback.restore" },
  { card = "one app", when = "they want it to end early", use = "bro put my sound back", back = "playback.move" },
  { card = "everything", when = "everything is going to the wrong place", use = "bro make my speakers the default output", back = "by hand: choose the other output in Mixer" },
  { card = "the level", use = "sound.levels", back = "nothing" },
  { card = "the level", when = "the output is muted", use = "sound.set", back = "sound.restore" },
  { card = "the level", when = "one app is muted", use = "bro unmute firefox", back = "by hand: mute it again" },
  { card = "the level", when = "it's turned down", use = "bro set the volume to 40", back = "by hand: set it again" },
  { card = "the hardware", when = "every stop looks fine", use = "sound.test", until = "by hand: try another output", back = "nothing" },
]

[commands]
"bro show the mixer" = "mixer state"
"bro make my speakers the default output" = "mixer default output speakers"
"bro unmute firefox" = "mixer app-mute firefox off"
"bro set the volume to 40" = "mixer volume default 40"
"bro put my sound back" = "mixer back"
+++
# Find the missing sound

## What they're after

The thing they were about to watch. Ask: **Is it one app, or everything?** If they're in the middle of a call, skip the question and go straight to the outputs.

## Look first

Sound makes four stops, so check them in the order it travels.

1. **Is the app playing?** `playback.list` shows apps making sound right now. Have them press play first. An app that isn't on the list is paused, muted inside its own window or stuck. Nothing further down the line will help.
2. **Where is it going?** `playback.route` names the output. A television, a projector or a headset in a drawer can all be taking the sound quite happily.
3. **Is that output muted or turned down?** `playback.level` reads the output in use. `bro show the mixer` prints every output and app, which is where one muted app gives itself away.
4. **Is the hardware on?** Headset power, the speaker's own knob, the cable.

## Think

The two facts to hold together are *what is playing* and *where it's going*. Sound that's dead and sound that's playing to an empty room are the same silence.

The usual cause is the second one, sound playing perfectly in the wrong place. Computers remember the last output an app used, and a screen that was unplugged this morning can still be the favorite.

The tempting answer is to restart, reinstall or blame a driver. Restarting sometimes works, which is why people believe in it, and it costs them everything they had open. Walk the four stops first. It takes a minute.

A route that looks right doesn't prove anyone can hear it. Big Bro sees links between an app and an output. He can't see a loose plug. Only the person can say it worked, so ask.

## Do

- **Wrong output, one app:** offer `playback.move` to the right one for an hour. It returns by itself, and `playback.restore` ends it early.
- **Wrong output, everything:** `bro make my speakers the default output`. This one stays.
- If **sound is muted**, check the output and the app with `sound.levels`. Use `sound.set` to unmute the one they choose. `sound.restore` puts the earlier setting back. For Firefox alone the sentence is `bro unmute firefox`.
- **Turned down:** `bro set the volume to 40`. Start low. Headphones may be on someone's ears.
- **App not on the list:** look for a mute button inside the app or on the browser tab, then close and reopen that one app.
- **All four stops fine:** try a different output. If that one works, the trouble is in the first one's cable, power or plug. `sound.test` would settle this with one tone.

`bro put my sound back` ends every timed move at once, even with Big Bro closed.

## Say

**Spoken:** Press play, and I'll see where the sound is going.

**Written:** Firefox is playing, and its sound is going to the television. Want it on your speakers for an hour? If it's still quiet after that, check the volume and the mute in Mixer, then the cable. We'll find it.
