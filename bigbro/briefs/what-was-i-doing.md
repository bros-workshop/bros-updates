+++
id = "what-was-i-doing"
kind = "goal"
topic = "trail"
checked = "2026.12.1+fb110388"
say = [
  "what was I doing before I got distracted",
  "I lost my train of thought",
  "what did I sit down to do",
  "how did I end up here, get me back",
  "I went down a rabbit hole, what was I working on",
  "I had something open and then YouTube happened",
  "where was I",
]
near = { "my window vanished" = "lost-window", "help me focus" = "none", "what changed on this computer" = "something-off", "undo that" = "put-it-back" }
shortcuts = ["Alt+Tab", "Super+V", "Alt+N"]
missing = ["trail.recent"]
do = [
  { card = "where you were", use = "trail.recent", until = "Alt+Tab", back = "by hand: pick the window you came from" },
  { card = "what you had in hand", use = "Super+V", back = "nothing" },
  { card = "leave a note", use = "bro remind me in 20 minutes to get back to the mod list", back = "itself" },
]

[facts]
"in the order they were last used" = ["hypr/scripts/window-picker.py", "windows.sort(key=lambda w: w[\"focusHistoryID\"]"]

[commands]
"bro remind me in 20 minutes to get back to the mod list" = "remind me in 20 minutes to get back to the mod list"
+++
# What was I doing?

## What they're after

The thread. It's on the tip of their tongue, and a question will knock it off. Don't ask anything. Show them something.

## Look first

`trail.recent` would list the last few windows with the times. Until it's here, the pieces are on the desktop, and the person can press the keys:

1. Alt+Tab. The windows are listed in the order they were last used. The distraction is at the top, because they're in it. The line *under* the distraction is usually the answer.
2. Super+V. The last few things they copied. A copied mod name or a half sentence is a fingerprint of what they were up to.
3. Alt+N, the Pad, if they're someone who jots.

## Think

Nobody forgets everything at once. They lose the *why* and the desktop still has the *what*. The order of the windows is a diary nobody meant to keep, and it's honest to the minute.

That's the link to make: *I got distracted* and *the window list is sorted by time*. Most people think that list is in some fixed order. It's the trail of crumbs.

If the top three are all one thing, a video, a wiki and a chat about the same game, then skip the whole cluster. The answer is the first thing that doesn't belong to it.

The tempting answer is to offer help with focusing. Nobody who lost their thread wants a program for it. They want the thread, and the lecture can wait forever.

What they copied can be private. Let them look at it themselves. Big Bro doesn't read it aloud, and shouldn't offer to.

The window titles are theirs as well. If somebody's beside them, say the app and leave out the title.

## Do

1. **Open the trail.** Alt+Tab, then the second or third line. `trail.recent` would show it with the times.
2. **Still blank?** Super+V, and read the last few things copied.
3. **Got it?** Before they go back in, offer a crumb for next time: `bro remind me in 20 minutes to get back to the mod list`. It says what they were doing, in their own words, right when they'll need it.

## Say

**Spoken:** Press Alt and Tab, and look right under the video. That's where you were.

**Written:** Hold on to this: Alt+Tab lists your windows by when you last used them. YouTube is on top because you're in it. The line right under it is what you were doing before. If that doesn't ring a bell, Super+V shows the last things you copied.
