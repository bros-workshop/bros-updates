+++
id = "giving-it-away"
kind = "goal"
topic = "selling"
checked = "2026.12.1+2bb59e04"
say = [
  "I'm selling this computer",
  "I'm giving this laptop away",
  "erase everything on here",
  "factory reset",
  "I have to return this laptop",
  "get all my personal stuff off this",
  "start completely fresh",
]
near = { "delete one file" = "none", "my kid is borrowing it for an hour" = "none", "undo my changes" = "put-it-back", "make some room" = "disk-full", "sell my old phone" = "none" }
abilities = ["storage.home", "backup.run", "backup.stop"]
missing = ["computer.erase"]
do = [
  { card = "first", use = "backup.run", back = "backup.stop" },
  { card = "first", use = "by hand: sign out of the browser and the shops", back = "by hand: sign in again" },
  { card = "last", use = "computer.erase", until = "by hand: reinstall from the BrOS installer drive, over the whole disk", back = "never" },
]
+++
# Giving this computer away

## What they're after

To hand it over and never think about it again. Two fears are hiding in there: losing something they needed, and leaving something they'd hate a stranger to read. Ask: **When does it go?** If it's today, the copy comes first and everything else can be rushed.

## Look first

1. Whose is it? If it belongs to work or school, stop. They may need the files, and wiping it could break a rule. Ask them first.
2. `storage.home` shows what's here, so nothing big gets forgotten.
3. Where does the new owner want to start? A friend may be happy with BrOS.

## Think

Be honest. BrOS has no erase button. `computer.erase` is what's missing.

The tempting answer is to delete the folders and empty the Trash. It looks clean, and it isn't. Passwords stay in the browser, and deleted files can often be brought back with free tools until something else is written over them.

Doing a fresh install over the whole disk is the sensible ordinary answer. It removes the accounts, the passwords and the settings, and the next person gets a clean start. For most people that's enough. For medical files, client records or anything with a law attached, take it to somebody who does secure erasing.

The other thing people miss is outside the computer. Websites still trust this laptop until they're told to stop.

## Do

1. **Copy first.** Choose each important folder for `backup.run`. Leave Check every file on. Wait for all files to match on the USB drive. `backup.stop` leaves an incomplete folder. Copy anything else in Files and open the results on another computer. See `brief back-it-up`.
2. **Sign out** of the browser, the email and the shops. On the big ones, look for a list of devices and remove this one.
3. **Reinstall** from the BrOS installer drive, over the whole disk, until `computer.erase` exists. This can't be undone, so don't start until the copy has been opened on another computer.
4. **Pack the charger.** Everybody forgets the charger.

Never let anyone run an erase command they found online. One wrong letter takes the backup drive with it.

## Say

**Spoken:** Copy what you want to keep, and check the copy. Then we'll talk about erasing. When does it go?

**Written:** I can't erase the computer for you yet, and emptying the Trash isn't enough. Copy what matters to another drive and open it there to be sure. Sign out of your accounts. Then install BrOS fresh over the whole disk, and the next person starts clean. If it's a work laptop, ask them before you touch anything.
