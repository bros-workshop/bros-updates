# Quick Peek

Pick a file in Files, press Space, and it stands there, large, over everything. Space or Escape puts it away. The arrow keys go on
to the next file.

- `src/peek.c`: the window. It takes a file and its neighbors: `hyprbro-peek FILE...`, or `--files PID` with a file manager on
  standard input (the words are at the top of the file). It draws the glass and moves it. It never opens the file.
- `src/box.c`, `src/boxes.c`: one box per file, in bubblewrap: no network, no home folder, read-only, limited in memory, gone with the
  peek. It sends back pixels in shared memory and a line of facts. Every number it sends is checked.
- `src/pic.c svg.c media.c page.c words.c list.c font.c office.c`: what a box can read. It loads one of them.
- `src/small.c`: the small picture a file manager already made, up first while the large one is read. Looked up, never written.
- `dolphin/peekplugin.cpp`: how Space gets here. Dolphin loads every plugin in `kf6/overlayicon`; this one draws no overlay and
  listens for the key. It leaves Space to Dolphin when nothing is picked, while a name is typed, and when the Toggle is off.

`make -C peek` builds it. `tools/testguard run make -C peek test` tests it. `hyprbro-peek --render` draws it into PNG files without a
desktop. `test/stand.c` is the desktop's side of the conversation with no screen: the real window opens on it, takes keys and is held to
the rules.

For a release, run `make -C peek ready` with a fresh build directory in the package builder and commit `prebuilt/`.
A missing reader, a different Dolphin private library, a source change or missing libraries cause a local build.
