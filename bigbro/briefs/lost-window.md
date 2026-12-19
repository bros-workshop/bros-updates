+++
id = "lost-window"
kind = "troubleshooting"
topic = "window"
checked = "2026.12.1+bb9cbf6e"
say = [
  "where did my window go",
  "my window disappeared",
  "I can't find the thing I had open",
  "everything vanished from my screen",
  "all my windows are gone",
  "my game disappeared when I clicked away",
  "how do I switch between my open windows",
]
near = { "the second monitor is black" = "screen-not-found", "the window isn't responding" = "slow", "I lost my document" = "deleted-something", "close this window" = "none", "the game never showed up" = "game-wont-start" }
abilities = ["windows.find", "windows.focus", "windows.recover", "playback.list"]
shortcuts = ["Super+D", "Super+Tab", "Alt+Tab", "Super+Ctrl+Right", "Super+Ctrl+Left", "Super+F"]
missing = []
do = [
  { card = "find it", use = "windows.find", back = "nothing" },
  { card = "go to it", when = "they picked a window", use = "windows.focus", back = "Super+Tab" },
  { card = "bring it here", when = "the screen is gone", use = "windows.recover", back = "by hand: reconnect the screen and move the window back" },
  { card = "find it", when = "the pictures help more than the names", use = "Alt+Tab", back = "by hand: press Esc" },
  { card = "find it", when = "only the wallpaper is showing", use = "Super+D", back = "Super+D" },
  { card = "find it", when = "it's on the next workspace", use = "Super+Ctrl+Right", back = "Super+Ctrl+Left" },
  { card = "fill the screen", when = "one window is covering the rest", use = "Super+F", back = "Super+F" },
]

[facts]
"a workspace of their own, called gaming" = ["hypr/config/windowrules.lua", "local gamingWorkspace = \"name:gaming\""]
"Three fingers sideways" = ["hypr/config/inputs.lua", "hl.gesture({ fingers = 3, direction = \"horizontal\", action = \"workspace\" })"]
"three fingers up" = ["hypr/config/inputs.lua", "hl.gesture({ fingers = 3, direction = \"up\",         action = \"close\" })"]
+++
# Find a lost window

## What they're after

They were in the middle of something and the window disappeared. Find the open app before suggesting a second copy. If several windows fit, ask **Which window?** Show the app and workspace of each one.

## Look first

1. `windows.find` checks each open window, where it is, and which screens are connected. Prefer the app name the person gave. For a browser, include each open browser.
2. Did everything go, or one window? That splits the list below in half.
3. For a game or a video, `playback.list` can confirm that the app is still making sound. An audio stream alone doesn't establish that a window is open.

## Think

Games BrOS recognizes get a workspace of their own, called gaming, so one click on another window can send a whole game out of sight, still running.

For everything else there are four ways it happens, most likely first:

1. **They changed workspace.** Three fingers sideways on the touchpad does it, and it's easy to do by accident. Everything appears to go at once.
2. **They showed the wallpaper.** Super+D does that, and it looks like a clean sweep.
3. **Another window is fullscreen** and covering it.
4. **It closed.** A flick with three fingers up closes the window under them. Apps that keep drafts will have it when they're opened again.

If everything vanished together, it's one of the first two. If one window vanished, it's the last two.

The tempting answer is to open the app again. Sometimes that shows the old window. Sometimes it makes a second, empty one, and now they're sure the work is gone.

## Do

1. Show the matches from `windows.find`. Use `windows.focus` to go to the chosen window. For a disconnected screen, `windows.recover` offers to bring just that window here. Super+Tab switches back. Alt+Tab shows pictures when names alone are little help.
2. **Only wallpaper?** Press Super+D once more and the windows come back.
3. **Walk over.** Super+Ctrl+Right goes to the next workspace and Super+Ctrl+Left goes back.
4. **Something covering everything?** Super+F takes it out of fullscreen, and back in.

If it closed, reopen the app and look for its own history or drafts. A browser keeps closed tabs in its History menu.

## Say

**Spoken:** Firefox is on workspace two.

**Written:** Firefox is on workspace 2. Pick its window to go there. Press Super+Tab to return to this window.
