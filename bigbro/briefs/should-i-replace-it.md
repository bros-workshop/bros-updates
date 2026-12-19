+++
id = "should-i-replace-it"
kind = "judgment"
topic = "replace"
checked = "2026.12.1+44f60450"
say = [
  "is it time for a new laptop",
  "should I upgrade or just buy a new one",
  "is this thing dying",
  "would more RAM fix it",
  "my laptop is getting old, what do I do",
  "talk me out of buying a new computer",
  "what's the weakest part of my machine",
]
near = { "will this one game run" = "will-it-run", "I'm giving this laptop away" = "giving-it-away", "it got slow today" = "slow", "what's my battery health" = "none" }
abilities = ["performance.slow", "storage.home", "battery.read", "readings.history"]
missing = []
do = [
  { card = "what's tired", use = "battery.read", back = "nothing" },
  { card = "what's tired", use = "performance.slow", back = "nothing" },
  { card = "what's tired", use = "storage.home", back = "nothing" },
  { card = "ask it twice", use = "by hand: look again during the thing that makes them want a new one", back = "nothing" },
]

[facts]
"how much of its first-day size is left" = ["lingo/lib/lingo/stats.py", "% of new"]

[commands]
"bro how much battery is left" = "battery"
"bro what is my rig" = "rig"
+++
# Is it time for a new one?

## What they're after

Permission, usually. Sometimes permission to buy, and sometimes to not. Ask: **What did it do that made you ask?** There was a moment. The moment is the evidence.

## Look first

1. `battery.read` or `bro how much battery is left`. The health line says how much of its first-day size is left.
2. `performance.slow`, while the annoying thing is happening. Is it waiting on memory, the drive or the processor? `readings.history` shows recent CPU and memory readings while Big Bro was open, up to 15 minutes. It can’t establish a pattern over a week.
3. `storage.home`, for free space.
4. `bro what is my rig`, for how much memory there is.

## Think

Computers don't get old all at once. One part gets tired and makes the rest look bad. So the question isn't "is it old", it's "*which part*".

- Waiting on memory, over and over: more memory, if this model lets you add it. That's the best money in computing.
- A battery around sixty percent of new: a battery. Many people buy a whole laptop to get one.
- A nearly full drive: an afternoon of deleting.
- Hot and loud after some years: dust, and ten minutes with a can of air.
- Waiting on the graphics in the games they love: now it's honest. In a laptop that part hardly ever comes out.

The link they haven't made is that the complaint and the cause are different parts. "It's slow" is often memory. "It dies on me" is the battery. Neither is the computer.

The tempting answer is to go by its age. A six-year-old machine with one new part can beat a cheap new one, and it already knows where everything is.

The other temptation is to be loyal. If two big parts are gone, or the games they want need graphics it'll never have, say so. Talking somebody out of a laptop they need isn't thrift.

## Do

1. **Name the one tired part,** with its number: the health from `battery.read`, the waits from `performance.slow`, or the free space from `storage.home`.
2. **Say what fixing it takes,** in plain money terms: a battery, some memory, a free afternoon, or a new machine. Prices change, so let them check today's.
3. **Look twice.** Check again during the thing that bothers them. An idle laptop always looks young.

## Say

**Spoken:** Keep it. The battery's at 58 percent of new, and everything else is fine. Buy the battery.

**Written:** One part is tired, and it isn't the one you think. Your battery holds 58 percent of what it did on day one, which is why it dies on you. Memory's comfortable, the drive has room, and nothing was waiting on the processor. Replace the battery and ask me again next year.
