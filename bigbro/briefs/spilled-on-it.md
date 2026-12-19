+++
id = "spilled-on-it"
kind = "troubleshooting"
topic = "spill"
checked = "2026.12.1+b67e9890"
say = [
  "I spilled something on it",
  "I spilled coffee on my laptop",
  "water got in the keyboard",
  "I knocked my drink over the computer",
  "it got wet",
  "the kid poured juice on it",
  "my laptop was out in the rain",
]
near = { "some keys stopped working" = "typing-wrong", "I dropped it" = "something-off", "it's burning hot" = "loud-fan", "I want copies of my files" = "back-it-up" }
abilities = ["storage.home"]
do = [
  { card = "right now", use = "by hand: unplug it and hold the power button until it goes dark", back = "by hand: turn it on once it's dry" },
  { card = "right now", when = "it's a few drops on the lid and they want the windows closed politely", use = "bro shut down", back = "by hand: turn it on once it's dry" },
  { card = "afterward", when = "it starts again", use = "storage.home", back = "nothing" },
  { card = "afterward", when = "it starts again", use = "bro is everything okay", back = "nothing" },
]

[commands]
"bro shut down" = "peace shutdown"
"bro is everything okay" = "doctor"
+++
# Something spilled on it

## What they're after

To save the computer. Seconds count, so ask nothing. **The first words out are "Unplug it and hold the power button down."** Everything else can wait until it's dark.

## Look first

Nothing on the screen. No reading from inside the machine shows where the liquid went, and every second spent looking is a second it's still powered. If they mention sparks, smoke, a bulge or a smell of burning, the answer changes: step away from it and don't touch the charger.

## Think

Liquid does most of its harm while electricity is running through it, so power off beats everything, including unsaved work. Losing a paragraph is a bad afternoon. Losing the board is a new computer.

The tempting answer is a checkup, because that's what a helper does. It's the wrong one. So is restarting to see if it still works, and so is a hair dryer, which pushes liquid further in.

`bro shut down` closes the windows politely and asks first. That's the right way on any other day. After a spill, holding the power button is faster.

Sugar matters. Water can dry. Coffee, juice and soda leave something behind, and a repair shop should clean it even if the computer seems fine.

## Do

1. **Power off, now.** Pull the charger. Hold the power button until the screen is dark and the lights are out. Use `bro shut down` only for a few drops that never reached the keys.
2. **Unplug everything else.** Drives, mouse, headphones.
3. **Tip it out.** Open it and stand it upside down like a tent, on a towel. Blot it. Don't shake it.
4. **Leave it off.** Two days at least. If the battery comes out easily, take it out. If not, a repair shop can, and sooner is better.
5. **If it starts again,** copy what matters first. `storage.home` shows which folders are big, and the brief for backing up has the rest. Then `bro is everything okay` runs the checkup.

Rice doesn't help. It's for dinner.

## Say

**Spoken:** Unplug it and hold the power button until it goes dark. Do that first, then come back to me on your phone.

**Written:** Unplug it now and hold the power button until the screen goes dark. Don't save anything first. Then stand it upside down, open, on a towel, and leave it off for two days. If it was coffee or juice, take it to a repair shop even if it wakes up.
