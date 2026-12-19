+++
id = "disk-full"
kind = "troubleshooting"
topic = "storage"
checked = "2026.12.1+b67e9890"
say = [
  "my disk is full",
  "I'm running out of space",
  "what's taking up all my storage",
  "there's no room left on the drive",
  "it won't let me save because the disk is full",
  "free up some space",
  "how much space do I have left",
  "what can I delete",
  "my hard drive is almost full",
]
near = { "my memory is full" = "slow", "the battery is full" = "none", "make the window full" = "none", "find more space on the bar" = "none", "delete this file" = "none", "what kind of drive is this" = "none" }
abilities = ["storage.home"]
shortcuts = ["Alt+E"]
missing = ["storage.trash", "storage.files"]
do = [
  { card = "make room", use = "storage.home", back = "nothing" },
  { card = "make room", use = "by hand: open the largest folder and choose what can go", back = "by hand: take it back out of the Trash" },
  { card = "make room", use = "storage.trash", until = "by hand: look through the Trash, then empty it", back = "never" },
  { card = "make room", use = "bro tidy the wallpapers", back = "never" },
  { card = "what's left", when = "Home is small and the drive is still full", use = "storage.home", back = "nothing" },
  { card = "what's left", when = "one enormous file is hiding", use = "storage.files", back = "nothing" },
]

[labels]
"App caches" = "bigbro/words.py"

[commands]
"bro what changed" = "changes"
"bro tidy the wallpapers" = "wallpaper tidy"
+++
# Make room on a full disk

## What they're after

To save the thing that just refused to save. Ask: **Do you need room for something right now?** If yes, find one big thing they're sure about. If not, take the time to look properly.

## Look first

`storage.home` gives the free space, then ranks the folders in Home from largest to smallest. It only reads. If it says the scan was partial, the ranking covers what it reached.

Then ask when it filled up. A drive that filled over years is full of their life. A drive that filled since yesterday usually has one culprit, such as a recording left running. `bro what changed` helps with a sudden one.

## Think

Big and useless are different things. The largest folder is often their photos, which is the last thing to touch. Look for something big that can be had again: a download already installed, a finished export, a game they stopped playing.

The first tempting answer is **App caches**. Apps can keep things there that take hours to rebuild, so let each app clear its own.

The second is believing the numbers add up. Two copies of a file can share the same space on this drive, so deleting one may free nothing. Say what a folder *holds*, never what they'll get back.

The third catches nearly everyone. Deleting a file in Files normally moves it to the Trash, on the same drive, where it takes up exactly as much room as before.

## Do

Big Bro shows and opens. The person deletes.

1. **Open the largest folder** from the ranking, or open Files with Alt+E. Start with Downloads. Most people's Downloads folder is a museum.
2. **Let them choose.** Move finished projects to another drive if they might want them again.
3. **Empty the Trash** once they've looked through it. This is the step that makes the room, and it can't be undone. `storage.trash` would show how much is waiting there.
4. **Old wallpapers:** `bro tidy the wallpapers` drops stored copies nothing uses.
5. **Look again** with `storage.home` and compare the free space.

If Home is small and the drive is still full, the rest is outside Home: apps, updates and the snapshots that let BrOS go back. Leave those alone by hand. `storage.home` shows the system and package downloads separately. Restore points can share space. The missing `storage.files` would find the one enormous file in a tidy folder.

## Say

**Spoken:** Let's see what's taking the room. Nothing gets deleted unless you do it.

**Written:** You have 4 GB free, and Downloads is holding the most. Open it and look for things you can get again. After you delete them, empty the Trash, since they still take up room until you do. Your photos can stay right where they are.
