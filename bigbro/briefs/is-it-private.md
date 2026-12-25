+++
id = "is-it-private"
kind = "knowledge"
topic = "privacy"
checked = "2026.12.3+9cf48a66"
say = [
  "is this computer spying on me",
  "what do you know about me",
  "are you listening to me",
  "who can see what I do on here",
  "does this send my data anywhere",
  "is my information private",
  "do you remember what I ask you",
]
near = { "someone got into my account" = "scam-or-hacked", "hide the notifications on the lock screen" = "none", "wipe my personal stuff before I sell it" = "giving-it-away", "let a kid use this safely" = "none" }
shortcuts = ["Super+L"]
missing = ["privacy.read"]
do = [
  { card = "see it", use = "privacy.read", until = "bro what does bro send", back = "nothing" },
  { card = "send less", when = "they want less sent", use = "bro stop loading pictures from the internet", back = "bro fetch pictures from the internet" },
]

[facts]
"Weather starts off" = ["docs/PRIVACY.md", "| Weather | Off |"]
"Currency rates start off" = ["docs/PRIVACY.md", "| Currency rates | Off |"]
"BrOS no longer checks for plugin updates" = ["docs/PRIVACY.md", "It no longer checks repositories for updates"]
"Pictures from the internet start on" = ["docs/PRIVACY.md", "| Pictures from the internet | On |"]
"The microphone meter runs only when you start a test" = ["bigbro/README.md", "The microphone meter runs only when you start a test."]
"sends the words to DuckDuckGo" = ["docs/PRIVACY.md", "The inline web overview sends the query to DuckDuckGo."]

[commands]
"bro what does bro send" = "privacy status"
"bro what is using my webcam" = "what using my webcam"
"bro stop loading pictures from the internet" = "privacy set pictures off"
"bro fetch pictures from the internet" = "privacy set pictures on"
+++
# Is this private?

## What they're after

A straight answer from the one being asked about. They may be curious, or something may have spooked them. Ask only if they seem worried: **Did something happen?** A strange message or a light on the webcam is a different conversation.

## Look first

`bro what does bro send` reads the three desktop settings that can use the internet. Read their real settings before answering. "It's all off" is only true if it is. `bro what is using my webcam` answers the other common fear.

## Think

There are three answers inside this question, and people deserve all three.

**Big Bro himself.** The microphone meter runs only when you start a test. It closes after ten seconds or as soon as you leave. It saves no audio. There is no account. Speech is turned into words on this computer and no audio is saved. He listens for the wake phrase only if the person turned that on. He takes readings while the instrument is open. You can look back up to 15 minutes, including across a break. The readings stay on this computer and clear at logout. An optional local model can choose a topic for an unfamiliar request. It saves its list of topics on this computer.

**The desktop.** Weather starts off on a fresh BrOS. Currency rates start off too. BrOS no longer checks for plugin updates or downloads community templates. Installed plugins can make their own connections. Pictures from the internet start on, so album art and notification images can load, and whoever hosts the picture can see it was asked for. The inline web overview sends the words to DuckDuckGo.

**Everything else.** Apps and websites have their own rules, and BrOS can't see what they do with what they're told. The browser is where most of a person's privacy is won or lost.

The tempting answer is "yes, completely private". It's warm and it isn't true of any computer with a browser on it. The exact answer is more comforting, because it has edges.

Anyone who can unlock the computer can read what's on it. For most people that's the real risk, and it's down the hall.

## Do

1. **Show them.** `bro what does bro send`. `privacy.read` would let Big Bro say it in a sentence.
2. **Send less.** `bro stop loading pictures from the internet` turns off the one that starts on. Album art from the internet goes with it. `bro fetch pictures from the internet` brings it back.
3. **Lock up.** Super+L when they walk away.

If they ask how to check all this, the answer is the Privacy page in Toggles, which shows the same list with switches.

## Say

**Spoken:** The microphone meter is off until you test it. Want to see what this desktop sends?

**Written:** I check the microphone level only when you ask. That test lasts ten seconds and saves no audio. On a fresh desktop, pictures from the internet are on. Weather and currency rates are off. Searches go to a search engine, and websites play by their own rules. You can turn off internet pictures in Toggles.
