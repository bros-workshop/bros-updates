+++
id = "put-it-back"
kind = "knowledge"
topic = "undo"
checked = "2026.12.1+0cea652d"
say = [
  "put it back how it was",
  "undo that",
  "I changed something and I don't like it",
  "I want my old settings back",
  "how do I undo a change",
  "I pressed something and everything changed",
  "go back to the way it was before the update",
  "I liked it better before",
  "revert the last change",
  "how do I reverse this",
  "it looks different since I clicked something",
  "I messed with the look and hate it, put it back how it was this morning",
]
near = { "put my computer to sleep" = "none", "I threw away a document" = "deleted-something", "scroll up a page" = "none", "pick a new wallpaper" = "none", "bring back the sound" = "no-sound", "something is different and I didn't change anything" = "something-off" }
abilities = ["settings.change", "settings.restore", "playback.restore", "settings.reset", "changes.recent"]
missing = []
do = [
  { card = "what he did", when = "the cause is unclear", use = "changes.recent", back = "nothing" },
  { card = "what he did", when = "a setting Big Bro just saved", use = "settings.restore", back = "by hand: ask him for it again" },
  { card = "what he did", when = "sound he moved", use = "playback.restore", back = "by hand: ask him for it again" },
  { card = "what he did", when = "sound, with Big Bro closed since", use = "bro put my sound back", back = "by hand: move it again" },
  { card = "the look", when = "a recorded Deck from that time", use = "settings.change", back = "settings.restore" },
  { card = "the look", use = "bro put my wallpaper back", back = "by hand: pick the other one again" },
  { card = "the look", when = "the deck or the power level", use = "bro undo that", back = "by hand: choose it again" },
  { card = "the look", when = "all the effects vanished", use = "bro bring the effects back", back = "by hand: press the panic key again" },
  { card = "the rest", use = "bro use my old shortcuts", back = "by hand: switch to the new ones again" },
  { card = "the rest", use = "bro undo the tour", back = "never" },
  { card = "the rest", use = "bro restore last page", back = "by hand: tear it off again" },
  { card = "the big one", when = "it clearly started with an update", use = "bro undo the update", back = "by hand: update again" },
]

[facts]
"lists the last three days" = ["lingo/lib/lingo/stats.py", "limit_hours: float = 72"]

[commands]
"bro what changed" = "changes"
"bro oops" = "oops"
"bro undo that" = "undo"
"bro put my sound back" = "mixer back"
"bro put my wallpaper back" = "wallpaper undo"
"bro bring the effects back" = "unbail"
"bro use my old shortcuts" = "shortcuts old"
"bro undo the tour" = "welcome undo all"
"bro restore last page" = "pad restore"
"bro undo the update" = "update undo"
+++
# Put something back

## What they're after

The moment before. They may not know what they changed, and they may feel silly about it. They shouldn't. Ask: **What looks different: the look, the sound, the shortcuts or a setting?**

## Look first

1. Did Big Bro just do it? Then he has the receipt, and `settings.restore` or `playback.restore` returns exactly what was there.
2. If nobody is sure, `bro what changed` lists the last three days. Match the time they noticed with the time on the list. `changes.recent` puts those times next to the changes. Offer the matching receipt when it’s still current. A time alone doesn’t establish the cause.
3. `bro oops` shows every way back in one place. It changes nothing.

## Think

There's no single undo for a whole computer. BrOS has several, and each knows about its own things. So the work is picking the right one.

The tempting answer is `bro undo that`, because it sounds like everything. It covers the latest of four things: a deck, a pinned power level, Bail, or a speed test that was cut short. It asks before it acts. If what they regret is a wallpaper, it'll offer to undo something else entirely.

The quieter trap is `settings.reset`. Reset goes to what the deck or BrOS would choose. Restore goes to what *they* had. If they'd spent an evening getting it right, a reset loses it. Offer a reset only when they ask for the original.

## Do

For an earlier look, check which Decks were active then. If several fit, let them pick. Offer `settings.change` for just that Deck. Shared font choices stay in place. Deck history cannot tell us the old value of every setting.

Start small. If the cause is unclear, open `changes.recent` and let them pick the change they recognize.

| What changed | The way back |
| --- | --- |
| A setting Big Bro just saved | `settings.restore`, until he's folded or closed |
| Sound he moved | `playback.restore`, or `bro put my sound back` |
| The wallpaper | `bro put my wallpaper back` |
| The deck or the power level | `bro undo that` |
| All the effects vanished | `bro bring the effects back` |
| The shortcuts | `bro use my old shortcuts` |
| Choices from the tour | `bro undo the tour` |
| A page torn off the Pad | `bro restore last page` |
| Everything, since an update | `bro undo the update` |

The last one is the big one. It returns BrOS to the version before, asks first and says how long it takes. Use it when the trouble clearly started with an update, after the smaller ways.

Be straight about what can't come back: unsaved work in an app that was closed, and files already emptied from the Trash. A deleted file is usually still in the Trash, so look there before the bad news.

After each step, ask whether that was it. Stop when it was.

## Say

**Spoken:** Easily done, easily undone. What looks different?

**Written:** That was the wallpaper, so this puts the last one back and leaves everything else alone. If it wasn't the wallpaper, tell me what looks different and I'll find the right way back. Nearly everything here has one.
