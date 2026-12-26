+++
id = "wakes-by-himself"
kind = "troubleshooting"
topic = "interrupts"
checked = "2026.12.5+d9dd76e7"
say = [
  "Big Bro keeps waking up when nobody called him",
  "he keeps popping up when I talk on Discord",
  "why does Big Bro interrupt my stream",
  "he thinks I'm talking to him when I say bruh",
  "the crystal keeps lighting up by itself",
  "Big Bro wakes up during videos and streams",
  "stop answering when I'm talking to my friends",
  "he hears his wake phrase in everything I say",
]
near = { "are you listening to me" = "is-it-private", "does this thing listen to me" = "is-it-private", "my friends say my mic is bad" = "video-call" }
abilities = ["playback.list"]
shortcuts = ["Super+B"]
do = [
  { card = "a phrase of their own", use = "bro set wake phrase to Hey Computer", back = "bro reset wake phrase" },
  { card = "quiet for tonight", when = "they'd rather not choose now", use = "bro turn off Hey Bro", back = "bro turn on Hey Bro" },
  { card = "quiet for tonight", when = "it was the speakers", use = "by hand: put headphones on", back = "nothing" },
]

[facts]
"hey bruh" = ["bigbro/WAKE-PHRASE.md", "\"hey brother\", \"hey, broke\", \"hey Brody\", \"hey bruh\", and \"BrOS\" inside requests"]
"98 times in 100" = ["bigbro/WAKE-PHRASE.md", "| Hey Computer | 2 | 5 | 98% | 0 |"]
"at least two syllables" = ["bigbro/WAKE-PHRASE.md", "**At least two syllables.**"]
"at most five words" = ["bigbro/WAKE-PHRASE.md", "**At most five words, eight syllables and 40 characters.**"]
"works right away" = ["core/whats-new/releases/2026.12.4.txt", "It works right away."]

[commands]
"bro what is my wake phrase" = "bigbro get wake_phrase"
"bro set wake phrase to Hey Computer" = "bigbro set wake_phrase 'Hey Computer'"
"bro reset wake phrase" = "bigbro unset wake_phrase"
"bro turn off Hey Bro" = "bigbro set hey_bro off"
"bro turn on Hey Bro" = "bigbro set hey_bro on"
+++
# Big Bro keeps butting in

## What they're after

To talk to their friends without him turning to look. Ask: **What were you saying when he woke?** Half the time the answer has the word in it.

## Look first

1. `bro what is my wake phrase`. Is it still Hey Bro?
2. `playback.list`. Is a voice chat open, or a video? That tells you who was talking: them, or the speakers.

Three results, three answers. Still Hey Bro, and they're in a call: it was their own mouth. Still Hey Bro, and a video is playing out loud: somebody on screen said it and the microphone heard the speakers. A phrase of their own already: look at how short it is.

## Think

He listens for a sound, and the sound he ships with has neighbors. In testing, Hey Bro also woke him for "hey brother", "hey bruh", "hey, broke" and the word BrOS. Somebody who plays with friends says one of those every few minutes, to people who aren't him.

So the link is: *they're on voice with friends* and *the phrase is one breath from "bruh"*. The microphone is fine and so are his ears.

The tempting answer is to switch listening off. It works, and it throws hands-free away for good, because nobody remembers to turn it back on. The other one is turning the microphone down, which makes them quiet in the call and barely changes what he hears.

The better answer is something most people don't know he can do: he'll answer to a phrase they pick. One unusual word is enough. In the same test Hey Computer was heard 98 times in 100 and never woke him by mistake.

He has taste about it. A phrase needs at least two syllables and at most five words, and it can't be made only of words people say all day. If they pick a bad one he says why and suggests a better one.

## Do

1. **A phrase of their own.** `bro set wake phrase to Hey Computer`, or their own words. It works right away. `bro reset wake phrase` goes back to Hey Bro.
2. **Quiet for tonight.** `bro turn off Hey Bro` stops the listening, and Super+B still opens him. `bro turn on Hey Bro` brings it back.
3. **It was the speakers.** Headphones on, and nothing else has to change. A new phrase fixes this one as well.

## Say

**Spoken:** You said "hey bruh", and that's one breath from my wake phrase. Want to give me a different one?

**Written:** My wake phrase is still Hey Bro, and you've been in voice chat all evening with people you call bro. In testing it also woke me for "hey brother" and "hey bruh". Pick any phrase with one unusual word in it. Hey Computer was heard 98 times in 100 and never by mistake. Say the word and that's what I'll answer to.
