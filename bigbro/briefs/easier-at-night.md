+++
id = "easier-at-night"
kind = "goal"
topic = "eyes"
checked = "2026.12.1+1061652f"
say = [
  "make this nicer to read at night",
  "my eyes are tired",
  "the screen is too bright",
  "it's late and I'm still reading",
  "everything is too small to read",
  "can you make the screen softer",
  "I'm reading in bed",
  "the light is hurting my eyes",
  "the screen is blinding me",
  "I want to read before I go to sleep",
  "my eyes are sore from staring at this",
  "this screen is killing me",
]
near = { "why is my screen orange" = "something-off", "dim the screen to save battery" = "make-battery-last", "turn on dark mode in my browser" = "none", "good night" = "none" }
abilities = ["settings.change", "settings.restore", "screen.time", "screen.restore", "screen.brightness", "screen.backlight", "screen.backlight.restore"]
settings = ["notices.duration"]
shortcuts = ["Super+X"]
missing = []
do = [
  { card = "tonight", use = "screen.backlight", back = "screen.backlight.restore" },
  { card = "tonight", use = "screen.time", back = "screen.restore" },
  { card = "every evening", when = "they want it every night", use = "bro warm my screen every evening", back = "bro afterglow every evening off" },
  { card = "every evening", when = "the light is still harsh", use = "bro softer afterglow", back = "bro less soft afterglow" },
  { card = "bigger words", when = "they lean in or squint", use = "bro make the interface text 13 points", back = "bro make the interface text 11 points" },
  { card = "darker apps", when = "they like it dark in the daytime too", use = "bro dark apps", back = "bro let the deck pick the color scheme" },
  { card = "notices that wait", when = "messages fade too soon", use = "settings.change", back = "settings.restore" },
]

[facts]
"The usual size is 11" = ["fit/customize/appearance.json", "\"default\": 11,"]
"The Business deck keeps it off" = ["longboard/SCHEMA.md", "night light off, calm animations"]

[commands]
"bro what is afterglow doing" = "afterglow status"
"bro warm my screen every evening" = "afterglow every evening on"
"bro softer afterglow" = "afterglow softness softer"
"bro less soft afterglow" = "afterglow softness less soft"
"bro make the interface text 13 points" = "style set fit.font_ui_size 13"
"bro dark apps" = "style set fit.color_scheme dark"
"bro afterglow every evening off" = "afterglow every evening off"
"bro make the interface text 11 points" = "style set fit.font_ui_size 11"
"bro let the deck pick the color scheme" = "style set fit.color_scheme deck"
+++
# Make the screen easier on the eyes

## What they're after

Less glare now, and words they don't have to squint at. They may say "bright" and mean "small," or the other way around. Ask: **Just tonight, or every evening?** The tint can end by itself. Brightness stays where they set it.

## Look first

1. How bright is the screen? Open the shelf with Super+X and look for the brightness slider. It's there when BrOS can control the screen's light. A separate monitor usually has its own buttons.
2. Is Afterglow on already? `bro what is afterglow doing` says, and says why if something is holding it. The Business deck keeps it off because it promises true colors.
3. Is the trouble the light or the size of the letters? "Hurts" is usually light. "Squinting" is usually size.

## Think

Three different things make a screen tiring: how bright it is, how blue it is, and how small the words are. People ask for one and need two.

The tempting answer is dark mode alone. It changes apps that follow the color scheme, and a white web page stays white. Brightness helps everywhere, so it goes first.

Text size is the one nobody asks for. Offer it once, after the light is sorted.

## Do

Gentlest first. Stop as soon as they're comfortable.

1. Check `screen.brightness`. Offer to **turn the built-in light down** for two hours with `screen.backlight`. **Put back** uses `screen.backlight.restore`. A brightness key ends the timer.
2. **Warm it up for tonight.** Use `screen.time` to turn the warmth on for two hours. The usual schedule takes over when the timer ends. For every night, `bro warm my screen every evening`.
3. **Take off the edge.** `bro softer afterglow` dims the light one step, and that stays until `bro less soft afterglow`.
4. **Bigger words.** `bro make the interface text 13 points` enlarges menus and app text on every deck. The usual size is 11. Web pages have their own zoom: hold Ctrl and press plus.
5. **Darker apps.** `bro dark apps`, for people who like it dark in the daytime too.
6. **Notices that wait.** If messages fade before tired eyes get there, offer `settings.change` on `notices.duration`. `settings.restore` puts it back.

Use `screen.restore` to end the timer early, `bro afterglow every evening off` for good, `bro make the interface text 11 points`, and `bro let the deck pick the color scheme`.

## Say

**Spoken:** Turn the light down first, then I'll show you how to warm it up. Just tonight, or every evening?

**Written:** Start with the brightness slider in the shelf, since it helps everywhere. Then Afterglow takes the blue out, for two hours or every evening. If you're still leaning in, the words are too small, and that's one sentence to fix. Your eyes did the hard part all day.
