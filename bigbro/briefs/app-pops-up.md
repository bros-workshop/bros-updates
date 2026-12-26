+++
id = "app-pops-up"
kind = "troubleshooting"
topic = "hotkey"
checked = "2026.12.5+d9dd76e7"
say = [
  "Files keeps opening on top of my game",
  "a calculator pops up every time I crouch",
  "random apps launch while I'm playing",
  "push to talk keeps launching my browser",
  "extrude in Blender opens the file manager instead",
  "something keeps launching apps by itself",
  "my Blender shortcuts are broken since the update",
  "Alt and a letter does the wrong thing now",
]
near = { "someone is controlling my computer" = "scam-or-hacked", "my keyboard is typing the wrong letters" = "typing-wrong", "where did my window go" = "lost-window", "what are the shortcuts" = "none", "open Files" = "none", "this app can't open files on my other drive" = "app-cant-see-files" }
abilities = ["windows.find"]
shortcuts = ["Alt+E", "Alt+C", "Alt+I", "Alt+N", "Alt+W", "Super+/"]
do = [
  { card = "move one key", use = "Super+/", back = "by hand: open the list again and restore that shortcut" },
  { card = "or the whole map", when = "they miss the old keys in general", use = "bro use my old shortcuts", back = "bro use the new shortcuts" },
]

[facts]
"may take over shortcuts inside other apps" = ["core/whats-new/releases/2026.12.3.txt", "Alt+E and Alt+C may take over shortcuts inside other apps."]
"change, turn off or restore any of them" = ["hypr/scripts/shortcuts.py", "lets you change, turn off or restore any of them"]
"take effect immediately" = ["hypr/scripts/shortcuts.py", "effect immediately"]

[commands]
"bro what happened to my shortcuts" = "shortcuts"
"bro use my old shortcuts" = "shortcuts old"
"bro use the new shortcuts" = "shortcuts new"
+++
# An app keeps popping up by itself

## What they're after

To play, or to work, without a window jumping in front. It feels haunted, and some people start thinking about viruses. Ask: **Which app is it, every time?** The answer names the key.

## Look first

1. `windows.find`, for the app that popped up. If it's always the same one, and it's Files, the calculator, the browser, the Pad or WordCraft, you're nearly done.
2. Ask what their left hand was doing. Push to talk, walk, free look and a dozen Blender moves all live on Alt.
3. `bro what happened to my shortcuts` says which shortcut map they're on and what moved.

## Think

BrOS opens five apps with Alt and the app's first letter: Alt+E for Files, Alt+C for the calculator, Alt+I for the browser, Alt+N for the Pad, Alt+W for WordCraft. The desktop hears a key before any app does. So when a game or a program uses the same pair, it never gets the key and BrOS opens the app. Those keys may take over shortcuts inside other apps, and the release that brought them said so in one line nobody read.

So the link is: *they hold Alt in there* and *the same app appears each time*. Push to talk on Alt, then E to pick something up: Files. Alt to walk, then C to crouch: a calculator in the middle of a firefight.

The other half is quieter. Blender keeps its extrude menu on the same pair, so the menu never shows and Files does. Blender isn't broken.

The tempting answer is a virus scan, or reinstalling the game, or resetting the app's whole keymap. Each takes an evening and changes nothing, because the key never reached the app.

If the app that appears is something else, or a different one each time, it isn't this. Look at what's plugged in. A stuck key or a tired controller can press things too.

## Do

1. **Move the one key.** Press Super+/ to open the shortcut list. Find the app that keeps appearing and give it another key, or turn it off. They can change, turn off or restore any of them, and changes take effect immediately, so the game can stay open.
2. **Or move it in the game.** Push to talk on a side mouse button stops this for good.
3. **Or take the whole old map back.** `bro use my old shortcuts` returns every key to where it was before the update. `bro use the new shortcuts` comes back.

Test it where it happened: hold Alt, press the letter and watch nothing open.

## Say

**Spoken:** That's Alt and E. You talk on Alt, you grab with E, and here that pair opens Files. Want to move it?

**Written:** Nothing is opening by itself. In BrOS, Alt+E opens Files, and your game has push to talk on Alt and pick up on E, so you've been asking for Files all night. Press Super+/ and give Files another key, or turn it off. It changes on the spot, and you don't have to leave the match.
