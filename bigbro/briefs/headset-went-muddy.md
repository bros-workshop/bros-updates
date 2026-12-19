+++
id = "headset-went-muddy"
kind = "troubleshooting"
topic = "voice"
checked = "2026.12.1+fb110388"
say = [
  "my headphones sound like a phone call",
  "the music went to garbage when I joined Discord",
  "my headset sounds underwater in voice chat",
  "why does everything sound like AM radio now",
  "my good headphones suddenly sound cheap",
  "the bass vanished as soon as I got in the call",
  "sound quality tanks whenever my mic is on",
]
near = { "my headphones won't pair" = "headphones-wont-connect", "I hear nothing at all" = "no-sound", "my friends say my mic is bad" = "video-call", "send Discord to my headset" = "none" }
abilities = ["playback.list"]
do = [
  { card = "keep the music, move the mic", when = "the headset is on Bluetooth and is also the microphone", use = "bro use laptop microphone as my microphone", back = "by hand: choose the headset's microphone in Mixer" },
  { card = "keep the music, move the mic", use = "by hand: choose the same microphone in Discord's voice settings", back = "by hand: change it back there" },
  { card = "or use the cable", when = "the headset has one", use = "by hand: plug the headset in", back = "by hand: unplug it" },
]

[commands]
"bro show the mixer" = "mixer state"
"bro use laptop microphone as my microphone" = "mixer default input 'laptop microphone'"
+++
# The headset turned into a telephone

## What they're after

The sound they had a minute ago. Ask one thing if they haven't said: **Did it happen when you joined a call?** A yes settles it.

## Look first

1. `bro show the mixer`. Read two lines: which microphone is the default, and which output is in use. If both are the same Bluetooth headset, that's the whole story.
2. `playback.list`, for what's open. Discord, a game with voice chat or a browser call is holding the microphone.

## Think

Bluetooth headsets have two ways to work. One plays rich sound and has no microphone. The other turns the microphone on, and pays for it by squeezing the sound both ways. The moment an app opens that microphone, the headset has to switch, and the music falls down a flight of stairs.

So: *the headset is the microphone* and *the music got worse in the call*. That's one headset doing two jobs on one thin wire made of air.

The tempting answer is that the headset is dying, or the music app is. People have returned perfectly good headphones over this. Pairing it again seems to fix it, because pairing ends the call.

The way out is lovely: let something else be the microphone. Nearly any other one will do, including the one in the laptop. The headset stays in its good mode the whole time, and friends hear a clearer voice as well.

Wired headsets and the ones with their own USB stick don't do this. If it's one of those, look at the app instead.

## Do

1. **Move the microphone.** `bro use laptop microphone as my microphone`, with the name Mixer shows.
2. **Tell Discord.** It may hold on to its own choice. In its voice settings, pick the laptop's microphone, or leave it at its default.
3. **Listen.** The music should open up within a few seconds.
4. **Or use the cable,** if the headset came with one. It gets both jobs right.

Ask a friend how the new microphone sounds. It's usually better, and they'll enjoy saying so.

## Say

**Spoken:** Discord opened your headset's microphone, and that squeezes the sound. Let the laptop do the listening.

**Written:** Nothing's wrong with your headphones. Bluetooth can give you good sound or a microphone, and joining the call made it choose. Let the laptop's own microphone listen instead, and your music comes back while you talk. I'll set the microphone, and you pick the same one in Discord.
