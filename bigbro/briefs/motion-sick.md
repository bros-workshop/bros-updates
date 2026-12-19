+++
id = "motion-sick"
kind = "troubleshooting"
topic = "motion"
checked = "2026.12.1+b67e9890"
say = [
  "the animations are making me dizzy",
  "all this movement makes me feel sick",
  "stop everything from moving",
  "I get motion sickness from this",
  "it's too flashy for me",
  "the flashing gives me a headache",
  "can you make it calmer",
]
near = { "my eyes are sore in the evening" = "easier-at-night", "the animations stutter" = "slow", "I need quiet to work" = "none", "turn off the wobble" = "none" }
shortcuts = ["Super+Ctrl+Alt+B"]
missing = ["motion.calm"]
do = [
  { card = "stop it now", use = "bro make it stop", back = "bro i am good now" },
  { card = "calmer for good", use = "motion.calm", until = "bro calm animations", back = "bro golden animations" },
  { card = "calmer for good", use = "bro no wobble", back = "bro wobble on" },
  { card = "calmer for good", use = "bro no motion blur", back = "bro motion blur on" },
  { card = "calmer for good", use = "bro still cursor", back = "bro let the cursor dance" },
  { card = "calmer for good", use = "bro turn off the mouse effect", back = "bro mouse effect from the deck" },
  { card = "a quiet look", when = "they'd rather change one thing than five", use = "bro switch to the business deck", back = "by hand: ride the old deck again" },
]

[commands]
"bro which deck is this" = "deck current"
"bro make it stop" = "bail"
"bro i am good now" = "unbail"
"bro calm animations" = "deck set animations.preset calm"
"bro no wobble" = "deck set window.wobble false"
"bro no motion blur" = "deck set window.motion_blur false"
"bro still cursor" = "style set cursor.animation still"
"bro turn off the mouse effect" = "mouse set effect none"
"bro switch to the business deck" = "deck ride business"
"bro golden animations" = "deck set animations.preset golden"
"bro wobble on" = "deck set window.wobble true"
"bro motion blur on" = "deck set window.motion_blur true"
"bro let the cursor dance" = "style set cursor.animation full"
"bro mouse effect from the deck" = "mouse set effect default"
+++
# Too much movement

## What they're after

To feel all right. This is a body, not a taste, so treat it like stepping on a foot: stop first, talk after. Don't ask which effect it is. **Stop everything, then ask what they'd like back.**

## Look first

Nothing, until the motion has stopped. Then `bro which deck is this`, so the way back to their old look is known before anything else changes.

## Think

BrOS is proud of its movement, and that's no reason to defend it. Some people get dizzy from sliding windows, some from a trailing cursor, and for a few a flash is dangerous.

Bail is the fast answer, because it turns the effects off together. It's an emergency brake, though, and it's dull to live with. What they want next is a desktop that's still good-looking and stays put.

The big offenders come first: windows that slide and wobble, then blur, then anything that follows the pointer. Colors and shadows rarely make anyone ill, so leave them alone.

The tempting answer is to lower one setting and see. That makes them test their own nausea, five times.

If they mention seizures, or migraine from flashing, leave everything off and bring things back only if they ask. A doctor outranks a desktop.

## Do

1. **Now.** `bro make it stop`, or Super+Ctrl+Alt+B. `bro i am good now` brings the effects back.
2. **For good,** offered as one card before the effects return. `bro calm animations`, `bro no wobble`, `bro no motion blur`, `bro still cursor` and `bro turn off the mouse effect`. `motion.calm` would do all five with one way back.
3. **Or change the deck.** `bro switch to the business deck` has calm animations, a still cursor, no wobble and no glow, all tuned to sit together.

To undo the calm, `bro golden animations`, `bro wobble on`, `bro motion blur on`, `bro let the cursor dance` and `bro mouse effect from the deck`.

Videos, games and websites move as they please. Many have their own setting called "reduce motion".

## Say

**Spoken:** The effects are off. Take a minute. They stay off until you say so.

**Written:** I've stopped the effects. When you're ready, I can keep the desktop calm for good: shorter, gentler animations, no wobble, no blur and a still cursor. It'll still look nice. If you miss any of it, each piece comes back by itself.
