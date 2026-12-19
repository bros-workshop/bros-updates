+++
id = "loud-fan"
kind = "troubleshooting"
topic = "fan"
checked = "2026.12.1+44f60450"
say = [
  "the fan is loud",
  "why is the fan running so hard",
  "my laptop is hot",
  "it's burning up",
  "it sounds like it's going to take off",
  "why is it making so much noise",
  "the computer is overheating",
  "it sounds like a jet engine",
  "the fan never stops spinning",
  "what's that whirring noise",
  "my fan's screaming and I'm not doing anything",
]
near = { "there's no noise from the speakers" = "no-sound", "the music is too loud" = "none", "hot corners" = "none", "fan art" = "none" }
abilities = ["performance.loud", "performance.slow", "readings.history", "power.level", "power.set", "power.restore"]
missing = []
do = [
  { card = "now", use = "by hand: put it on a hard, flat surface", back = "nothing" },
  { card = "now", use = "by hand: pause or finish the busy app", back = "by hand: start it again" },
  { card = "now", when = "the busy app is stuck", use = "bro close firefox", back = "never" },
  { card = "after", use = "performance.loud", back = "nothing" },
  { card = "if it keeps happening", use = "bro chill when it is hot", back = "bro ignore the heat" },
  { card = "if it keeps happening", when = "they want one quiet hour", use = "power.level", back = "nothing" },
  { card = "if it keeps happening", when = "they choose Chill for an hour", use = "power.set", back = "power.restore" },
  { card = "if it keeps happening", use = "readings.history", back = "nothing" },
]

[labels]
"Check again" = "bigbro/words.py"

[facts]
"when the machine stays very hot" = ["send/lib/send/config.py", "\"hot_c\": 90.0"]

[commands]
"bro what is draining my battery" = "hogs"
"bro close firefox" = "kill firefox"
"bro chill when it is hot" = "send thermal on"
"bro ignore the heat" = "send thermal off"
"bro why is the fan loud" = "heat"
+++
# Quiet a loud fan

## What they're after

Quiet, and a reason for the noise. A fan speed alone cannot tell us whether the cooling is working well. Ask: **Did it just start, or has it been like this for a while?** A few minutes points to an app. Weeks point to dust.

## Look first

1. `performance.loud` reads the fastest fan, the processor's temperature and what's busy. Some computers don't share their fan speed, and Big Bro says so. The temperature still tells most of the story.
2. `performance.slow`, if it's dragging as well. Heat and waiting often share a cause.
3. Where is it sitting? A blanket blocks the vents on most laptops. This costs nothing to check and Big Bro can't see it.

## Think

Work makes heat, and heat makes noise. So the fan is the last link in the chain, and the first link is usually an app doing something. Find the work. Say when the first busy reading was, and stop at any gap. That tells us how long we've seen the work, not when it started.

The tempting answer is to slow the fan. BrOS has no fan control, and that's just as well, since a quieter fan on a hot machine is a worse machine. Let the fan do its job and take some of the job away.

The other tempting answer is Chill. It trims effects while things move, and does very little for a machine that's busy with something else. It helps when a hot machine is also drawing a lot on the screen.

Hot with nothing busy is the reading that deserves attention. That points to vents, dust or a warm room.

## Do

1. **Give it air.** Hard, flat surface, vents clear. Wait two minutes.
2. **Name the busy app.** The reading shows it, and `bro what is draining my battery` lists the rest. If it's an update, an export or a game, it'll finish or they can pause it. If it's a browser tab nobody is watching, close the tab.
3. **If an app is stuck,** `bro close firefox`, with its own name, asks first. Unsaved work goes with it.
4. Choose **Check again** after a minute, which runs `performance.loud` once more. Metal cools slowly, so the fan stays up for a while after the work stops.
5. **If it happens often,** `bro chill when it is hot` lets BrOS ease off when the machine stays very hot. `bro ignore the heat` turns that off again. For a single hour, check `power.level` and offer Chill through `power.set`. They can end it early with `power.restore`.

`bro why is the fan loud` prints the same readings for a closer look.

If it's hot while idle, or it shuts itself off, save their work and have the vents cleaned. That's a job for a person with a screwdriver. `readings.history` can show whether a CPU peak was caught while Big Bro was open. The short history doesn’t record temperatures or fan speeds.

## Say

**Spoken:** Your video export is still running.

**Written:** The processor is at 84 degrees and your video export is doing most of the work. The fan will settle a few minutes after it finishes. If you'd like quiet sooner, pause the export and put the laptop on a table.
