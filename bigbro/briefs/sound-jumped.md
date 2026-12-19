+++
id = "sound-jumped"
kind = "troubleshooting"
topic = "output"
checked = "2026.12.1+fb110388"
say = [
  "I plugged in my controller and the sound died",
  "game sound is coming out of the wrong thing",
  "the sound went to my monitor and it doesn't even have speakers",
  "audio disappeared when I docked",
  "there's sound coming out of my gamepad",
  "sound cut out the second I hooked up the TV",
  "why does it keep switching where the sound plays",
]
near = { "sound has been dead all day, nothing plugged in" = "no-sound", "my headset sounds like a phone call" = "headset-went-muddy", "nothing happens when I plug the controller in" = "needs-a-restart", "put the sound on my headphones" = "none" }
abilities = ["playback.list", "playback.level", "playback.move", "playback.restore"]
do = [
  { card = "bring it back", when = "only the game went", use = "playback.move", back = "playback.restore" },
  { card = "bring it back", when = "everything went", use = "bro make headphones the default output", back = "by hand: choose the other output in Mixer" },
]

[facts]
"keeps using that device next time" = ["mixer/README.md", "Moves only Discord; it keeps using the headset next time."]

[commands]
"bro make headphones the default output" = "mixer default output headphones"
+++
# The sound jumped when something was plugged in

## What they're after

Their sound, right now, before the next round. Skip the questions. They already told you the important part: **something was plugged in.**

## Look first

1. `playback.list` while the game is running. It names each app making sound and where that sound is going. If the output is the thing they just plugged in, you're done.
2. `playback.level`, if the output is the right one. It may simply be muted.

## Think

Here's what hardly anyone knows: a lot of things are sound cards. Some controllers have a headphone jack and a tiny speaker, so plugged in by cable they show up as a place to play sound. So does nearly every monitor and TV, with or without speakers, and so do most docks.

The computer sees a new output arrive and sends the sound there. It's trying to help.

So the link is: *the controller went in* and *the sound went out*, in the same second. Those are one event.

The tempting answer is that the cable or the port broke something, and the next hour goes to unplugging, restarting and driver pages. The other tempting answer is turning everything up, which means a nasty surprise when it comes back.

Apps remember, too. An app that was moved by hand keeps using that device next time. So one game can be silent while everything else is fine, weeks after somebody moved it.

A cable carries the sound. Over Bluetooth, most controllers leave the sound alone.

## Do

1. **Only the game went.** `playback.move` sends it back to the headphones or the speakers, with a time limit. `playback.restore` returns it early.
2. **Everything went.** `bro make headphones the default output`, with their device's own name as Mixer shows it.
3. **Teach the trick.** It may happen again with the next new thing. One sentence fixes it each time, and it's quicker than pulling cables.

## Say

**Spoken:** Your controller's a sound card. The game's playing through it. Want it back in your headphones?

**Written:** Your controller has its own headphone jack, so when you plugged it in, it turned up as a place to play sound, and the game moved there. I can put the game back on your headphones now. The controller keeps working just the same.
