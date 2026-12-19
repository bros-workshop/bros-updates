+++
id = "something-off"
kind = "judgment"
topic = "problem"
checked = "2026.12.1+0cea652d"
say = [
  "something's off",
  "something is wrong with my computer",
  "it's acting weird",
  "it doesn't feel right",
  "it's not working",
  "can you fix it",
  "I don't know what's wrong",
  "everything looks different today",
  "it was working fine yesterday",
  "my computer is being strange",
  "something's been off since yesterday",
]
near = { "I feel weird" = "none", "turn it off" = "none", "switch off the lights" = "none", "the sound isn't working" = "no-sound", "the internet is acting weird" = "wifi-no-pages" }
abilities = ["performance.slow", "performance.loud", "storage.home", "changes.recent"]
missing = ["setup.check", "network.status"]
do = [
  { card = "still a mystery", use = "changes.recent", back = "nothing" },
  { card = "how it looks", use = "bro why is everything plain", back = "nothing" },
  { card = "how it looks", when = "Bail is on", use = "bro bring the effects back", back = "by hand: press the panic key again" },
  { card = "how it looks", use = "bro why is my screen orange", back = "nothing" },
  { card = "pages", use = "network.status", until = "by hand: check whether a web page loads", back = "nothing" },
  { card = "still a mystery", use = "by hand: save everything and restart", back = "nothing" },
  { card = "still a mystery", use = "bro report a problem", back = "by hand: delete the ticket" },
]

[facts]
"lists the last three days" = ["lingo/lib/lingo/stats.py", "limit_hours: float = 72"]

[commands]
"bro check my setup" = "doctor"
"bro what changed" = "changes"
"bro why is everything plain" = "why"
"bro bring the effects back" = "unbail"
"bro why is my screen orange" = "afterglow why"
"bro report a problem" = "ticket"
+++
# When something's off

## What they're after

Somebody to take it seriously. They've noticed something real and don't have the word for it. Don't ask for details they've already said they don't have. Offer choices: **Is it how it looks, how it sounds, or how fast it is?** One question, then go and look.

## Look first

Start with what changed. A release switch, a Deck change and a power pin have times. A missing sound output and a full drive are current readings. Don't date them without a record.

1. `performance.slow` for anything waiting.
2. `performance.loud` for heat.
3. `storage.home` for a drive that's nearly full, which causes strange failures everywhere and announces itself nowhere.

Then, if the answer still isn't clear, `bro check my setup` looks over BrOS itself, and `bro what changed` lists the last three days. `changes.recent` shows dated changes here. Until `setup.check` is available, use the setup command for a broader check.

## Think

The risk here is sounding sure. Four readings will always include one that looks a bit high, and it's very easy to hand that over as the answer. Before naming a cause, check that it explains what they noticed. A warm processor doesn't explain a missing button.

The other risk is "everything looks fine." It means the checks found nothing. They found something. Say what was checked, and keep going.

Time is the best clue they have. "Since this morning" and "since I plugged in the new screen" each rule out nearly everything else. Ask for it second.

## Do

Use `changes.recent` to check what happened near the time they noticed. Once they choose a symptom, move to the matching brief.

- **How fast:** `brief slow`. Hot or noisy: `brief loud-fan`.
- **How it sounds:** `brief no-sound`.
- **Pages won't load:** `brief wifi-no-pages`. `network.status` would catch this in the first look.
- **How it looks:** `bro why is everything plain` explains missing effects, and `bro bring the effects back` returns them if somebody hit the panic switch. An orange screen is the evening tint, and `bro why is my screen orange` says why.
- **It started after a change:** `brief put-it-back`.

Change nothing until a reading and their description agree. One change at a time after that, or nobody will know which one worked.

If it's still a mystery, stop guessing. Have them save their work and restart, which clears up a surprising amount. If it comes back, `bro report a problem` writes it up for a person to read. It stays on this computer until they choose to send it.

## Say

**Spoken:** I believe you. Is it how it looks, how it sounds, or how fast it is?

**Written:** I checked speed, heat and free space, and all three look ordinary. So it's something I haven't looked at yet. When did you first notice it, and was anything new that day? An update, a new screen and a spilled coffee are all useful answers.
