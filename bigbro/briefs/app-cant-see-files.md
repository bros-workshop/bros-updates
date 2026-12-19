+++
id = "app-cant-see-files"
kind = "troubleshooting"
topic = "permission"
checked = "2026.12.1+fb110388"
say = [
  "Discord can't find my file",
  "I can't upload this, the folder looks empty",
  "the app doesn't see my other drive",
  "the mod manager can't find my games folder",
  "my folder is there but the app says it isn't",
  "drag and drop does nothing in Discord",
  "it says permission denied on my own files",
]
near = { "my file is gone" = "deleted-something", "what can this app spy on" = "is-it-private", "my USB drive doesn't show up" = "none", "update my apps" = "none" }
missing = ["app.reach"]
do = [
  { card = "right now", use = "by hand: copy the file into a folder the app can see", back = "by hand: delete the copy" },
  { card = "for good", when = "they'll need that folder again", use = "app.reach", until = "by hand: allow the folder in the app's permissions", back = "by hand: take the folder away again" },
]

[commands]
"bro show app details for discord" = "apps details discord"
+++
# The app can't see a file that's right there

## What they're after

To send the clip. Ask: **Where's the file?** The folder's name is the clue, and people never think to mention it.

## Look first

1. `bro show app details for discord`, with the real app's name. It lists what the app is allowed to reach. Look at the folders.
2. Compare that with where the file lives. A second drive, a games folder or a hidden folder is usually missing from the list.

If the app's list says it can reach everything in Home and the file is in Home, this isn't it. Look for a typo, or a drive that isn't plugged in.

## Think

Many apps here live in a box. It's the reason a chat app can't read your tax return. The box has a few windows cut into it, usually Downloads and Pictures, and the app sees nothing else. It doesn't know it's in a box, though. So it says "no such file", or shows an empty folder, with total confidence.

That's the link: *I can see it in Files* and *the app says it isn't there*. Both are telling the truth from where they're standing.

The tempting answer is to reinstall the app. It comes back in the same box. The other one is to give it the whole computer, which works at once and throws away the one thing protecting the rest of their files. An app that joins strangers' servers is the last one to hand that to.

One folder is nearly always enough.

Mod managers are the special case. They need the game's own folder, every time, so a copy won't do. Lend them that one for good.

## Do

1. **One file, once.** Copy it into Downloads or Pictures, whichever is on the list, and attach it from there. That's ten seconds.
2. **Every week.** `app.reach` would lend the app that single folder, with a way to take it back. Until it exists, the app's permissions can be changed by hand. Name the one folder to allow and stop there.
3. **Close the app and open it again** after a change. It only looks at its windows on the way in.

## Say

**Spoken:** The file's fine. Discord isn't allowed in that folder. Drop a copy in Downloads and send it from there.

**Written:** Discord lives in a box and can only see a few of your folders. Your clips are on the other drive, so to Discord they don't exist. For tonight, copy the clip to Downloads and send it from there. If you share clips a lot, let it into that one folder and keep the rest closed.
