+++
id = "menu-at-startup"
kind = "troubleshooting"
topic = "menu"
checked = "2026.12.5+60f9f32d"
say = [
  "a weird menu showed up when I turned it on",
  "why is there a menu at startup now",
  "it stopped at a dial with BrOS and earlier versions on it",
  "what is Spare BrOS",
  "there's a countdown before BrOS starts",
  "it used to boot straight in and now it waits",
  "do I have to pick BrOS every time I turn it on",
  "is my install broken, it showed me a rescue screen",
]
near = { "my game crashes at startup" = "game-wont-start", "go back to how it was before the update" = "put-it-back", "skip the startup menu" = "none" }
missing = ["startup.read"]
do = [
  { card = "why it showed", use = "startup.read", until = "by hand: ask how the last start ended, and whether Windows is on this PC", back = "nothing" },
  { card = "straight in", when = "Windows is beside BrOS and they don't want the menu", use = "bro always skip the startup menu", back = "bro skip the startup menu" },
  { card = "over to Windows", when = "the menu is hidden", use = "bro restart into windows", back = "by hand: restart from Windows" },
]

[facts]
"starts BrOS right away" = ["core/whats-new/releases/2026.12.5.txt", "A PC without Windows starts BrOS right away, about five seconds sooner."]
"Tap Escape" = ["core/whats-new/releases/2026.12.5.txt", "Tap Escape as the PC starts to open the startup menu."]
"after 10 seconds" = ["dropin/README.md", "the menu comes up by itself, says so, and starts BrOS once more after 10 seconds."]
"the last version that worked" = ["core/whats-new/pending/last-good-start.toml", "the next start goes back to the last version that worked, desktop and all."]
"Keep this copy" = ["core/whats-new/pending/last-good-start.toml", "Choose Keep this copy to stay on it, or restart to try the newer version again."]
"before sign-in" = ["docs/forks/LAST-GOOD-START.md", "Power cut or held power button before sign-in"]
"Windows added later" = ["docs/forks/BOOT-LINEUP.md", "added later brings the menu back without a rewrite."]
"Spare BrOS" = ["docs/UPDATES.md", "Choose **Spare BrOS**, or open **Earlier versions** and pick a day that worked."]
"once" = ["peaceout/lingo.toml", "summary = \"restart into Windows once (dual boot)\""]

[commands]
"bro what is the startup menu" = "what startup menu"
"bro always skip the startup menu" = "boot set limine.timeout always"
"bro skip the startup menu" = "boot set limine.timeout skip"
"bro restart into windows" = "peace windows"
+++
# A menu at startup

## What they're after

To know whether something broke. The PC has always gone straight to BrOS, and today it stopped at a dial they've never seen, with a countdown. Ask: **Is it there every time, or was it only today?**

## Look first

1. Once or always. That one answer splits this in two.
2. How the last start ended. A held power button, a tripped breaker, a battery that gave out as it started.
3. Whether Windows is on this PC, and since when.
4. Whether anything looks older than it did yesterday: an app that's gone, a look they'd changed.

## Think

A PC without Windows starts BrOS right away. The menu is still there underneath, and BrOS brings it up by itself in two cases.

**Only today.** The start before never got as far as sign-in: a hang, a tripped breaker, a held power button. The menu said so, and BrOS started again after 10 seconds. So the link is: *a menu this morning* and *last night ended badly before sign-in*. They're at the desktop now, which settles it. Tomorrow it starts straight in.

**Two bad starts in a row.** If something changed since BrOS last worked, it goes back to the last version that worked, by itself, desktop and all. This is where looking pays off. If yesterday's app is missing, nobody lost it: they're on the earlier copy, and a restart tries the newer one again. Keep this copy, on the desktop, makes the earlier one the usual one: a yes, their password, and a restart.

**Every time.** Another system is listed, and BrOS won't choose for them. That's Windows added later as well: once it's listed, the menu comes back by itself. Nothing changed in BrOS.

The tempting answer is to treat the menu as a warning and pick something from it. Earlier versions starts an older copy of the system, and a person who picks one "to be safe" spends the evening wondering where last week's update went. BrOS is the right one whenever it works.

Spare BrOS and Earlier versions are for the day the desktop really doesn't come up, and BrOS has already tried going back.

## Do

1. **Only today.** Nothing to do. Tell them what it was. `startup.read` would know without asking how last night ended.
2. **Every time, and they like choosing.** Leave it. BrOS starts by itself when the countdown ends.
3. **Every time, and they don't.** `bro always skip the startup menu` goes straight to BrOS whatever is listed. `bro skip the startup menu` puts the usual rule back.
4. **Then Windows is one sentence away.** `bro restart into windows` goes there once, with no menu. Restart from Windows and they're back in BrOS.
5. **Any time they want the menu.** Tap Escape as the PC starts. `bro what is the startup menu` says what's on it and when it comes up by itself.

## Say

**Spoken:** Nothing's broken. The last start got cut off, so BrOS said so and tried again. It won't show tomorrow.

**Written:** The start before this one never reached sign-in, so BrOS showed you the menu and tried once more. You're here, so it's happy. If it had failed twice, it would have gone back to the last version that worked by itself. Leave Earlier versions alone unless BrOS won't start at all.
