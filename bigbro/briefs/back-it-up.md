+++
id = "back-it-up"
kind = "goal"
topic = "backup"
checked = "2026.12.1+2bb59e04"
say = [
  "I don't want to lose my photos",
  "back up my files",
  "what happens to my stuff if this breaks",
  "make a copy of my important files",
  "is my work backed up",
  "put my documents on a USB drive",
  "I'd be lost without these files",
]
near = { "I already lost my file" = "deleted-something", "put my settings back" = "put-it-back", "copy and paste" = "none", "make room on my drive" = "disk-full", "get the photos off my phone" = "phone-photos", "I don't want to forget this idea" = "none" }
abilities = ["storage.home", "backup.run", "backup.stop"]
shortcuts = ["Alt+E"]
missing = []
do = [
  { card = "first copy", use = "storage.home", back = "nothing" },
  { card = "first copy", use = "backup.run", back = "backup.stop" },
  { card = "check it", use = "by hand: open three files from the drive", back = "nothing" },
  { card = "check it", when = "it's a long copy", use = "bro remind me in 20 minutes to check the copy", back = "itself" },
  { card = "keep it", use = "by hand: unplug the drive and keep it somewhere else", back = "nothing" },
]

[facts]
"cover the system and leave Home alone" = ["docs/UPDATES.md", "only covers root"]

[commands]
"bro remind me in 20 minutes to check the copy" = "remind me in 20 minutes to check the copy"
+++
# Back it up

## What they're after

To stop worrying. The worry is usually about one thing: the photos, the thesis, the baby videos. Ask: **If this computer vanished tonight, what would you miss first?** Start there. The rest can wait for the weekend.

## Look first

1. `storage.home` shows how big each folder is, so they know what size of drive to find.
2. Is there a copy anywhere already? Photos from a phone often live on the phone too. A folder that syncs to a website counts, as long as they can still sign in.

## Think

Be straight about this. BrOS does take snapshots, and they're why an update can be undone. They cover the system and leave Home alone, and they live on the same drive. If the drive dies or the laptop is stolen, they go with it.

The tempting answer is to copy everything. It takes all night, it's boring, and so it happens once. The folder they'd cry over takes ten minutes, and they'll do it again next month.

A copy is worth something when it's on a different thing, in a different place. A drive that lives in the laptop bag gets stolen with the laptop.

A copy nobody has opened is a guess.

## Do

1. **Find the folder.** `storage.home` ranks them. Documents and Pictures cover most people. Open Files with Alt+E to mount the drive.
2. **Make a copy.** `backup.run` checks one folder and a mounted USB drive. Review the size, drive and estimated check time together. Leave Check every file on to read back the copy and repair damaged blocks. With it off, only file sizes are checked. `backup.stop` leaves a folder marked Incomplete. Only use a copy that passed the check.
3. **Open three files from the verified copy,** including one large file. Check that they're the ones you need.
4. **Eject it** in Files. Wait for Files to say it's safe before unplugging.
5. **Put it somewhere else.** A drawer at work or a friend's house.

Then `bro remind me in 20 minutes to check the copy` if it's a long one.

Be careful with a very cheap drive that claims to be enormous. Some lie about their size and lose whatever doesn't fit. Opening the files is how you'd find out.

## Say

**Spoken:** What would you miss first? Let's copy that one to another drive today.

**Written:** Right now your files live in one place, and BrOS's own snapshots don't include them. Copy the folder you'd miss most to a USB drive, open a few files from it to be sure, and keep the drive somewhere other than your bag. Ten minutes, and the worst day gets a lot better.
