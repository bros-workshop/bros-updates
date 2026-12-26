+++
id = "needs-a-restart"
kind = "troubleshooting"
topic = "restart"
checked = "2026.12.5+d9dd76e7"
say = [
  "I plug in my controller and nothing happens",
  "USB stuff stopped working since the update",
  "my new headset isn't detected at all",
  "it won't see anything new I plug in",
  "VPN stopped connecting after I updated",
  "everything that was already plugged in works, nothing new does",
  "do I actually need to restart after updating",
]
near = { "the controller works but the sound moved" = "sound-jumped", "Bluetooth headphones won't pair" = "headphones-wont-connect", "should I update now" = "update-now", "restart the computer" = "none" }
abilities = ["changes.recent", "controller.status"]
missing = ["restart.needed"]
do = [
  { card = "restart", when = "the kernel was updated after the last start", use = "restart.needed", until = "bro restart", back = "never" },
  { card = "the other road", when = "it wasn't", use = "by hand: try another port and another cable", back = "nothing" },
]

[facts]
"puts the kernel near the top" = ["lingo/lib/lingo/stats.py", "what moves the desktop (Hyprland, kernel, mesa…) first, bold"]
"keeps the running kernel" = ["peaceout/SOFT-RESTART.md", "It keeps the running kernel"]

[commands]
"bro what changed" = "changes"
"bro what are you" = "about"
"bro restart" = "peace reboot"
+++
# New things do nothing since the update

## What they're after

The controller working before everyone's online. Ask: **Have you restarted since you updated?** Then check anyway. Closing the lid feels like restarting, and so does Soft Reset, and people say yes in good faith.

## Look first

1. `bro what changed`. It puts the kernel near the top of each update. The `changes.recent` card has the same days, but names only ten packages from each. Did the kernel change, and on which day?
2. `bro what are you`. It prints the kernel that's running right now. If the update installed a newer one than that, you have your answer, with numbers.
3. `controller.status`, if it's a controller. It shows whether BrOS sees one at all.

## Think

The kernel is the part of the system that talks to hardware. It stays in memory from the moment the computer starts, and it learns about new devices by fetching little drivers from the drive when they're needed.

An update swaps the files on the drive and leaves the old kernel running. So the kernel goes to the shelf for a driver, and the shelf has been restocked for somebody else. It comes back with nothing.

Everything already plugged in keeps working, because those drivers were fetched days ago. Only *new* things fail. That's the strange pattern that sends people around the house testing cables: *it was fine, the old stuff is still fine, and nothing new works.*

The tempting answer is that the controller is dead, or the port is. The second controller fails too, and now they think both are.

Sleep doesn't count. The same kernel wakes up again. Soft Reset doesn't count either. It brings the desktop back in seconds because it keeps the running kernel, so somebody who says they restarted may have picked that one. Only a full restart puts the new kernel to work.

If the kernel didn't change, go back to the ordinary suspects. Cables that only charge are common, and they look exactly like the good ones.

## Do

1. **The kernel is newer on the drive.** Save what's open, then `bro restart`. `restart.needed` would have said so before they ever picked up the controller.
2. **It isn't.** Try another port, then another cable, in that order.

## Say

**Spoken:** You updated on Monday and haven't restarted. New gadgets won't work until you do. Takes a minute.

**Written:** Your controller's fine. Monday's update brought a new kernel, and you're still running the old one, which can't load anything new. That's why everything already plugged in works and nothing else does. Save what you're doing and restart. Closing the lid doesn't count, sadly.
