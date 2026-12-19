+++
id = "video-call"
kind = "goal"
topic = "call"
checked = "2026.12.1+fb110388"
say = [
  "I have a video call soon",
  "I have an online interview today",
  "will they be able to hear me",
  "is my microphone working",
  "check my camera before the meeting",
  "nobody can hear me on calls",
  "Discord can't hear me",
  "they say I sound far away",
]
near = { "my headphones sound awful in the call" = "headset-went-muddy", "I can't hear the other person" = "no-sound", "I need to install Zoom" = "none", "record the call" = "none", "call my mom" = "none" }
abilities = ["playback.list", "microphone.test"]
missing = ["camera.preview"]
do = [
  { card = "be heard", when = "the microphone is muted", use = "bro unmute my mic", back = "bro mute my mic" },
  { card = "be heard", when = "the wrong microphone is chosen", use = "bro use headset as my microphone", back = "by hand: choose the other microphone in Mixer" },
  { card = "be sure", use = "microphone.test", back = "nothing" },
  { card = "be sure", use = "camera.preview", until = "by hand: use the app's own preview", back = "nothing" },
]

[labels]
"No microphone is connected." = "topshelf/plugin/panel_audio.luau"

[facts]
"says **No microphone is connected.**" = ["topshelf/plugin/panel_audio.luau", "No microphone is connected."]

[commands]
"bro show the mixer" = "mixer state"
"bro check my wifi bars" = "roam status"
"bro unmute my mic" = "mixer mute microphone off"
"bro mute my mic" = "mixer mute microphone on"
"bro use headset as my microphone" = "mixer default input headset"
+++
# Be heard on a call

## What they're after

To be heard on the first try. Ask: **Headset, or the laptop's own microphone?** If the call starts in under two minutes, skip the question and check the mute.

## Look first

1. `bro show the mixer`. It prints which microphone is in use and whether it's muted. Compare that with what they're wearing. In the bar, the sound panel says **No microphone is connected.** when there isn't one.
2. `playback.list`, once the call app is open, for where the other person's voice will come out.
3. `bro check my wifi bars`. Moving one room closer beats any setting.

## Think

Here's the link people miss: the microphone in use and the headset on their head can be two different things. They talk into the one by their mouth while the laptop listens through the one by its hinge, across the desk, next to the fan. So "you sound far away" is usually the literal truth. They *are* far away, from the microphone that's on.

"We can't hear you at all" is the other case. It's muted on the laptop, muted inside the app, or the app is listening to a third microphone. Check in that order.

The tempting answer is to turn the microphone up. A muted one at full volume is still muted, and a distant one at full volume sounds like a train station.

With a Bluetooth headset there's a trade. Using its microphone squeezes the sound they hear. For a short interview that's fine. For an evening on Discord, `brief headset-went-muddy` has a better way.

Big Bro can't see the camera's picture or hear the microphone. The app's own preview can do both.

## Do

1. **Unmute.** `bro unmute my mic`, and `bro mute my mic` to go back.
2. **Right microphone.** `bro use headset as my microphone`, with their device's own name. Then choose the same one inside the app, because it may hold on to its own choice.
3. **Prove it.** Run `microphone.test` and say a few words. A moving meter means sound reached BrOS. Pick that microphone in the call. Use the app’s own camera preview until `camera.preview` is available.

Face a window or a lamp. It does more than a better camera.

## Say

**Spoken:** You're wearing a headset, but the laptop's doing the listening. That's why you sound far away. Switch it?

**Written:** Your headset is on, but the microphone in use is the one in the laptop, so they're hearing you from across the desk. I can switch it now. Pick the same one in the app's settings, say a few words, and watch its meter move. You have time to spare.
