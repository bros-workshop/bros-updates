+++
id = "game-too-dark"
kind = "troubleshooting"
topic = "dark"
checked = "2026.12.1+1061652f"
say = [
  "I can't see anything in this game",
  "why is this game so dark",
  "I keep dying because it's pitch black in there",
  "the caves are just black",
  "I maxed the brightness in game and it's still dark",
  "horror game is unplayable, can't see the hallway",
  "everything in the game looks brown at night",
]
near = { "the screen is too bright for me" = "easier-at-night", "my laptop screen is dim all day" = "none", "the photos I edited look blue now" = "last-nights-colors", "turn on dark mode" = "none" }
abilities = ["screen.status", "screen.time", "screen.restore", "screen.brightness", "screen.backlight", "screen.backlight.restore"]
shortcuts = ["Super+X"]
missing = []
do = [
  { card = "for tonight's game", when = "Afterglow is warming the screen", use = "screen.time", back = "screen.restore" },
  { card = "for tonight's game", when = "the backlight is low", use = "screen.backlight", back = "screen.backlight.restore" },
  { card = "every evening", when = "they like the color and miss the light", use = "bro less soft afterglow", back = "bro softer afterglow" },
]

[facts]
"warms the screen and softens its light" = ["afterglow/lingo.toml", "warm the screen and soften its light in the evening"]

[commands]
"bro less soft afterglow" = "afterglow softness less soft"
"bro softer afterglow" = "afterglow softness softer"
+++
# A game that's too dark to play

## What they're after

To see the thing that's killing them. Ask nothing yet. The clock and the screen will probably answer.

## Look first

1. `screen.status`. Is Afterglow on right now, and how warm is it?
2. The time of day. Ask if it was this dark this afternoon, if the first check is a maybe.

## Think

In the evening, Afterglow warms the screen and softens its light. On a web page that's kind. In a cave it's a catastrophe, because the softening takes most from what was dark to begin with, and dark blues and greens go first. Shadows that were hard to read at four in the afternoon are gone by eleven.

So the link is: *it's late* and *this game is dark*. The game hasn't changed since lunch. The screen has.

The tempting answer is the game's own brightness slider. It works, sort of. Then tomorrow afternoon the same game looks washed out and gray, and they move it again, and they never find out why they keep moving it.

The second suspect is the screen's light, turned down in bed and forgotten.

If Afterglow is off and the light is up, believe the game. Some of them are just dark, and then the slider is the right tool after all.

## Do

1. **Afterglow is on.** Offer true colors for as long as they'll play, with `screen.time` for two hours. The warmth comes back by itself, about when they should be thinking about bed. `screen.restore` ends it early.
2. **Put the game's slider back** to the middle if they've been moving it.
3. **The light is low.** Check `screen.brightness`, then offer `screen.backlight` for two hours. **Put back** uses `screen.backlight.restore`. If there’s no reading, try the slider in Super+X or the external display’s own buttons.
4. **They like the color and only miss the light.** `bro less soft afterglow` keeps the warmth and gives back one step of brightness. `bro softer afterglow` undoes it.

## Say

**Spoken:** It's not the game, it's the hour. Afterglow's dimming your shadows. Want true colors for two hours?

**Written:** Afterglow has been softening the screen since this evening, and the first thing it takes is detail in the shadows. I can give you true colors for two hours, and then the warm screen comes back by itself. Put the game's brightness back to the middle, too, or it'll look washed out tomorrow.
