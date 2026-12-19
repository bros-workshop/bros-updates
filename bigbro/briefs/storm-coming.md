+++
id = "storm-coming"
kind = "goal"
topic = "storm"
checked = "2026.12.1+65c1b794"
say = [
  "there's a storm coming",
  "the power might go out",
  "should I unplug for the lightning",
  "the lights keep flickering",
  "we're expecting an outage",
  "it's thundering really close",
  "the electricity keeps cutting out",
]
near = { "the battery is almost empty" = "make-battery-last", "the screen is flickering" = "something-off", "what's the weather" = "none", "the power button does nothing" = "none" }
abilities = ["storage.home", "backup.run", "backup.stop", "battery.read"]
missing = []
do = [
  { card = "now", use = "by hand: save everything", back = "nothing" },
  { card = "now", use = "by hand: charge the laptop and the phone to full", back = "nothing" },
  { card = "now", use = "backup.run", back = "backup.stop" },
  { card = "when it's close", use = "by hand: unplug the charger and any network cable", back = "by hand: plug them in again" },
  { card = "when it's close", when = "it's a desktop computer", use = "bro shut down", back = "by hand: turn it on again" },
  { card = "in the dark", use = "battery.read", back = "nothing" },
]

[facts]
"asks each window to close" = ["peaceout/README.md", "Every window gets a polite close"]
"goes to Chill by itself" = ["send/README.md", "on battery (or power-profiles-daemon in `power-saver`)"]

[commands]
"bro shut down" = "peace shutdown"
"bro how much battery is left" = "battery"
+++
# A storm is coming

## What they're after

To not lose their work, and to not lose the computer. Nobody asks this calmly. Give them the order to do things in. Ask: **Laptop or desktop?** A laptop has a battery to ride it out. A desktop stops the instant the power does.

## Look first

1. What's open and unsaved? That's the only thing the next flicker can take.
2. `storage.home`, if they want to copy something out. Know the size before you start.
3. How close is it? Thunder you can hear means lightning can reach you.

## Think

There are two separate dangers and people mix them up.

An outage costs whatever wasn't saved. A laptop barely notices one. A surge costs the computer, and it comes in through the charger or a network cable. A power strip helps with small surges. Nothing that's plugged in is safe from a close strike.

The tempting answer is to keep it plugged in so it stays full. Right up until the storm arrives, yes. Once it's overhead, unplug, even at 60 percent.

Their internet will go out with the power, since the router is plugged into the same wall. A laptop with battery left isn't the whole plan.

## Do

**Now, in this order.** Save everything. Charge the laptop and the phone. `backup.run` copies one important folder to a USB drive. Leave Check every file on and wait for the files to match. `backup.stop` leaves an incomplete copy. Eject the drive in Files before unplugging it.

**When it's close.** Pull the charger and any network cable out of the computer. On a desktop, `bro shut down` first. It asks before it starts, then asks each window to close, so a forgotten document gets one more chance. Then pull the plug from the wall.

**In the dark.** BrOS goes to Chill by itself on battery. `battery.read` and `bro how much battery is left` show time left at the current pace. Ask again after the screen dims. Dim the screen, which is also plenty of light for finding a flashlight.

**After.** Wait until the lights have been steady for ten minutes. Power often comes back twice.

## Say

**Spoken:** Save first, charge now, and unplug when it's close. Is this a laptop?

**Written:** Save everything, then charge while you still can. When the thunder gets close, unplug the charger and the network cable, because that's how lightning gets in. You'll have the battery, and your phone can be the internet for a while. Wait for the lights to settle before you plug anything back in. Stay dry.
