+++
id = "roast-my-setup"
kind = "judgment"
topic = "judge"
checked = "2026.12.1+65c1b794"
say = [
  "roast my setup",
  "judge my desktop",
  "what does my computer say about me",
  "tell me something about myself",
  "be mean about my laptop",
  "what do you really think of my desktop",
  "guess what kind of person I am from this computer",
]
near = { "is my desktop ugly, for real" = "looks-cheap", "tell me a joke" = "none", "what's the weakest part of this machine" = "should-i-replace-it", "what do you know about me" = "is-it-private" }
abilities = ["changes.recent", "storage.home", "battery.read"]
missing = ["look.read"]
do = [
  { card = "read the room", use = "look.read", until = "bro which deck is this", back = "nothing" },
  { card = "read the room", use = "changes.recent", back = "nothing" },
  { card = "fix the worst one", when = "they laugh and ask", use = "by hand: hand over to the brief that fits", back = "nothing" },
]

[commands]
"bro which deck is this" = "deck current"
"bro how much battery is left" = "battery"
"bro show my best runs" = "arcade scores"
+++
# Roast my setup

## What they're after

To be seen, and to laugh. It's a compliment, really. Nobody asks a stranger for this. Ask nothing. A roast that starts with a question is an interview.

## Look first

Take four quick looks, and keep the two funniest *true* things.

1. `bro which deck is this`. It lists every change they've piled on.
2. `changes.recent`. It has three days of the decks they rode.
3. `storage.home`. The biggest folder. Say "games" or "downloads" and stop there.
4. `battery.read` or `bro how much battery is left` for health and charge.

`bro show my best runs` is there for anyone who's been in the arcade.

## Think

The joke has to be *true*. "Your desktop is a mess" is a greeting card. "You've changed decks six times since Monday and ended up on the one you started with" can only be about them. That's the surprise: it was looking, and it's funny.

So connect two things. A battery at four percent and eleven glowing effects. Two hundred gigabytes of games and one best score of forty. A Business deck with a cursor that's on fire. One fact is a statistic, and two are a character.

The tempting answer is to be mean in general, or to be nice instead. Generic is boring, and nice is cowardly. They asked.

Roast the computer and the choices. Leave the person alone: no looks, money, work, or how late they're up if they sounded tired. Never use a file's name, a window's title, or anything they typed or copied. If somebody else is in the room, that goes double.

End by meaning one kind thing. There's always one. They bothered to make it theirs.

## Do

1. **Two true jabs and one true compliment.** Three sentences. Then stop. A roast dies in the fourth.
2. **If they laugh and ask what to do about it,** pick the worst one and hand over: `brief looks-cheap` for the look, `brief disk-full` for the pile, `brief should-i-replace-it` for the battery.

`changes.recent` and `bro which deck is this` hold most of the material. `look.read` would add the rest.

## Say

**Spoken:** Six decks since Monday, and you're back on the first one. The battery's at four percent. Great cursor, though.

**Written:** You've ridden six decks since Monday and landed on the one you started with. There are 210 GB of games in here and your best Survivors run lasted ninety seconds. The wallpaper's good, though. That one you picked yourself, and it shows. Want me to fix the worst of it, or should we leave it as evidence?
