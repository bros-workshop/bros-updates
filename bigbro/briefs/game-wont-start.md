+++
id = "game-wont-start"
kind = "troubleshooting"
topic = "launch"
checked = "2026.12.1+bb9cbf6e"
say = [
  "I hit play and nothing happens",
  "the game won't launch",
  "it says it's running but I don't see it",
  "I can hear the game but there's no window",
  "Steam says running and then stops",
  "game closes itself right after I start it",
  "clicked it like five times, nothing",
]
near = { "how do I get a game on here" = "will-it-run", "the game opens but runs badly" = "game-choppy", "a normal app won't open" = "something-off", "start my game" = "none", "this exe I downloaded does nothing" = "none" }
abilities = ["windows.find", "playback.list", "storage.home", "changes.recent"]
shortcuts = ["Super+Tab"]
missing = []
do = [
  { card = "go to it", when = "it's running somewhere", use = "windows.find", back = "nothing" },
  { card = "start clean", when = "an old copy is stuck", use = "bro close steam", back = "by hand: open Steam again" },
  { card = "make room", when = "the drive is nearly full", use = "storage.home", back = "nothing" },
]

[facts]
"a workspace of its own called gaming" = ["hypr/config/windowrules.lua", "local gamingWorkspace = \"name:gaming\""]

[commands]
"bro why this level" = "send why"
"bro close steam" = "kill steam"
+++
# The game won't start, or so it seems

## What they're after

To play. They've clicked Play five times, so there may be five of them by now. Ask: **Do you hear it?**

## Look first

1. Check `windows.find` for a game window and `playback.list` for an active stream. A game can start quietly, or keep playing sounds after its window closes.
2. `bro why this level`. If a game is named, BrOS can see its window right now.
3. `storage.home`. A full drive stops games at the door, usually without a word about why.
4. `changes.recent`, if it opened fine last time.

## Think

BrOS gives the games it recognizes a workspace of its own called gaming. The window opens there. If they clicked away while it was loading, the game opened behind the curtain, and they're looking at the same old desktop thinking nothing happened.

A window listed on another workspace gives them a way straight back in. If you only see an audio stream, check which app owns it before suggesting a new launch. A launcher can keep playing its own music.

The tempting answer is to click Play again. Steam either ignores it or starts a second copy that trips over the first. The other one is to verify the files or reinstall, and that's a long evening for a window that was one key away.

If it's silent and BrOS sees no game, check for a stuck copy from last time, no room on the drive, or something that changed since it last started. A Windows game can also have a guard that refuses to run here. Steam's page and other players' notes can help with that.

A crash a second after the window appears points at the newest mod. Take that one out first.

## Do

1. **It's running.** Pick the game in `windows.find` to go to it, or press Super+Tab to use the window switcher.
2. **It's stuck.** `bro close steam` asks first. Open Steam again and press Play once.
3. **The drive is nearly full.** Show the largest folders from `storage.home` and let them choose.
4. **It opens and dies.** Pull the last mod added, then try again. With many mods, take out half, and see which half was guilty.

## Say

**Spoken:** I found your game on the gaming workspace.

**Written:** Your game is open on the gaming workspace. Pick the game window to go there, or press Super+Tab.
