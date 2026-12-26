# Pad

1. Golden Era, Business, Gamer Girl, Hackerman, Hellfire, Hyperborea, Vaporwave and Zalgo get the same opaque butter-yellow sheets, blue rules, double red margin and dark ink. The binding picks up the Deck colors. Light and dark keep the contrast. Afterglow warms the whole object once.
2. Start on a blank, focused sheet marked “1 of 1”. The arrows flip through as many sheets as you add. Long pages scroll.
3. Tear off pulls the sheet loose into Torn. Pick any scrap to put it back in order. Tearing the only sheet leaves a fresh one. Nothing expires.
4. New page appends. New pad keeps every previous pad under the pad number, each with its last open page.
5. Save text offers “Pad 1 - Page 1.txt” for this page. A name in use asks before it is replaced. Cancel leaves the original alone. No sync.
6. Each edit commits to a private SQLite file at `$XDG_DATA_HOME/hyprbro/pad/pages.sqlite3` (normally under `~/.local/share`). Reopen after a crash or reboot on the last committed page.
7. Press Alt+N on shortcut edition 2, open Pad in the launcher, or say `bro open the pad`. It floats in the center. Close with × or Escape. It remembers the last sheet you used.
8. JetBrains Mono sits on the rules. Click, select, undo, redo and paste plain text. Use WordCraft for formatted documents.
9. Say `bro new pad page`, `bro previous pad page`, `bro next pad page`, `bro tear off this page`, `bro show torn pages`, `bro restore last page`, `bro new pad`, `bro show my pads` or `bro save pad page`. Buttons and sentences share actions. Pick a specific pad, scrap or destination in the window.
10. Roll a sheet up over the spine or rip across the perforation and swing it free. Honor reduced motion. Propose a soft paper swish and a short dry zipper of fibers, both off. Closed costs zero processes and timers.
11. A standalone GTK 4 window gives us native editing and custom paper with shipped Python bindings. Qoopa would tie it to the shell, Studio’s Qt Quick needs a storage bridge and Pipe Up handles short prompts.
12. Open a plain text file from Files, press Open or say `bro open a text file`. A separate sheet shows the name and unsaved status. Save or Ctrl+S replaces the original only after checking it again. Save a copy exports UTF-8 to a new name. Closing asks about unsaved edits. Files never enter the notebook.
13. The limit is 1 MiB. UTF-8 with or without a byte order mark and marked UTF-16 and UTF-32 keep their encoding, and so does Western text from older Windows programs. Existing separators stay in the buffer. New lines use the original convention for uniform files and LF for mixed files. Choose a regular file, not a symlink. Use a copy for read-only or multiply linked files.
