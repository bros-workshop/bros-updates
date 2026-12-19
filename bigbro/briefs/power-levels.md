+++
id = "power-levels"
kind = "knowledge"
topic = "power"
checked = "2026.12.1+b67e9890"
say = [
  "what are the power levels",
  "what's the difference between Chill and Full Send",
  "what does Locked In do",
  "why am I in Chill",
  "why did the effects change when I unplugged",
  "which power level should I use",
  "what is Full Send",
  "explain the power modes",
  "which mode is best for gaming",
]
near = { "make the battery last longer" = "make-battery-last", "my game stutters" = "slow", "I'm locked out" = "none", "turn the volume level up" = "none", "everything looks plain" = "something-off" }
abilities = ["power.level", "power.options", "power.set", "power.restore"]
missing = []
do = [
  { card = "explain", use = "power.level", back = "nothing" },
  { card = "explain", use = "power.options", back = "nothing" },
  { card = "hold one", when = "they want one for a while", use = "power.set", back = "power.restore" },
  { card = "explain", use = "bro why this level", back = "nothing" },
  { card = "pin one", when = "they want less", use = "bro chill", back = "bro let it decide" },
  { card = "pin one", when = "they want everything", use = "bro full send", back = "bro let it decide" },
  { card = "pin one", when = "they want the game to have it all", use = "bro lock in", back = "bro let it decide" },
  { card = "let go", when = "they forgot a pin", use = "bro let it decide", back = "nothing" },
  { card = "let go", when = "plain windows and no game", use = "bro bring the effects back", back = "by hand: press the panic key again" },
]

[facts]
"a running game wins over the battery" = ["send/lib/send/levels.py", "2. a game is running"]
"It beats all three levels" = ["send/README.md", "Bail beats everything"]

[commands]
"bro why this level" = "send why"
"bro chill" = "send chill"
"bro full send" = "send full-send"
"bro lock in" = "send locked-in"
"bro let it decide" = "send auto"
"bro bring the effects back" = "unbail"
+++
# The three power levels

## What they're after

Either they saw a word they didn't know, or the desktop changed and nobody told them why. The second is a small worry, so answer it first. If it isn't clear which, ask: **Did something change, or are you just curious?**

## Look first

`power.level` reads the current choice, why BrOS made it and whether a timer is running. `bro why this level` prints the inputs for the same decision.

## Think

BrOS picks the level. That's the part people miss.

- **Full Send** is for the charger. Everything the deck has, at full quality.
- **Chill** is for battery. The same look with some blur and animation trimmed. Most people never notice it.
- **Locked In** is for games. It drops the effects so the game gets the graphics. The screen also stays on by itself, since nobody wants a screensaver in a boss fight.

When more than one could apply, a running game wins over the battery.

The tempting answer to "which should I use?" is to recommend one. The right answer is none of them. A pinned level stays pinned, so Full Send chosen on Monday is still running on the train on Friday. Pin one for a reason, then hand it back.

Another mix-up: Chill is a gentle saving. It isn't what makes a battery last all day. For that, see `brief make-battery-last`.

And if every effect is gone with no game running, it's probably Bail, the panic switch. It beats all three levels until someone turns it off.

## Do

- Use `power.level` for today’s reason and `power.options` for the three choices. `bro why this level` gives the details.
- For a single hour, `power.set` asks Send to keep the level for that hour. `power.restore` ends it early and brings back their earlier rule. A manual choice wins over the timer.
- **"It changed by itself":** check the current inputs and when the level changed. A charger reading alone cannot tell you when they plugged in.
- **They want one anyway:** `bro chill`, `bro full send` or `bro lock in`. Tell them it stays until `bro let it decide`.
- For a pin they forgot, `bro let it decide` hands control back to BrOS.
- **Plain windows and no game:** `bro bring the effects back` turns off Bail.

Remind them about the screen if they pin Locked In without a game. It stops the automatic lock too, and a desk in an office shouldn't be left like that.

## Say

**Spoken:** You're on battery and Chill is active.

**Written:** Chill is on because you’re running on battery. You can pick another level for an hour, or keep it until you change it.
