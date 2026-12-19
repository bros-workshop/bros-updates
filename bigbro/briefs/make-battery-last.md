+++
id = "make-battery-last"
kind = "goal"
topic = "battery"
checked = "2026.12.1+1061652f"
say = [
  "make the battery last",
  "will the battery last through this game",
  "I don't have my charger",
  "I need this to last until tonight",
  "my battery drains so fast",
  "save power, I'm traveling",
  "how can I get more time out of the battery",
  "the battery is almost empty",
  "I can't plug in for hours",
  "I'm on a flight with nowhere to plug in",
  "I'll be unplugged all day with no outlet",
  "it keeps running out of juice",
  "what's eating my battery life",
]
near = { "hide the battery" = "none", "why did it go to chill on battery" = "power-levels", "show the battery as a ring" = "none", "make the notices last longer" = "none", "what's the time" = "none", "keep the computer running all night" = "finish-while-away" }
shortcuts = ["Super+X"]
abilities = ["battery.read", "power.level", "screen.brightness", "screen.backlight", "screen.backlight.restore"]
missing = []
do = [
  { card = "stretch it", use = "screen.backlight", back = "screen.backlight.restore" },
  { card = "stretch it", when = "a busy app they don't need", use = "bro close firefox", back = "never" },
  { card = "stretch it", use = "power.level", back = "nothing" },
  { card = "stretch it", when = "a level is pinned by hand", use = "bro let it decide", back = "nothing" },
  { card = "between uses", use = "bro take a nap", back = "by hand: wake it" },
]

[facts]
"On battery, BrOS has already done that" = ["send/README.md", "on battery (or power-profiles-daemon in `power-saver`)"]
"Sitting still, the two levels cost about the same" = ["send/README.md", "At idle chill and full-send cost the same"]

[commands]
"bro how much battery is left" = "battery"
"bro what is draining my battery" = "hogs"
"bro why this level" = "send why"
"bro close firefox" = "kill firefox"
"bro let it decide" = "send auto"
"bro take a nap" = "peace sleep"
+++
# Make the battery last

## What they're after

To reach a particular moment with the machine still on. Ask: **How long do you need?** Forty minutes and six hours are different problems, and half the time the answer is that they're already fine.

## Look first

1. `battery.read` and `bro how much battery is left` use the same charge, rate and health readings. Estimate runtime only while the battery is discharging. Hold the time beside the hours they need.
2. `bro what is draining my battery` names the busy apps. One runaway tab can outweigh every other saving here.
3. `bro why this level` shows whether somebody pinned Full Send by hand.

## Think

The time left describes *this minute*. It's the pace right now, carried forward. Asked with a game open, it says fifty minutes, and the same battery may have four hours of reading in it. So the number and the plan belong together: "fifty minutes of this, or most of an evening of something quieter". People see fifty minutes and panic, or see six hours, open a game, and feel lied to.

The tempting answer is to switch to Chill. On battery, BrOS has already done that. Pinning it again saves nothing, and leaves them stuck in Chill after they find a charger. The exception is a level someone pinned by hand, which stays put when the charger comes out.

Chill is also a small saving. Sitting still, the two levels cost about the same.

So look at what's working hard: the screen's light, a busy app, and the time they're not using the machine at all.

Low health is worth one calm sentence. An old battery holds less, and no setting brings that back.

## Do

1. Check `screen.brightness`. Offer to **dim the built-in screen** for the trip with `screen.backlight`. Ask how long. A brightness key ends the timer. **Put back** uses `screen.backlight.restore`. If the laptop has no control here, try Super+X.
2. **Deal with the busiest app** they don't need. Save first, then close it from its own window. `bro close firefox` asks before it acts, and unsaved work goes with it.
3. Check `power.level` for a manual choice. If one is active, `bro let it decide` brings the automatic battery rule back.
4. **Between uses, let it sleep.** `bro take a nap` asks first. Open windows are there when it wakes.

If they need more hours than the battery has, say so early. They can save their work, finish the important thing first, or borrow a charger while there's time to find one.

## Say

**Spoken:** Fifty minutes of this game, or most of the evening without it. How long do you need?

**Written:** The battery says fifty minutes, but that's at the pace of the game you have open. Close it and the same charge goes much further. You're already in Chill, since BrOS does that when the charger comes out. Dim the screen, let it nap between uses, and ask me again in five minutes for an honest number.
