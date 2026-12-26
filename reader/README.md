# Read Aloud

One switch, off by default: **Toggles → Read Aloud**. A voice reads what someone reaches with the keyboard, in our own pages and
in apps that describe themselves. These are the bones. BrOS doesn't claim a screen reader yet, and What's New says what it can't read.

    bro read the screen to me         on, now and at each sign-in
    bro stop reading the screen       off, and the voice closes
    bro remove the reading voice      off, and its folder is gone
    bro is the screen being read aloud

There is no keyboard shortcut, and nothing at sign-in, on the lock screen or in the installer.

## How it works

- **Getting it.** Nothing ships with BrOS. The first time, `kit.py` downloads [eight packages](packages) from Arch's archive: Orca,
  speech-dispatcher, the espeak-ng voice and five small libraries. Each must match its pinned hash. It unpacks only the parts the
  list names into `~/.local/share/bros-reader`: 18 MB to download, 40 MB on disk. No password, no package database, and an
  update never touches it. A failed download leaves what was there.
- **Running it.** `bros-reader.service` is the switch: enabled is on. It starts with the desktop session and is gone when the
  switch is off. `start.py` points Orca at its folder, and `voice` does the same for speech-dispatcher. While it runs,
  `screen-reader-enabled` is true, so that apps describe themselves. After three failed starts in a minute it stays closed until
  the switch or the next sign-in.
- **After an update.** Turning it on covers later voices too, because someone who can't see would miss a question on screen. When the
  folder doesn't match the release's list, `start.py` has `reader.py renew` fetch the new one outside the service and start it
  again. The old voice reads on meanwhile, unless Python has moved. With no connection the old one stays, and the next sign-in
  tries again.
- **Turning it off** leaves the folder. **Remove the voice** in Toggles takes it away. Uninstalling the component leaves it.
- **Its log is off.** speech-dispatcher's own setting writes megabytes a minute into memory.

## The list

`packages` fits one release: hash, file, then the parts to keep. `test/t_reader.py` fails when BrOS moves to another Python or
starts to ship one of them. To make it again, take the versions from the same dated Arch list as
`installer/factory/target-packages.txt`, download each file and its `.sig`, check them with `gpgv` against
`/usr/share/pacman/keyrings/archlinux.gpg` (run it through `gpg --dearmor` first), and write down their `sha256sum`.

## Big Bro's lines

He says what `bro reader` says, so the same line is right typed, read and heard.

| When | Line |
|---|---|
| On | A voice is reading the screen aloud. It can't read the bar, notices, power menu or lock screen yet. |
| Off | The screen isn't being read aloud. Say “bro remove the reading voice” to free 40 MB. |
| Is it on? | The first sentence or two of the lines above. |
| Voice removed | The reading voice is gone. |
| Download failed | The voice didn't finish downloading. Check your connection and try again. |
| It didn't start | The voice didn't start, so it's still off. |
| It didn't turn off | The voice didn't turn off. Try again. |

## Tests

`test/t_reader.py` is the switch with small packages of its own and stand-ins for the download and the service.
`test/t_heard.py` opens our pages off screen and fails when something a person can press has no name. Name pages to hear only
those: `t_heard.py "toggles reader"`. The installer's pages get a stand-in for `sudo`.

## LATER

1. **Halfpipe passes the reader its keys.** Until then Orca speaks, but its own keys do nothing, "stop talking" included. Orca
   asks for `org.freedesktop.a11y.KeyboardMonitor` on D-Bus. Every key already passes one event that can be canceled, in
   `InputManager::onKeyboardKey`. The service belongs there.
   - It hands over every key typed, passwords too. Any program could take Orca's name on the bus and become a key logger.
   - So: only to the process Halfpipe or `bros-reader.service` started, only while the switch is on, never on the lock screen,
     and never while a password box has focus.
   - `PointerLocator`, for reading what's under the pointer, needs the same care.
2. **The bar, panels, notices and power menu speak.** Qoopa's toolkit says nothing to the accessibility bus. Everything a person
   can press goes through `qoopa/lib/render/scene/input_area.h`, and `input_dispatcher.cpp` has one function for every focus
   change. Give that class a role, a name and a value, then show them on the bus while the switch is on.
3. Braille. It needs brltty and liblouis, left out here. Check that brltty doesn't claim USB serial adapters.
