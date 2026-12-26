+++
id = "forgets-after-windows"
kind = "troubleshooting"
topic = "pairing"
checked = "2026.12.5+d9dd76e7"
say = [
  "my controller won't reconnect after I've been in Windows",
  "I have to pair my headset again whenever I come back from Windows",
  "it says paired but it won't connect since I used it on Windows",
  "my mouse works in Windows and not here anymore",
  "Bluetooth breaks whenever I switch systems",
  "the controller just blinks at BrOS after a night in Windows",
  "why do my earbuds only work in one operating system",
  "dual boot keeps unpairing my stuff",
]
near = { "my headphones won't connect" = "headphones-wont-connect", "how do I pair my controller" = "headphones-wont-connect", "I plug in my controller and nothing happens" = "needs-a-restart", "boot into Windows" = "none" }
abilities = ["network.bluetooth"]
do = [
  { card = "pair it again", when = "it's under Remembered and was used in Windows since", use = "bro forget my controller", back = "bro pair my controller" },
  { card = "pair it again", use = "bro find nearby devices", back = "itself" },
  { card = "pair it again", use = "bro pair my controller", back = "bro forget my controller" },
  { card = "off the wheel", when = "they switch systems a lot", use = "by hand: give it a cable, its own USB stick or a second channel", back = "nothing" },
]

[facts]
"Remembered" = ["topshelf/lib/bluetooth_cli.py", "\"remembered\": \"Remembered\""]
"Nearby" = ["topshelf/lib/bluetooth_cli.py", "\"nearby\": \"Nearby\""]

[commands]
"bro what bluetooth devices do I have" = "bluetooth status"
"bro forget my controller" = "bluetooth forget controller"
"bro find nearby devices" = "bluetooth scan"
"bro pair my controller" = "bluetooth pair controller"
+++
# It forgets me after a night in Windows

## What they're after

A controller that works in whichever system they started today. Ask: **Have you used it in Windows since it last worked here?** A yes is most of the answer.

## Look first

1. `network.bluetooth`. Is the radio on, and is the device connected right now?
2. `bro what bluetooth devices do I have`. It sorts devices into Connected, Remembered and Nearby. Find theirs.

Remembered, refusing to connect, and a trip to Windows in between: that's this brief. If it's on no list at all, it was never paired here. If it's Remembered and there was no Windows since, their phone probably grabbed it. `brief headphones-wont-connect` has both.

## Think

BrOS and Windows share one Bluetooth radio, and to a controller that radio is one computer. A controller keeps one key for each computer it knows. Pair it in Windows and it swaps its old key for a new one, and only Windows gets the copy. Back in BrOS the list still says Remembered, because BrOS remembers. The controller doesn't. It blinks, tries and gives up.

So the link is: *it's still on the list here* and *it was paired over there since*. The trouble shows in BrOS and it started in Windows.

The tempting answer is that Bluetooth is flaky here, or the controller is dying. People buy a second controller over this. The quieter trap is pairing it again and calling it fixed. It is, until the next trip to Windows, where the same thing happens the other way round. So they pair it there, and round it goes.

Tell them that, and then offer a way off the wheel. Anything that isn't the shared radio works in both systems without a thought. A cable does. So does the little USB stick that many controllers, mice and headsets come with, because the stick holds the pairing and goes where they go. Mice and keyboards with numbered channels have the neatest answer: one channel for each system.

## Do

1. **Tonight.** `bro forget my controller`, with its name from the list. Hold its pairing button until the light blinks fast, say `bro find nearby devices`, then `bro pair my controller`.
2. **For good.** Pick one: a cable on the nights they switch, the device's own USB stick, or channel 1 for Windows and channel 2 for BrOS.
3. **Or give it one home.** A headset that only ever pairs with BrOS never forgets BrOS.

## Say

**Spoken:** You paired it in Windows since. Both systems share one radio, so that replaced the key it had for BrOS. Want to pair it again?

**Written:** Your controller is still on my list, but it paired with Windows since, and both systems use the same Bluetooth radio. To the controller that's one computer with a new key, so the key I kept is stale. I can forget it and pair it again now. It'll do the same in Windows next time, so if you switch a lot, a cable or its own USB stick saves you the dance.
