+++
id = "dead-by-morning"
kind = "troubleshooting"
topic = "overnight"
checked = "2026.12.5+d9dd76e7"
say = [
  "my laptop was dead this morning",
  "the battery drains overnight",
  "I left it nearly full and woke up to zero",
  "it never goes to sleep by itself anymore",
  "I paused my game, went to bed, and the laptop died",
  "why did it stay awake all night",
  "the screen was still on when I got up",
  "it used to sleep on the couch and now it just dies",
]
near = { "my battery goes down while it's plugged in" = "losing-charge", "make the battery last" = "make-battery-last", "is this thing dying" = "should-i-replace-it", "let this run overnight" = "finish-while-away", "put it to sleep" = "none", "if this laptop dies do I lose everything" = "back-it-up" }
abilities = ["awake.status", "battery.inspect"]
shortcuts = ["Super+X"]
do = [
  { card = "let it sleep", when = "Caffeine is on", use = "Super+X", back = "by hand: click Caffeine again" },
  { card = "let it sleep", when = "Caffeine comes on at every sign-in", use = "bro start with caffeine off", back = "bro start with caffeine on" },
  { card = "let it sleep", when = "it's a stay-awake of their own", use = "bro let it sleep", back = "by hand: ask for it again" },
]

[facts]
"holding it" = ["zone/bin/bro-zone", "holding it: "]
"three minutes" = ["zone/config/zone.example.toml", "battery.idle", 180]
"fifteen" = ["zone/config/zone.example.toml", "battery.suspend", 900]
"Caffeine is remembered" = ["zone/README.md", "Caffeine is remembered."]
"a film that's still open" = ["zone/README.md", "| a film: it asks the compositor or the desktop | held | held | held |"]
"a game in front" = ["zone/README.md", "| a game in front, or Send pinned to `locked-in` | held | held | held |"]
"closing the lid" = ["zone/README.md", "On battery, closing the lid or unplugging while closed puts the laptop to sleep."]

[commands]
"bro what is keeping it awake" = "zone"
"bro start with caffeine off" = "zone behavior caffeine_at_sign_in off"
"bro start with caffeine on" = "zone behavior caffeine_at_sign_in on"
"bro let it sleep" = "zone inhibit off"
+++
# Dead by morning

## What they're after

A laptop that's still alive when they pick it up. They're already pricing batteries. Ask: **Was the lid open, and was anything still on the screen?**

## Look first

1. `bro what is keeping it awake`. The line that starts with "holding it" names whatever is holding sleep back right now: a stay-awake of their own, Caffeine, or an app.
2. `awake.status`, for a stay-awake timer and when it ends.
3. `battery.inspect`, for health: how much the battery holds today against the day it was made.

The first reading and the third point in opposite directions, and that's the point.

## Think

Left alone on battery, BrOS locks after three minutes and sleeps after fifteen. A sleeping laptop loses a few percent in a night. A dead one never went to sleep.

Only three things hold sleep back on battery, and a person started each of them: their own stay-awake, Caffeine, and a film that's still open or a game in front. A paused game is still a game, until they switch to another workspace. A film left on its last frame is still a film.

Caffeine is the one that catches people. It was switched on for one long download, and Caffeine is remembered: it stays on through a bar restart and through an update, until somebody switches it off or signs out. Some people also have it set to come on at every sign-in, and forgot they asked.

So the link is: *it died overnight* and *something of theirs was holding*. The battery did what it was told.

The tempting answer is a worn-out battery. It costs real money and fixes nothing, because the new one dies by morning as well. Health settles it. If the battery still holds most of what it did when new, and something is holding, it isn't the battery.

If nothing is holding and health is poor, it is the battery, and `brief should-i-replace-it` takes it from there. If nothing is holding now, ask what was open last night. The hold may have ended when they closed the game this morning.

## Do

1. **Caffeine is on.** Press Super+X and click Caffeine off. The same click turns it back on.
2. **It comes on at every sign-in.** `bro start with caffeine off`. `bro start with caffeine on` brings that back.
3. **A stay-awake of their own.** `bro let it sleep` ends it.
4. **A game or a film.** Quit to the desktop before bed.
5. **The habit that beats all of this.** On battery, closing the lid puts the laptop to sleep. Shut it when they walk away.

Check with `bro what is keeping it awake` again. The line should be empty.

## Say

**Spoken:** Your battery's fine. Caffeine is on, so it sat awake all night. Want it off?

**Written:** The battery still holds 91 percent of what it did new, so don't buy one. Caffeine is on, and Caffeine holds back the lock, the dark screen and sleep, on battery too. So it sat on the couch wide awake until it ran dry. Switch it off in the shelf when your download is done, or shut the lid when you leave it.
