+++
id = "arcade-at-2am"
kind = "goal"
topic = "neon"
checked = "2026.12.1+fb110388"
say = [
  "make it feel like 2 a.m. in an arcade",
  "I want neon and bad decisions",
  "give me that late night arcade feeling",
  "make my desktop feel like 1987",
  "I want it to feel like a mall at midnight",
  "set the vibe, I'm staying up",
  "make it look like the inside of a pinball machine",
]
near = { "it's late and my eyes hurt" = "easier-at-night", "my desktop looks cheap" = "looks-cheap", "open the arcade" = "none", "friends are coming over to play games" = "none", "I'm sitting in the back of a funeral" = "none", "keep it silent, I'm at a church service" = "none", "I'm presenting to a client" = "none" }
abilities = ["screen.status", "screen.time", "screen.restore"]
do = [
  { card = "turn the lights on", when = "Afterglow is warming the screen", use = "screen.time", back = "screen.restore" },
  { card = "the room", use = "bro ride vaporwave", back = "bro put it back" },
  { card = "the noise", use = "bro make it sound like an arcade", back = "bro give me glass sounds" },
  { card = "the point of an arcade", use = "bro let's play", back = "by hand: close the game" },
]

[facts]
"In the evening Afterglow warms the screen" = ["afterglow/lingo.toml", "warm the screen and soften its light in the evening"]
"goes silent while a game is running" = ["boombox/README.md", "Entering `locked-in` cuts playback and stays silent."]

[commands]
"bro which deck is this" = "deck current"
"bro why this level" = "send why"
"bro ride vaporwave" = "deck ride vaporwave"
"bro put it back" = "undo"
"bro make it sound like an arcade" = "boombox set pack arcade"
"bro give me glass sounds" = "boombox set pack glass"
"bro let's play" = "arcade"
+++
# Two in the morning, in an arcade

## What they're after

A place, with a smell of carpet and warm electronics. They don't want a menu of decks. Ask nothing. Build it and let them react. Taste requests get worse with every question.

## Look first

1. `screen.status`. This is the one everybody would miss. Is Afterglow on?
2. `bro which deck is this`, so there's a way home, and so you don't offer the deck they're already on.
3. `bro why this level`. On Chill the glow stays but the moving glass holds still, so ask for the charger.

## Think

An arcade is dark, with the light coming from the machines, in pink and cyan. The sound is half of it, and that's the half people forget.

Now the trap. They're asking for neon at the exact hour the computer takes neon away. In the evening Afterglow warms the screen, which turns cyan to a sort of soup and pink to salmon. You can ride the perfect deck and it'll look like a photo of an arcade left in a sunny window. So the first move is the opposite of the kind one: true colors, for tonight.

The tempting answer is a wallpaper with an arcade on it. That's a poster. Light and sound make a place, and a picture of a place doesn't.

Vaporwave is the natural deck. If they're already on it, Hackerman is the back room, where the one green machine is.

The arcade sounds stop by themselves when the real playing starts. Boombox goes silent while a game is running.

## Do

1. **True colors first,** with `screen.time` for two hours. `screen.restore` ends it early.
2. **The room.** `bro ride vaporwave`. `bro put it back` returns to the deck they had.
3. **The noise.** `bro make it sound like an arcade`. `bro give me glass sounds` is the way back if glass is what they had before.
4. **Finish the joke.** `bro let's play` opens the actual arcade. It's been in here the whole time.

## Say

**Spoken:** Afterglow's been melting your neon. Lights on, sound on. There's a real arcade in here, too.

**Written:** I put you on Vaporwave with the arcade sounds, and I'm holding true colors for two hours, because the evening warmth was turning all that cyan to soup. It comes back by itself, around the time you'll want it. One more thing: there's an actual arcade in here. Say the word and I'll open it.
