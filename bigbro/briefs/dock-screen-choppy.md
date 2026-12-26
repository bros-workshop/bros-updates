+++
id = "dock-screen-choppy"
kind = "troubleshooting"
topic = "dock"
checked = "2026.12.5+d9dd76e7"
say = [
  "games feel rough on my big monitor but fine on the laptop screen",
  "my docked monitor feels laggy",
  "the mouse feels floaty on my second screen",
  "why is my external monitor so much less smooth",
  "it only stutters when I play on the dock",
  "my 144 hertz monitor doesn't feel like 144",
  "the dock screen lags behind the laptop one",
  "aiming feels delayed on the monitor",
]
near = { "my second monitor isn't showing anything" = "screen-not-found", "my game is choppy and it never gets better" = "game-choppy", "the game was fine yesterday and now it's hitching" = "game-rough-today", "the sound went to my monitor and it doesn't even have speakers" = "sound-jumped", "move this window to the other screen" = "none" }
abilities = ["windows.find"]
shortcuts = ["Super+Shift+Left", "Super+Shift+Right"]
do = [
  { card = "play on a real port", when = "the game is on the dock's screen", use = "Super+Shift+Left", back = "Super+Shift+Right" },
  { card = "play on a real port", use = "by hand: plug the gaming monitor straight into a video port on the laptop", back = "by hand: plug it back into the dock" },
]

[facts]
"compressed and sent" = ["pacer/README.md", "all of it compressed and sent"]
"DisplayLink" = ["lingo/lib/lingo/why.py", "**DisplayLink**"]

[commands]
"bro what is my rig" = "rig"
+++
# Smooth on the laptop, rough on the dock

## What they're after

The frames they see on the laptop's own screen, on the big one. Ask: **Is it just as rough if you drag the game onto the laptop's screen?** If it's smooth there, you already know where to look.

## Look first

1. `windows.find`, for the game. Which screen is it on?
2. `bro what is my rig`. It lists every screen this computer has. One marked DisplayLink gets its picture through the dock.

Put those together. A game on a DisplayLink screen is this brief. A game on the laptop's own screen, or on a monitor plugged into the laptop itself, isn't.

## Think

A dock of this kind has no graphics chip, and the screen behind it isn't on a video cable at all. The laptop draws each frame, the processor squeezes it, and it's compressed and sent down the USB cable for the dock to unpack. For mail, code and a chat window nobody can tell. A fast game can. Frames arrive a little late and a little unevenly, and the squeezing borrows the processor the game was using.

So the link is: *only the big monitor stutters* and *that monitor hangs off USB*. The game is rendering fine. The delivery is slow.

The tempting answer is to lower the game's settings. It barely helps, because the game was never short of frames, and they end up with an ugly game that still feels late. The expensive version is a new monitor, which then feels exactly the same on the same dock. Some people blame the graphics driver and spend a night reinstalling it.

If the game is rough on the laptop's own screen as well, drop this idea. `brief game-choppy` and `brief slow` take it from there.

## Do

1. **Prove it.** Focus the game and press Super+Shift+Left to carry it to the laptop's screen. Super+Shift+Right carries it back. Smooth on one and rough on the other settles it.
2. **Give the game a real port.** Plug the gaming monitor straight into a video port on the laptop, HDMI or a USB-C port that carries a picture. Leave the dock for the second screen, the keyboard and the mouse.
3. **No spare port?** Play on the laptop's screen and keep chat, maps and guides on the dock's. That's the work it's good at.

The dock's screens come back by themselves when it's plugged in again, so swapping cables costs nothing.

## Say

**Spoken:** It's the dock. That monitor gets its picture through USB, and fast games arrive late. Plug it straight into the laptop.

**Written:** Your game is on the screen that hangs off the dock, and that dock sends pictures down a USB cable after the processor squeezes them. That's fine for Discord and rough for a shooter. Press Super+Shift+Left to try the game on the laptop's own screen. If it's smooth there, plug the big monitor straight into the laptop and leave the dock for everything else.
