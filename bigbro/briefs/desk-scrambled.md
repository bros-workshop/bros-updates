+++
id = "desk-scrambled"
kind = "troubleshooting"
topic = "desk"
checked = "2026.12.5+d9dd76e7"
say = [
  "when I dock I have to drag all my windows back",
  "my monitors forget where everything goes",
  "workspaces land on the wrong screen when I plug in",
  "why is Discord on the laptop screen every morning",
  "it used to remember my desk and now it doesn't",
  "I plug into the dock and everything is scrambled",
  "the sound goes to the wrong speakers when I sit down at my desk",
  "my desk setup stopped working",
]
near = { "my second monitor isn't showing anything" = "screen-not-found", "where did my window go" = "lost-window", "audio disappeared when I docked" = "sound-jumped", "move this window to the other screen" = "none" }
abilities = ["desk.status", "desk.choices", "desk.remember", "desk.enabled", "desk.restore"]
do = [
  { card = "teach it the desk", when = "nothing is saved for this desk", use = "desk.remember", back = "desk.restore" },
  { card = "teach it the desk", when = "the saved setup is switched off", use = "desk.enabled", back = "desk.restore" },
  { card = "teach it the desk", when = "it's a different set of screens than the one they saved", use = "by hand: plug in the same screens, each in the port it was in", back = "nothing" },
]

[facts]
"tells screens apart by their ports" = ["bigbro/words.py", "I tell these screens apart by their ports. Keep each in the same port."]
"puts back the parts they haven't changed" = ["bigbro/words.py", "When you unplug, I’ll put back the parts you haven’t changed."]
"Not connected" = ["bigbro/words.py", "DESK_MISSING = \"Not connected\""]
"nothing is saved for this desk" = ["bigbro/words.py", "I don’t have a setup saved for this desk."]

[commands]
"bro remember this desk setup" = "bigbro desk"
+++
# The desk is scrambled every morning

## What they're after

To sit down, plug in one cable and have everything where it belongs. Right now they drag six windows across two monitors before the coffee is done. Ask: **Did it ever land right by itself?**

## Look first

`desk.status` holds the screens connected right now against what BrOS saved. It comes back one of four ways:

1. **Nothing is saved, and they never asked.**
2. **A setup is saved, and it's off.**
3. **A setup is saved and on,** and one row is wrong: a workspace that's closed, or Sound reading Not connected.
4. **He says nothing is saved for this desk, and they're sure they saved one.**

## Think

Most people in the first case don't know there's anything to ask for. They've done it by hand for months and think that's what a dock is like.

The fourth case is the interesting one, and it's why "it used to work" is such a good clue. To BrOS a desk is the exact set of screens plugged in. One monitor fewer, a borrowed one more, and it's a different desk with nothing saved. Some monitors don't say who they are, and then BrOS tells screens apart by their ports, so a cable in another socket makes a different desk too.

So the link is: *it landed right last week* and *today's screens aren't last week's set*. Each screen is fine. The setup is waiting for a desk that isn't here.

The third case is smaller. Sound reading Not connected means the speakers they saved were off or unplugged when the dock went in.

The tempting answer is to keep dragging. It costs a minute a day for as long as they own the dock. The worse one is blaming last week's update and going back a version, which fixes nothing, because nothing in BrOS moved.

## Do

1. **Never asked.** Have them arrange it once, the way they like: workspaces on the right screens, sound on the right speakers. `desk.choices` shows what can be remembered and `desk.remember` saves their picks. From a terminal it's `bro remember this desk setup`.
2. **Saved and off.** `desk.enabled` turns it on for the next time they dock.
3. **A different set of screens.** Plug in the same screens, each in the port it was in, and the old setup is back. Or save this arrangement as well with `desk.remember`. Each desk keeps its own, so home and the office can both be right.
4. **Sound not connected.** Switch the speakers on, then dock.
5. **Changed their mind.** `desk.restore` returns the setup they had before the last change.

Tell them the other half, because nobody expects it: when they unplug, BrOS puts back the parts they haven't changed. The laptop is a laptop again on the train.

## Say

**Spoken:** You saved this desk with two monitors, and today there's one. To me that's a different desk. Want this one remembered too?

**Written:** Your setup is still saved. It belongs to the desk with both monitors, and right now only the wide one is plugged in, so I'm treating this as a desk I haven't met. Plug the second one back in and everything lands where it used to. Or arrange this one the way you like and I'll remember both.
