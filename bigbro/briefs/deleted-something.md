+++
id = "deleted-something"
kind = "troubleshooting"
topic = "deleted"
checked = "2026.12.1+b67e9890"
say = [
  "I think I deleted something",
  "I deleted a file by accident",
  "my document is gone",
  "I can't find a file I had yesterday",
  "get my photos back",
  "I saved over my work",
  "I tore off a page I needed",
]
near = { "empty the Trash" = "disk-full", "undo the setting I changed" = "put-it-back", "my window disappeared" = "lost-window", "keep a copy so this never happens" = "back-it-up", "delete this folder" = "none" }
missing = ["storage.trash", "files.recover"]
do = [
  { card = "look for it", when = "it was a file", use = "storage.trash", until = "by hand: open Trash in Files and choose Restore", back = "by hand: delete it again" },
  { card = "look for it", when = "it was a pad page", use = "bro restore last page", back = "by hand: tear it off again" },
  { card = "an older copy", when = "the file was saved over", use = "files.recover", until = "by hand: undo inside the app if it's still open, or find a copy elsewhere", back = "nothing" },
]

[commands]
"bro show torn pages" = "pad torn"
"bro restore last page" = "pad restore"
+++
# Bring back something deleted

## What they're after

One particular thing, and they feel a little sick about it. Ask: **What was it, and where did you last see it?** A file, a page of the Pad and a photo in an app all come back from different places.

## Look first

1. Is it really gone? A file saved to a different folder looks exactly like a deleted one. Searching its name in Files, starting from Home, finds most of them.
2. The Trash, in Files. `storage.trash` would let Big Bro look. Until then they open it themselves.
3. For the Pad, `bro show torn pages` lists the pages they've torn off.
4. Where the file has been. An email attachment, a message, a phone, a USB drive or a website may still have a copy.

## Think

Deleting in Files normally moves things to the Trash. Deleting in a terminal, or with Shift held, doesn't. So how they deleted it decides how hopeful to be.

The tempting answer is a system snapshot, because BrOS takes one before every update. Those cover the system and leave Home alone, so going back won't return a document. It'd cost them an update and bring back nothing.

If it isn't in the Trash, the pieces may still be on the drive until something is written over them. So the less that happens on this computer, the better. No downloads, no installing a rescue tool onto the same drive.

## Do

1. **Trash.** Open Files, open Trash, find it and choose to restore it. It returns to the folder it came from. `storage.trash` would bring that list here.
2. **The Pad.** `bro restore last page` puts the last torn page back.
3. **Saved over it?** If the app is still open, undo until the old version appears, then save it under a new name. `files.recover` would keep earlier copies. Nothing does that yet.
4. **Not there, and it matters a lot?** Stop using the computer and take it to a data recovery shop. Say that plainly. Don't promise they'll find it.

When it's back, or isn't, offer to set up a copy. They'll never be more willing.

## Say

**Spoken:** It's probably in the Trash. What was it called?

**Written:** Open Files and look in Trash. If your file is there, restore it and it goes back where it was. If it isn't, search Home for its name before you give up, since files wander. Don't install anything in the meantime. That keeps the odds on your side.
