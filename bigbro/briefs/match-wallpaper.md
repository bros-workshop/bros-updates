+++
id = "match-wallpaper"
kind = "goal"
topic = "match"
checked = "2026.12.1+fb110388"
say = [
  "match this to my wallpaper",
  "make everything go with this picture",
  "I changed the wallpaper and now nothing matches",
  "make the colors come from my photo",
  "I want the whole thing to look like this picture",
  "the borders don't go with my background",
  "build a look around this wallpaper",
]
near = { "it looks off and I don't know why" = "looks-cheap", "change my wallpaper" = "none", "my photo looks blue today" = "last-nights-colors", "match the bar to the wallpaper" = "none" }
abilities = ["screen.status", "screen.time", "screen.restore"]
do = [
  { card = "pin the picture", use = "bro keep my wallpaper on every deck", back = "bro restore how wallpaper follows the deck" },
  { card = "let it lead", use = "bro match the bar to the wallpaper", back = "bro keep the deck colors" },
  { card = "true colors while we choose", when = "Afterglow is on", use = "screen.time", back = "screen.restore" },
  { card = "the rest of it", when = "a deck is close to the picture", use = "bro ride hyperborea", back = "bro put it back" },
]

[commands]
"bro what wallpaper is this" = "wallpaper status"
"bro which deck is this" = "deck current"
"bro keep my wallpaper on every deck" = "wallpaper follow-deck off"
"bro restore how wallpaper follows the deck" = "wallpaper follow-deck default"
"bro match the bar to the wallpaper" = "wallpaper colors picture"
"bro keep the deck colors" = "wallpaper colors deck"
"bro ride hyperborea" = "deck ride hyperborea"
"bro put it back" = "undo"
+++
# Match everything to the wallpaper

## What they're after

One look, with their picture as the boss. Ask: **Is the picture staying?** If it is, everything else can move.

## Look first

1. `bro what wallpaper is this`. It says which picture, and whether the colors already come from it.
2. `bro which deck is this`. The deck owns the borders, the fire and the cursor.
3. `screen.status`. Don't match colors through an orange filter.

## Think

There are two sources of color on this desktop, and that's the part nobody knows. The bar and the menus can take their colors from the picture. The borders, the burning windows and the cursor take theirs from the deck. Turn on the first and you get a desktop that's matched from the neck up.

So the whole job is two steps: let the bar follow the picture, then choose the deck that was going the same way already. An icy photo wants Hyperborea. Pink and purple want Vaporwave. Deep greens want Hackerman. Reds want Hellfire. Anything quiet wants Business, which keeps its opinions to itself.

Now the trap. Riding a deck usually brings that deck's own wallpaper. So the obvious order, deck first, throws away the one picture they told you to keep. It feels like a betrayal, and it takes one sentence to prevent. Pin the picture *before* touching the deck.

The tempting answer is to stop after the bar. It looks like it worked, until a window opens with orange edges.

Match the second color in the picture, too, and forget about the biggest. A photo that's mostly black with one red lantern is a red picture.

## Do

1. **Pin the picture.** `bro keep my wallpaper on every deck`. `bro restore how wallpaper follows the deck` undoes it.
2. **Let it lead.** `bro match the bar to the wallpaper`, and `bro keep the deck colors` to go back.
3. **Afterglow on?** Use `screen.time` for true colors while they choose, and `screen.restore` after.
4. **Pick the deck.** `bro ride hyperborea`, or whichever fits. `bro put it back` returns to the last one. Offer one deck, with a reason.

## Say

**Spoken:** Your picture's pinned. The bar's following it now. The borders belong to the deck, and Hyperborea's your blue.

**Written:** I pinned your photo so it stays whatever we do next, and the bar is taking its colors from it. The borders and the fire belong to the deck, though, and yours runs orange. Hyperborea is built from the same cold blues as your picture. Want to see it? One word brings the old one back.
