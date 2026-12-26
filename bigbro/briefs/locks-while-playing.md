+++
id = "locks-while-playing"
kind = "troubleshooting"
topic = "locks"
checked = "2026.12.1+56c5623d"
say = [
  "my screen locks in the middle of a boss fight",
  "the screensaver comes on while I'm playing",
  "it goes to the lock screen when I use my controller",
  "screen turns off during cutscenes",
  "it thinks I'm away but I'm literally playing",
  "laptop falls asleep while I'm on the gamepad",
  "stop locking me out while I game",
]
near = { "keep it awake while a download finishes" = "finish-while-away", "the screen goes black when I plug in the TV" = "screen-not-found", "the game freezes" = "slow", "lock it now" = "none", "switch my controller off" = "none" }
abilities = ["awake.hold", "awake.resume", "controller.status"]
missing = ["game.known"]
do = [
  { card = "tonight", use = "awake.hold", back = "awake.resume" },
  { card = "from a terminal", use = "bro stay awake for 3 hours", back = "bro let it sleep" },
  { card = "every time", when = "BrOS doesn't recognize the game", use = "game.known", until = "bro set the power rule games.fullscreen to any", back = "bro power setting games.fullscreen back to default" },
]

[facts]
"doesn't lock at all while a game it knows is in front" = ["zone/README.md", "a game in front, or Send pinned to `locked-in` | held | held | held |"]
"five minutes on the charger" = ["zone/config/zone.example.toml", "ac.idle", 300]
"three on battery" = ["zone/config/zone.example.toml", "battery.idle", 180]

[commands]
"bro why this level" = "send why"
"bro what is keeping it awake" = "zone"
"bro stay awake for 3 hours" = "zone inhibit 10800"
"bro let it sleep" = "zone inhibit off"
"bro set the power rule games.fullscreen to any" = "send set games.fullscreen any"
"bro power setting games.fullscreen back to default" = "send unset games.fullscreen"
+++
# The screen locks while they're playing

## What they're after

To finish the fight. They just lost one to a lock screen, so skip the preamble. Ask nothing. The word "controller" is enough.

## Look first

1. `controller.status`. Is a controller connected?
2. `bro why this level`, with the game open. Is the game named there, or is the game line empty?
3. `bro what is keeping it awake`. During a game, the answer should be the game.

## Think

BrOS watches for the keyboard and the mouse to tell whether somebody's there. A controller is neither. So a person can be sweating through a boss, thumbs on fire, and as far as the desktop knows they left the room. After five minutes on the charger, or three on battery, the screensaver or the lock arrives.

Most of the time nobody finds out, because BrOS doesn't lock at all while a game it knows is in front. Many games also ask the screen to stay on.

So it takes two facts together: *they play with a controller* and *BrOS didn't recognize the game*. Either one alone is harmless. This is the same gap that makes some games stutter, so ask if it's been choppy, too. Fixing one fixes both.

The tempting answer is to turn off the lock. That works, and it leaves the computer open on the kitchen table for good, because nobody remembers to turn it back on.

The other folk remedy is nudging the mouse every few minutes. Some people have done this for years.

## Do

1. **Tonight.** Offer `awake.hold` for three hours. The card shows when it ends and `awake.resume` ends it sooner. From a terminal, `bro stay awake for 3 hours` starts the timer and `bro let it sleep` ends it.
2. **Every time.** `game.known` would remember this game. Until then, `bro set the power rule games.fullscreen to any` counts anything fullscreen as a game, so the lock stays away and the effects step aside. `bro power setting games.fullscreen back to default` undoes it.
3. **Tell them the trade.** With that rule, a fullscreen video holds the lock as well.

## Say

**Spoken:** It can't feel your controller, so it thinks you left. I can hold the screen for three hours.

**Written:** BrOS listens for the keyboard and mouse, and your controller is neither, so it decided you'd gone to bed. It leaves known games alone, but it didn't recognize this one. I can hold the screen for tonight, and I can teach it that anything fullscreen is a game. That should help the frames, too.
