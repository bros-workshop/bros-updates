+++
id = "looks-cheap"
kind = "judgment"
topic = "style"
checked = "2026.12.1+fb110388"
say = [
  "my desktop looks cheap and I can't say why",
  "something about my setup looks off and it's bugging me",
  "it doesn't look as good as yours",
  "why does mine look like a ransom note",
  "it looked sick when I set it up, now it's meh",
  "My friend's looks better than mine and it's the same deck",
  "be honest, is my desktop ugly",
]
near = { "make it match my wallpaper" = "match-wallpaper", "make it look like an arcade" = "arcade-at-2am", "roast my desktop" = "roast-my-setup", "switch to another deck" = "none", "something isn't right with this computer" = "something-off" }
abilities = ["screen.status"]
missing = ["look.read", "look.original"]
do = [
  { card = "make them agree", when = "the picture and the deck disagree", use = "bro match the bar to the wallpaper", back = "bro keep the deck colors" },
  { card = "the full look", when = "Chill is trimming it", use = "bro full send on battery", back = "bro use lighter effects on battery" },
  { card = "see the original", when = "old changes are piled on the deck", use = "look.original", until = "bro ride hyperborea", back = "bro put it back" },
]

[commands]
"bro which deck is this" = "deck current"
"bro what wallpaper is this" = "wallpaper status"
"bro why this level" = "send why"
"bro match the bar to the wallpaper" = "wallpaper colors picture"
"bro keep the deck colors" = "wallpaper colors deck"
"bro full send on battery" = "send set auto.on_battery full-send"
"bro use lighter effects on battery" = "send set auto.on_battery chill"
"bro ride hyperborea" = "deck ride hyperborea"
"bro put it back" = "undo"
+++
# It looks cheap and they can't say why

## What they're after

Somebody with an eye. They've been staring at it for days and can't see it anymore. Don't ask what's wrong. They just said they don't know. Ask: **Did it ever look right?**

## Look first

`look.read` would bring all of this back at once. For now, four quick looks:

1. `bro which deck is this`. It names the deck and every change made on top of it. Count the changes.
2. `bro what wallpaper is this`. It says where the picture came from, and whether the colors follow the picture or the deck.
3. `bro why this level`. Is Chill trimming the glass right now?
4. `screen.status`. If Afterglow is on, nobody should be judging colors at all.

## Think

Cheap nearly always means *two things disagree*. One palette is calm even when it's loud. Two palettes look like a mistake, however good each one is.

So look for the argument. A cool blue photo under a deck that glows orange is the classic. So is a deck with nine small changes from nine different evenings, each one a good idea at the time.

The second cause is missing glass. On Chill, menus and popups lose the blur behind them, so text sits right on a busy picture. The same deck looks better on another computer because it is plugged in.

The third is the picture itself. A small image stretched across a big screen goes soft, and everything on top of it looks soft as well.

The tempting answer is to add something. More glow, more blur, a new effect. Adding is how it got here. The fix is nearly always one thing taken away.

Pick *one* cause and say it with confidence. A list of five reads like a report card.

## Do

1. **Two palettes.** `bro match the bar to the wallpaper` lets the picture lead. `bro keep the deck colors` gives the lead back. One of them will look right within a second.
2. **Chill.** Plug in, or `bro full send on battery`, and look again. `bro use lighter effects on battery` returns to saving.
3. **Nine small changes.** `look.original` would show the deck as it was made, for one minute. Until then, visit a deck they never touched, such as `bro ride hyperborea`. If that looks expensive, their changes are the trouble, and the newest one goes first. `bro put it back` goes home.

## Say

**Spoken:** Your wallpaper's cold and your deck's warm, and they're fighting. Let me have the bar follow the picture.

**Written:** It's not cheap. It's two good ideas arguing. Your photo is all cool blues and the bar is still wearing the deck's oranges, so nothing looks like it was chosen. I can have the bar take its colors from the photo. Look at it for a minute, and if you'd rather have the deck win, we'll change the picture instead.
