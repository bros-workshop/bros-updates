+++
id = "record-a-song"
kind = "goal"
topic = "music"
checked = "2026.12.1+fb110388"
say = [
  "I want to record a song",
  "record my voice",
  "I want to record my guitar",
  "I'm making a podcast",
  "my recordings sound like a phone",
  "I have a melody in my head and want to save it",
  "my recording has an echo of itself",
]
near = { "play a song" = "none", "what song is this" = "none", "Discord made my headphones sound bad" = "headset-went-muddy", "the song has no sound" = "no-sound", "film my gameplay" = "none" }
abilities = ["storage.home", "microphone.test"]
missing = []
do = [
  { card = "the room", when = "a Bluetooth headset is the microphone", use = "bro use laptop microphone as my microphone", back = "by hand: choose the other microphone in Mixer" },
  { card = "the room", use = "bro disable desktop sounds", back = "bro bring my desktop sounds back" },
  { card = "the app", when = "they have no recorder", use = "bro search for app recorder", back = "nothing" },
  { card = "the take", use = "microphone.test", back = "nothing" },
]

[commands]
"bro show the mixer" = "mixer state"
"bro why is it hot" = "heat"
"bro use laptop microphone as my microphone" = "mixer default input 'laptop microphone'"
"bro disable desktop sounds" = "boombox set enabled off"
"bro bring my desktop sounds back" = "boombox set enabled on"
"bro search for app recorder" = "apps search recorder"
+++
# Record a song

## What they're after

To catch it before it's gone. If they have a tune in their head this minute, tell them to hum it into their phone and come back. That's the best advice in this brief. If there's time, ask: **Just an idea, or something to share?**

## Look first

1. `bro show the mixer`. Which microphone is in use, and which output? Write both down. If they're the same Bluetooth headset, stop there.
2. `bro why is it hot`, if the fan is running. A hot laptop is a loud laptop, and it's sitting next to the microphone.
3. `storage.home`. Long takes add up.

## Think

The best-looking microphone in the room is often the worst one. A Bluetooth headset that plays music beautifully drops to telephone quality the moment it's asked to listen. So the person with the expensive headphones gets the cheap recording, and then blames the app, or their voice. The plain one in the laptop, up close, beats it.

Two facts, then: *the headset is the microphone* and *the recording sounds like a phone*.

The second trap is the speakers. The microphone hears them, and the second take has the first one ghosting behind it. Headphones fix it completely, as long as something else does the listening. So the right answer is both at once: headphones for the ears, the laptop for the voice.

The third is BrOS itself. It makes charming little sounds when things happen, and they'll be on the record.

The tempting answer is to start with the app. The app hardly matters for a first take.

## Do

1. **Split the jobs.** `bro use laptop microphone as my microphone`, with the name Mixer shows, and keep the headphones on for listening.
2. **Quiet the desktop.** `bro disable desktop sounds`, and `bro bring my desktop sounds back` after.
3. **Get a recorder** if they have none. `bro search for app recorder` finds something simple. For a guitar and then a voice on top, search for a multitrack editor.
4. **Check the level first.** Start `microphone.test` and sing the loudest bit. If the meter reaches the end, step back. To hear how it sounds, record a short take in your music app and listen on headphones.
5. **Save it twice** when it's good. See `brief back-it-up`.

## Say

**Spoken:** Headphones for your ears, the laptop for your voice. That headset's microphone will make you sound like a phone call.

**Written:** Your headset is great for listening and terrible for recording. Bluetooth squeezes the sound as soon as its microphone is on. Keep it on your ears and let the laptop listen instead, about a hand away from you. Record ten seconds of the loudest part first. If that sounds good, go. First takes are allowed to be bad.
