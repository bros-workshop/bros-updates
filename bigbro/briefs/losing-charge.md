+++
id = "losing-charge"
kind = "troubleshooting"
topic = "charger"
checked = "2026.12.1+65c1b794"
say = [
  "my battery goes down while it's plugged in",
  "it's charging but the number keeps dropping",
  "laptop died and it was on the charger",
  "plugged in all night gaming and I'm at 20 percent",
  "why isn't it charging while I play",
  "the charger can't keep up",
  "it only charges when I stop playing",
]
near = { "how long will the battery last" = "make-battery-last", "is my battery worn out" = "should-i-replace-it", "it acts different on battery" = "only-on-battery", "show the battery percentage" = "none" }
abilities = ["battery.read"]
missing = []
do = [
  { card = "stop the leak", when = "it's a phone charger, or a dock", use = "by hand: plug the laptop's own charger straight into it", back = "by hand: plug the other one back in" },
  { card = "stop the leak", when = "the charger is the right one", use = "by hand: cap the game at 60 frames in its own settings", back = "by hand: take the cap off" },
  { card = "check it", use = "bro remind me in 15 minutes to check the battery", back = "itself" },
]

[facts]
"says it's on the charger" = ["lingo/lib/lingo/stats.py", "on the charger"]

[commands]
"bro how much battery is left" = "battery"
"bro what is draining my battery" = "hogs"
"bro remind me in 15 minutes to check the battery" = "remind me in 15 minutes to check the battery"
+++
# Plugged in and still draining

## What they're after

Not to lose a run to a dead battery that was plugged in the whole time. Ask: **Is that the charger it came with?** Phones have trained everyone to think a charger is a charger.

## Look first

Do this while the game is running. An idle laptop will look perfectly fine.

1. `battery.read` or `bro how much battery is left`. You want two lines that shouldn't be true together: it says it's on the charger, and the battery says *discharging*.
2. `bro what is draining my battery`, to see whether it's the game or something hiding behind it.

Then look again with the game paused. If it starts charging, you've got it.

## Think

A charger is a hose, and they come in sizes. A phone charger or a monitor's cable might carry 30 or 60 watts. A laptop playing a game can want more than that. When it does, it takes the rest from the battery, politely, without a word. The little charging symbol stays lit the whole time.

So two facts that look like a contradiction, *plugged in* and *going down*, turn out to be one number smaller than another.

The tempting answer is a dead battery. A new one would drain in exactly the same way, for real money. The next one is Chill, and that trims the desktop's effects, which a game has already pushed aside.

What does help is asking for less power. A game running at 140 frames on a 60 Hz screen is burning watts to draw pictures nobody sees. Capping it is the rare fix that costs nothing, and the fan calms down as well.

If it discharges on the right charger while idle, that's a fault in the charger, the port or the battery. Try another outlet, then a repair shop.

## Do

1. **Use its own charger,** straight into the laptop. Docks and monitors keep some for themselves.
2. **Cap the frames** in the game's settings at 60, or at what the screen can show.
3. **Check in a quarter of an hour.** `bro remind me in 15 minutes to check the battery`. It should be level or climbing.

## Say

**Spoken:** You're plugged in and still draining. That charger's too small for this game. Is it the one it came with?

**Written:** Your laptop is on the charger and losing charge anyway, so the game is using more power than the charger brings. Plug in the one it came with, without the dock in between. If that is the one, cap the game at 60 frames. It'll look the same on your screen, and the battery will start climbing.
