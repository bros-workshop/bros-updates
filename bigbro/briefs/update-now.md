+++
id = "update-now"
kind = "judgment"
topic = "update"
checked = "2026.12.1+b67e9890"
say = [
  "should I update",
  "is it safe to update right now",
  "there's an update waiting",
  "is there a new version",
  "what's new in this version",
  "how do I update everything",
  "will an update break anything",
]
near = { "go back to the release before the update" = "put-it-back", "update one app" = "none", "it's been strange since the update" = "something-off", "turn on automatic updates" = "none" }
missing = ["update.status"]
do = [
  { card = "look", use = "update.status", until = "bro is there anything new", back = "nothing" },
  { card = "update", when = "they have the time and the power", use = "bro update everything", back = "bro undo the update" },
  { card = "later", when = "now is a bad time", use = "bro remind me in 180 minutes to update", back = "itself" },
]

[facts]
"saves a system snapshot first" = ["core/lingo.toml", "Both save a Snapper snapshot before installing."]
"keeps one earlier release" = ["core/lingo.toml", "the one previous release BrOS kept"]

[commands]
"bro is there anything new" = "update check"
"bro update everything" = "update"
"bro remind me in 180 minutes to update" = "remind me in 180 minutes to update"
"bro undo the update" = "update undo"
"bro do I need to restart" = "update finish"
"bro what's new" = "whats new"
+++
# Update now, or later?

## What they're after

Somebody to make the call. They've been burned by an update before, probably five minutes before something important. Ask: **Do you need this computer in the next hour?** That's the whole decision, nearly every time.

## Look first

1. `bro is there anything new` says whether one is waiting and what's in it.
2. The plug. An update shouldn't start on a low battery.
3. The connection. On a phone's hotspot, a big update can eat the month's data.
4. What's running. An export, a long copy or a call comes first.

## Think

Say **yes, now** when they're plugged in, on ordinary Wi-Fi, and have nothing due for an hour.

Say **tonight** when any of those is false. An update that waits until evening has never ruined a morning.

Say **soon, not someday** when they've been putting it off. Updates carry security fixes, and old ones pile up into bigger ones.

BrOS makes this easier to say yes to. It saves a system snapshot first and keeps one earlier release to return to. That covers the system. It doesn't copy their own files, and an update shouldn't touch those, but a person with one copy of their thesis should have two anyway.

The tempting answer is "always update right away". It's good advice for a computer and poor advice for somebody with a presentation at three.

## Do

1. **Read it.** `bro is there anything new`, and tell them the one change they'd care about. `update.status` would put that on a card.
2. **Do it.** `bro update everything`. Leave it plugged in with the lid open until it says it's finished. The offer says whether it ends with a Soft Reset or a full restart, and `bro do I need to restart` repeats it.
3. **Or put it off properly.** `bro remind me in 180 minutes to update`, with a time that suits them. "Later" without a time means never.
4. **If they don't like it,** `bro undo the update` returns to the release before. It keeps one, so decide before the next update comes.

`bro what's new` reads the notes for the release they're on.

## Say

**Spoken:** Do you need the computer in the next hour? If not, now's good.

**Written:** There's an update waiting, and you're presenting at three, so not now. Do it tonight, plugged in. I can remind you. It saves a snapshot before it starts, and if you don't like the new one, a single sentence takes you back.
