+++
id = "game-choppy"
kind = "troubleshooting"
topic = "frames"
checked = "2026.12.5+d9dd76e7"
say = [
  "my game is choppy and it never gets better",
  "this game runs like garbage on here",
  "low fps in everything I launch outside Steam",
  "my modded game stutters but the normal one doesn't",
  "emulator is dropping frames",
  "it should run way better than this",
  "frames tank as soon as anything happens",
]
near = { "this game ran perfectly until today" = "game-rough-today", "I keep teleporting in matches" = "game-lag-spikes", "the whole desktop is choppy, no game open" = "slow", "show the frame rate on screen" = "none" }
abilities = ["performance.slow"]
missing = ["game.known", "graphics.card"]
do = [
  { card = "try it now", when = "Big Bro sees no game", use = "bro lock in", back = "bro let it decide" },
  { card = "every time", when = "that helped", use = "game.known", until = "bro set the power rule games.fullscreen to any", back = "bro power setting games.fullscreen back to default" },
  { card = "the fast card", when = "the laptop has two graphics chips and the game starts outside Steam", use = "graphics.card", until = "by hand: add the game to Steam as a non-Steam game and start it there", back = "by hand: remove it from Steam's library" },
  { card = "something else", when = "BrOS already knew it was a game", use = "performance.slow", back = "nothing" },
]

[facts]
"a name it knows, a launch from Steam" = ["send/lib/send/detect.py", "started by Steam"]
"the game line says none" = ["send/lib/send/cli.py", "  game      none"]
"windows turn solid" = ["send/README.md", "**1.0** (nothing to composite behind a game)"]
"two GPUs" = ["lingo/lib/lingo/why.py", "two GPUs (hybrid): the desktop runs on the integrated one, games on the discrete one"]
"hands games to the NVIDIA card" = ["installer/apps/steam", "export __NV_PRIME_RENDER_OFFLOAD=1"]

[commands]
"bro why this level" = "send why"
"bro what graphics card do I have" = "rig"
"bro lock in" = "send locked-in"
"bro let it decide" = "send auto"
"bro set the power rule games.fullscreen to any" = "send set games.fullscreen any"
"bro power setting games.fullscreen back to default" = "send unset games.fullscreen"
+++
# The game stutters and nobody told BrOS

## What they're after

The frames they paid for. Ask: **How do you launch it?** If the answer is anything but Steam, you may already have it.

## Look first

Leave the game running. It has to be open for any of this to mean something.

1. `bro why this level`. Find the line that starts with "game". If the game is named there, BrOS stepped aside for it. If the game line says none, BrOS thinks they're still on the desktop.
2. `bro what graphics card do I have`. If it says two GPUs, this laptop picks a chip for each program.
3. `performance.slow`, only if the game is named. It says whether the game is waiting on memory, the drive or the processor.

## Think

When BrOS recognizes a game it goes to Locked In. The glass, the glow and the animations stop, windows turn solid, and the graphics chip belongs to the game. People never notice, because it works.

It recognizes games by a name it knows, a launch from Steam, or the game saying so itself. A mod launcher, a standalone download or an emulator can slip past all three. Then the game shares the graphics chip with a very pretty desktop, and nothing on the screen says so.

That's the link to make: *it launches outside Steam* and *it's always choppy*.

On a laptop with two graphics chips the same slip costs twice. The desktop lives on the small chip, and BrOS hands games to the NVIDIA card when they start from its Steam. Started any other way, the game draws on the small chip while the card they paid for sleeps.

The tempting answer is to lower the game's settings. It even helps a little, so people stop there and play an ugly version of a game that was never the problem.

If BrOS did recognize it, let that idea go. Memory waits mean something else has to close. Drive waits mean it's loading from somewhere slow. Busy graphics and no waits means the game really is that heavy, and now lowering settings is honest advice.

## Do

1. **Game line says none.** `bro lock in` while it's running, then play for two minutes. `bro let it decide` hands the choice back.
2. **It helped?** Make it stick. `game.known` would remember this one game. Until then, `bro set the power rule games.fullscreen to any` treats anything fullscreen as a game. That includes fullscreen video, and `bro power setting games.fullscreen back to default` returns to the usual rule.
3. **Two chips, and it starts outside Steam.** In Steam, add it as a non-Steam game and start it there. That fixes both halves: BrOS knows it's a game, and it gets the fast card. `graphics.card` would say which chip a game is on.
4. **It was already Locked In.** Use what `performance.slow` found, and say the one thing it's waiting on.

## Say

**Spoken:** BrOS doesn't know that's a game. Say the word and I'll clear the stage for it.

**Written:** You launched this one outside Steam, so BrOS is still running the full desktop behind it. I can go to Locked In now, which gives the graphics chip to the game. Play for two minutes. If it's smooth, I'll set things up so you never have to ask again.
