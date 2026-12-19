+++
id = "slow"
kind = "troubleshooting"
topic = "slow"
checked = "2026.12.1+44f60450"
say = [
  "my computer is slow",
  "everything is lagging",
  "it's taking forever to open anything",
  "the screen is stuttering",
  "it keeps freezing",
  "why is it so sluggish",
  "my game is running badly",
  "an app stopped responding",
  "it's laggy and choppy",
  "the computer is crawling",
  "my game got choppy after I plugged in the charger",
]
near = { "pages are slow to load" = "wifi-no-pages", "the download is slow" = "none", "slow the animations down" = "none", "it's slow and the fan is loud" = "loud-fan" }
abilities = ["performance.slow", "storage.home", "readings.history", "power.level"]
missing = []
do = [
  { card = "one step", when = "apps are waiting for memory", use = "by hand: save, then close one app they aren't using", back = "never" },
  { card = "one step", when = "apps are waiting for the drive", use = "by hand: let the copy or update finish", back = "nothing" },
  { card = "one step", when = "apps are waiting for the processor", use = "by hand: pause the busiest app for ten seconds", back = "by hand: start it again" },
  { card = "one step", when = "the graphics are full", use = "by hand: lower the game's frame limit", back = "by hand: raise it again" },
  { card = "one step", when = "one app is frozen", use = "bro close firefox", back = "never" },
  { card = "one step", use = "power.level", back = "nothing" },
  { card = "one step", when = "a level is pinned by hand", use = "bro let it decide", back = "nothing" },
  { card = "after", use = "performance.slow", back = "nothing" },
]

[labels]
"Check again" = "bigbro/words.py"

[facts]
"compares the last ten seconds" = ["bigbro/investigate.py", "last[\"at\"] - frame[\"at\"] >= 10"]
"lists the last three days" = ["lingo/lib/lingo/stats.py", "limit_hours: float = 72"]

[commands]
"bro why is it slow" = "load"
"bro why this level" = "send why"
"bro close firefox" = "kill firefox"
"bro let it decide" = "send auto"
"bro what changed" = "changes"
+++
# Find what's slowing it down

## What they're after

Their patience back. Ask: **Is it slow right now?** That matters more than anything else, because the check can only see what's happening while it looks. If one app is slow and the rest is fine, they've already told you where to look.

## Look first

1. `performance.slow` compares the last ten seconds of readings and says what apps are waiting for: memory, the drive, the processor or the graphics. `bro why is it slow` prints the same kind of answer.
2. `storage.home`, if the drive is the trouble or they mention failed saves. A nearly full drive makes everything wait.
3. `bro why this level`, if a game stutters after a power change. Check the pin and what automatic mode would choose. A game normally takes priority over the charger. BrOS knows whether the charger is connected now. It doesn't record when the cable went in.

## Think

Busy and slow are different. A processor at 90 percent may be finishing something they asked for. Memory that looks full is often holding things ready. What matters is whether apps are *waiting*, and that's what the check measures.

The tempting answer is to close whatever uses the most memory. It's usually the browser, it's usually innocent, and it usually holds the thing they were working on. Close an app because it's causing the wait, and only then.

Another trap is a clean reading. "I didn't catch a slowdown" means it wasn't slow in those ten seconds. They still had a slow afternoon. Believe them, and arrange to look again at the right moment. `readings.history` shows sampled CPU and memory and the leading app from the last 15 minutes while Big Bro was open. Name any gaps.

## Do

Follow what the reading says, one step at a time, and choose **Check again** after each, which runs `performance.slow` once more.

- **Memory:** save, then close one app they aren't using.
- **The drive:** wait for a copy, a backup or an update to finish, or pause it.
- **The processor:** pause the busiest app for ten seconds and compare.
- **Graphics:** lower the game's frame limit.
- **One frozen app:** give it half a minute, then `bro close firefox`, with its own name. That asks first, and unsaved work in it is lost.
- Check `power.level` for a manual choice that’s overriding the game. `bro let it decide` lets BrOS follow the game rule again.
- **Nothing caught:** leave Big Bro open and check the next time it drags.

If it began on a particular day, `bro what changed` lists the last three days of changes. Something near the start is a lead, not a verdict.

## Say

**Spoken:** Let me look while it's happening. Is it slow right now?

**Written:** Apps are waiting for memory, and the browser is holding the most of it. Save your work, close one app you don't need, then choose Check again. If I didn't catch it this time, leave me open. It'll happen again, and I'll be watching.
