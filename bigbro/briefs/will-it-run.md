+++
id = "will-it-run"
kind = "judgment"
topic = "specs"
checked = "2026.12.1+fb110388"
say = [
  "will this game run on here",
  "can my laptop handle it",
  "do I have room for a 120 gig game",
  "is it worth buying this for my laptop",
  "A friend says this won't run on my machine",
  "it's on sale, can I run it or not",
  "should I bother downloading this",
]
near = { "I bought it and it won't open" = "game-wont-start", "find me a free game" = "none", "should I get a better laptop for games" = "should-i-replace-it", "can I get this program on here" = "none", "can I get Photoshop on here" = "none" }
abilities = ["storage.home"]
missing = ["game.needs"]
do = [
  { card = "what you have", use = "game.needs", until = "bro what is my rig", back = "nothing" },
  { card = "what you have", use = "storage.home", back = "nothing" },
  { card = "make room", when = "there isn't twice the download free", use = "by hand: clear the largest folder they don't need", back = "never" },
]

[facts]
"graphics, threads, memory and each screen" = ["lingo/lib/lingo/why.py", "fine for the full look"]

[commands]
"bro what is my rig" = "rig"
+++
# Will it run, and will it fit?

## What they're after

A yes or a no before they spend the money or the night. Ask: **Which game, and what does its store page ask for?** Big Bro knows this half of the question cold. The store page has the other half.

## Look first

1. `bro what is my rig`. It reads out the graphics, threads, memory and each screen. `game.needs` would hold them beside the game's list.
2. `storage.home`, for the free space.
3. The screen's size and speed, from the same rig report. It matters more than people think.

## Think

Three answers, and the mistake is giving only one.

**Will it fit?** The store's number is the finished size. The download has to land and unpack, and updates do it again, so near twice the size is comfortable. A game that just barely fits will install today and refuse next month's patch.

**Will it run?** Compare graphics first, memory second, processor last. A built-in graphics chip under a list that asks for a separate card means low settings at best. Less memory than the minimum is a real no.

**Will it run *here*?** This is the one everybody forgets. Windows games usually run through Steam. Some online games carry a guard that refuses to, however strong the computer is. A quick look at what other Linux players say about that one title beats every number on this page.

The link worth making is the screen. "Recommended" usually means 1080p. The same game on a 4K screen is drawing four times as much, so a machine that passes the list can still crawl. Running it at 1080p turns that no into a yes.

The tempting answer is to compare one number with another and say yes. People have cleared an evening's worth of space for a game that was never going to let them in.

Steam refunds most games if they ask within two weeks and have played under two hours. So a maybe has a cheap test.

## Do

1. **Say both halves.** What the game asks for, what `bro what is my rig` says they have, and one verdict. `game.needs` would lay the two side by side.
2. **Short on space?** Show the largest folders and let them choose. `storage.home` has them in order.
3. **It's a maybe.** Suggest buying it on Steam tonight and playing for an hour. That's what the two hours are for.

## Say

**Spoken:** It'll fit, with room for patches. It'll run at 1080p. Check that its online mode likes Linux before you pay.

**Written:** You have 210 GB free and it needs 90, so it fits with room to unpack. Your graphics are right at the minimum, so expect low settings, and run it at 1080p instead of your screen's full size. One thing I can't see from here is whether its anti-cheat allows Linux. Look that up first.
