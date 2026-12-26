+++
id = "games-from-windows"
kind = "goal"
topic = "moving"
checked = "2026.12.5+d9dd76e7"
say = [
  "do I have to download all my games again",
  "my Steam games are on the Windows side",
  "can BrOS use the games I already installed in Windows",
  "I've got 300 gigs of games stuck in Windows",
  "I don't want to redownload everything on this internet",
  "get my saves over from Windows",
  "point Steam at my Windows drive",
  "Steam is empty but my games are installed on Windows",
]
near = { "will this game run on here" = "will-it-run", "the game won't launch" = "game-wont-start", "do I have room for a 120 gig game" = "will-it-run", "go to Windows" = "none", "install Steam" = "none", "the mod manager can't find my games folder" = "app-cant-see-files", "the game's music is playing but no window shows" = "game-wont-start" }
abilities = ["storage.home"]
do = [
  { card = "bring them over", use = "bro move my things from Windows", back = "never" },
]

[facts]
"Local Steam saves" = ["installer/migrate/move_in_screen.py", "Local Steam saves for the signed-in Windows account move with each game."]
"Steam handles sign-in and cloud saves" = ["installer/migrate/move_in_screen.py", "BrOS moves game files and Workshop content. Steam handles sign-in and cloud saves."]
"can't undo this move" = ["installer/migrate/move_in_screen.py", "BrOS can’t undo this move."]
"Free space in Windows stays separate" = ["installer/migrate/move_in_screen.py", "Free space in Windows stays separate until BrOS gets a larger share of the drive"]
"finish that in Windows first" = ["installer/migrate/move_in_steam.py", "Finish the download or update in Windows first."]
"Cancel keeps everything where it is" = ["core/lingo.toml", "Cancel keeps everything where it is."]

[commands]
"bro move my things from Windows" = "movein"
+++
# The games are already on this PC

## What they're after

To play tonight without downloading three hundred gigabytes they already own, on this very drive. Ask: **Do you still play any of these in Windows?** The answer decides which games move.

## Look first

1. `storage.home`. How much room does Home have? Moved games land there. Free space in Windows stays separate, so an empty Windows side doesn't help.
2. Their answer about Windows. A game with anti-cheat that only allows Windows has to stay where it is.
3. Anything half downloaded or mid-update over there? Move In leaves it behind, and they'll need to finish that in Windows first.

## Think

Someone new to BrOS sees an empty Steam library and assumes the games are gone. They're a few centimeters away, on the Windows side of the same drive, and Move In can carry them across.

Two facts decide it: *the games are already here* and *a moved game leaves Windows*. Move In copies each file to Home, checks the copy, and only then removes it from Windows. So it's a move, and the question about Windows matters. Whatever they still play over there stays unticked.

The saves come too, which is the part people don't expect. Local Steam saves travel with each game for the account that was signed in on Windows. Steam handles sign-in and cloud saves, so those arrive when they sign in.

The first tempting answer is to download everything again. It works, and it costs a night and maybe a month's data. The second is cleverer and worse: adding the Windows drive as a Steam library. Games started from a Windows drive fail in odd ways, and then two Steams share one folder and argue about it.

If Home can't hold it all, that's a choice and Move In shows it: what fits, and the first item that doesn't. Move the ones they play most. The rest can download later, one evening at a time.

## Do

1. **Open it.** `bro move my things from Windows`. It asks for their password to open the Windows drive, then lists each game with its size and the time it will take. Cancel keeps everything where it is.
2. **Pick.** Tick what they'll play on BrOS. Leave what they still play in Windows.
3. **Say yes once.** BrOS can't undo this move. To have a game in Windows again, they download it there.
4. **Then Steam.** Open it, sign in, and the games are in the library.

Keep the charger in while it copies.

## Say

**Spoken:** They're already on this PC. I can carry them over from the Windows side, saves and all. Which ones do you still play in Windows?

**Written:** You don't have to download them again. Your Steam games are on the Windows side of this drive, and Move In can bring them across with their local saves. Home has 410 GB free, and it shows what fits before anything moves. One catch: a moved game leaves Windows, so keep the ones you still play there.
