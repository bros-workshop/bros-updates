+++
id = "finish-while-away"
kind = "goal"
topic = "waiting"
checked = "2026.12.5+d9dd76e7"
say = [
  "keep this running while I'm gone",
  "I'm leaving and this needs to finish",
  "will my download keep going if the screen locks",
  "don't go to sleep until it's done",
  "let this run overnight",
  "I'm stepping away but it's still working",
  "stay awake while this exports",
  "I'm going out and it's still copying files",
  "I have to step out and this takes hours",
]
near = { "lock the screen" = "none", "keep my battery going while I'm out" = "make-battery-last", "this download is taking forever" = "slow", "when does it go to sleep" = "none" }
abilities = ["awake.hold", "awake.resume", "awake.lock", "storage.home", "battery.read"]
shortcuts = ["Super+L"]
missing = ["power.lid", "job.watch"]
do = [
  { card = "leaving now", when = "the charger is in", use = "Super+L", back = "by hand: unlock it" },
  { card = "leaving now", when = "on battery, or the sleep times were changed", use = "awake.hold", back = "awake.resume" },
  { card = "leaving now", when = "they ask to lock after starting the timer", use = "awake.lock", back = "by hand: unlock it" },
  { card = "from a terminal", use = "bro keep the screen awake for 3 hours", back = "bro let it sleep" },
  { card = "leaving now", use = "power.lid", until = "by hand: leave the lid open unless the charger is in", back = "nothing" },
  { card = "when they're back", use = "job.watch", back = "nothing" },
]

[facts]
"by default the machine never goes to sleep" = ["zone/src/zone/conf.c", ".idle = 300, .saver = 60, .screen_off = 15, .suspend = 0"]
"it sleeps after 15 minutes" = ["zone/src/zone/conf.c", ".idle = 180, .saver = 0, .screen_off = 10, .suspend = 900"]
"closing the lid locks the screen" = ["zone/README.md", "closing the lid locks the session"]
"closing the lid puts the laptop to sleep" = ["zone/README.md", "On battery, closing the lid or unplugging while closed puts the laptop to sleep."]
"hold sleep back by themselves" = ["zone/README.md", "| a BrOS update or undo, an install (pacman, Apps), a copy or backup by Big Bro, anything root holds | go ahead | held | held |"]

[commands]
"bro when does it sleep" = "zone"
"bro how much battery is left" = "battery"
"bro keep the screen awake for 3 hours" = "zone inhibit 10800"
"bro let it sleep" = "zone inhibit off"
+++
# Finish a job while I'm away

## What they're after

They want to walk out the door and come back to something finished. They also want nobody reading their screen in the meantime, though they rarely say so. Ask: **About how long does it need?** A rough guess is plenty. Round up.

## Look first

1. **Is the charger in?** This decides nearly everything. With the charger in, BrOS locks the screen and turns it off, and by default the machine never goes to sleep. On battery it sleeps after 15 minutes, and the job stops with it. `bro when does it sleep` shows this machine's own times.
2. **On battery, is there enough?** `battery.read` and `bro how much battery is left` estimate time from the current discharge rate.
3. **Is there room for the result?** `storage.home` shows free space. A full disk ends a download or an export just as surely as sleep does.

## Think

People mix up three things: the screen going dark, the screen locking, and the machine sleeping. Only sleep stops the work. A locked, dark computer is still busy.

So the tempting answer, turning off the lock, solves the wrong problem and leaves their desk open to anyone walking by. Staying awake has the same flaw by itself, since it also holds the lock.

Use both halves. Stay awake, then lock by hand. The screen goes dark, the door is shut, and the job keeps going.

## Do

- **Charger in, usual settings:** press Super+L and go. Nothing else is needed.
- **On battery, or they've changed the sleep times:** Offer `awake.hold` for a little longer than the job needs. Show them when it ends. If they ask to lock up too, `awake.lock` asks for confirmation. They can also press Super+L.
- **The lid:** with the charger in and no other screen, closing the lid locks the screen and the job carries on. On battery, closing the lid puts the laptop to sleep, and so does pulling the charger while it's shut. `power.lid` would say which before they close it.
- **Nothing to hold:** a BrOS update, an install and a backup by Big Bro hold sleep back by themselves, on battery too.

Set the time past their guess. Signing out or restarting forgets the hold.

Don't promise that it will finish. The Wi-Fi can drop and a website can give up, and BrOS has no say in either. When `job.watch` exists, Big Bro can tell them how it went.

Back early? `awake.resume` ends this timer. In a terminal, `bro keep the screen awake for 3 hours` starts one and `bro let it sleep` ends it.

## Say

**Spoken:** Plug it in and lock the screen. You can even shut the lid. It keeps working behind the lock.

**Written:** Locking the screen doesn't stop the work. Sleeping does. On the charger, BrOS stays awake by default, so press Super+L and go. You can shut the lid, too, as long as the charger stays in. On battery, ask it to stay awake for a little longer than you need, lock it and leave the lid open.
