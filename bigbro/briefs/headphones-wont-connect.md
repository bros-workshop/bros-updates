+++
id = "headphones-wont-connect"
kind = "troubleshooting"
topic = "connect"
checked = "2026.12.5+d9dd76e7"
say = [
  "my headphones won't connect",
  "my Bluetooth isn't working",
  "it can't find my earbuds",
  "how do I pair my controller",
  "my wireless mouse keeps dropping out",
  "connect my Bluetooth speaker",
  "it used to connect by itself",
]
near = { "my headphones are connected but silent" = "no-sound", "the mouse pointer is too small" = "none", "the Wi-Fi won't connect" = "wifi-no-pages", "turn off Bluetooth" = "none", "my controller does nothing when I plug it in" = "needs-a-restart" }
abilities = ["playback.list", "network.bluetooth"]
missing = ["bluetooth.status"]
do = [
  { card = "pair it", use = "bluetooth.status", until = "bro open the bluetooth panel", back = "nothing" },
  { card = "pair it", when = "it's new here", use = "click Pair device", back = "click Forget" },
  { card = "pair it", when = "it's on the list already", use = "click Connect", back = "click Disconnect" },
  { card = "start over", when = "it's on the list and still refuses", use = "click Forget", back = "click Pair device" },
  { card = "hear it", when = "it's connected and the sound is elsewhere", use = "bro make headphones the default output", back = "by hand: choose the other output in Mixer" },
]

[labels]
"Find devices" = "topshelf/plugin/panel_bluetooth.luau"
"Pair device" = "topshelf/plugin/panel_bluetooth.luau"
"Connect" = "topshelf/plugin/panel_bluetooth.luau"
"Disconnect" = "topshelf/plugin/panel_bluetooth.luau"
"Forget" = "topshelf/plugin/panel_bluetooth.luau"

[facts]
"takes away the saved pairing" = ["topshelf/plugin/panel_bluetooth.luau", "This removes the saved pairing."]

[commands]
"bro open the bluetooth panel" = "bluetooth open"
"bro what bluetooth devices do I have" = "bluetooth status"
"bro make headphones the default output" = "mixer default output headphones"
+++
# Headphones won't connect

## What they're after

Music, or a game, or a mouse that moves. Ask: **Has it ever connected to this computer?** If it has, it needs waking. If it hasn't, it needs introducing, and those are different buttons.

## Look first

1. `network.bluetooth` says whether the radio is on and what's connected right now. `bro what bluetooth devices do I have` sorts the rest into Remembered and Nearby. Remembered means it's been here before.
2. `playback.list`, if they say it's connected but silent. The sound may still be going to the speakers.

## Think

The usual thief is their phone. Headphones often hold on to the last thing they were connected to, and it's in their pocket, quietly winning. Turning Bluetooth off on the phone for a minute settles it.

Next is pairing mode. Switching headphones on isn't the same as making them findable. Most need a button held until a light blinks, and the button is different on every one.

Then the battery. Nearly empty headphones connect, chirp and leave.

If it stopped after a trip to Windows on the same computer, that's `brief forgets-after-windows`.

The tempting answer is to forget the device and start again. It often works, but it's the third thing to try, because after that they need pairing mode and may not remember the button.

## Do

1. **Free it.** `bro open the bluetooth panel` first, until `bluetooth.status` can connect it for them. Turn off Bluetooth on the phone or tablet it was last with. Charge it for ten minutes.
2. **Known device.** In the panel, click it and click **Connect**. **Disconnect** lets it go.
3. **New device.** Hold its Bluetooth button until the light blinks. Click **Find devices**, choose it and click **Pair device**.
4. **Still stubborn.** Click **Forget**, which takes away the saved pairing, then pair it as new.
5. **Connected but silent.** `bro make headphones the default output`, with the name Mixer shows.

A mouse or controller that keeps dropping out wants to be closer, with fresh batteries. A cable beats all of it for a game that matters.

## Say

**Spoken:** Check your phone first. It may have grabbed them.

**Written:** Your headphones have been here before, so they only need letting go by your phone. Turn its Bluetooth off for a minute, then click Connect here. If they still refuse, hold their button until the light blinks and I'll walk you through pairing them fresh.
