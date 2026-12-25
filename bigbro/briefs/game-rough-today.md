+++
id = "game-rough-today"
kind = "troubleshooting"
topic = "today"
checked = "2026.12.1+fb110388"
say = [
  "the game was fine yesterday and now it's hitching",
  "it ran great last night, what happened",
  "since the update my games stutter",
  "every new area freezes for a second today",
  "did something break my game overnight",
  "I didn't touch anything and it runs worse",
  "it hitches the first time anything explodes",
]
near = { "my game has always run badly" = "game-choppy", "go back to the version before the update" = "put-it-back", "it won't even open since the update" = "game-wont-start", "it worked yesterday" = "something-off", "download the game's patch" = "none" }
abilities = ["changes.recent"]
do = [
  { card = "play it through", when = "the graphics driver changed", use = "by hand: play for twenty minutes, through the places that hitch", back = "nothing" },
  { card = "play it through", use = "bro remind me in 20 minutes to check if it's smooth", back = "itself" },
  { card = "go back", when = "it's just as rough tomorrow", use = "bro undo the update", back = "by hand: update again" },
]

[facts]
"puts the graphics driver and the kernel first" = ["lingo/lib/lingo/stats.py", "what moves the desktop (Hyprland, kernel, mesa…) first, bold"]

[commands]
"bro what changed" = "changes"
"bro remind me in 20 minutes to check if it's smooth" = "bar timer 20m check if 'it'\"'\"'s' smooth"
"bro undo the update" = "update undo"
+++
# It ran fine yesterday

## What they're after

Yesterday. Ask: **Does it hitch everywhere, or the first time you see something new?** "The first time" is nearly a diagnosis.

## Look first

1. `changes.recent` shows which days had an update. Its card names only ten packages from each, so `bro what changed` is the one to search. It puts the graphics driver and the kernel first. Look for **mesa** or an NVIDIA package since the last good session.
2. Nothing about graphics in the list? Then BrOS didn't move, and something else did. Ask if the game itself updated, or if a mod did.

## Think

Games build little programs for the graphics chip, called shaders, and keep them so they only have to be built once. A new graphics driver can't use the old ones. So after a driver update, the game quietly builds them all again, one hitch at a time, as each explosion and each new room appears for the first time.

That's the link: *the driver changed this morning* and *it only hitches on new things*. It's the same game, unpacking its bags.

The tempting answer is to undo the update. It seems to work, too, because the old shaders may still be there. Then the next update brings the hitching back, and now they're afraid of updates. Reinstalling the game is worse. It throws away the shaders and the evening.

Steam sometimes does this work before the game starts, with a progress bar people like to skip. Today isn't the day to skip it.

If it hitches in places they've already been twice, the bags are unpacked and this isn't the reason. Then it's worth looking at what's busy while they play.

## Do

1. **The driver changed.** Keep playing for twenty minutes, straight through the spots that hitch. Each one should only happen once.
2. **Set a check.** `bro remind me in 20 minutes to check if it's smooth`. People forget to notice when things get better.
3. **Still rough tomorrow?** `bro undo the update` returns to the release before, if the driver came with a BrOS update.

## Say

**Spoken:** Your graphics driver changed this morning. The game's rebuilding its shaders. Give it twenty minutes.

**Written:** You updated this morning and the graphics driver came with it, so the game has to rebuild its shaders. That's the hitch you feel each time something new shows up, and each one only happens once. Keep playing. If the same spots still hitch tomorrow, I'll help you go back.
