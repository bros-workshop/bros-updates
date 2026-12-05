# The chapter format (`data/<part>.toml`)

```toml
[chapter]
id = "files"                       # files | terminal | fixing
title = "Where is everything"
kicker = "Linux 101 · 1 of 3"
say = "bro where is everything"    # the sentence that plays it (plain words: no hyphens, no flags)
stage = "files"                    # files = the town + Dolphin; terminal = the practice terminal + the anatomy card
cwd = "~"                          # terminal stage only: start here instead of the practice folder
next = "terminal"                  # the part the end card offers

[[beat]]
id = "etc"                         # unique in the chapter
kind = "live"                      # optional; inferred (see below)
section = "Plumbing"               # terminal stage: a heading in the top bar; a new one starts on a clean screen
map = "etc"                        # files stage: the home the camera flies to ("*" = the whole town, "/" = the root)
title = "/etc: the settings"       # the subtitle's first line (and the chip while it acts)
body = "Settings for … {hostname}."  # the subtitle; {fact} is filled from facts.py
code = "/etc/hostname"             # shown in the top bar while it explains
needs = { path = "/etc" }          # drop the beat unless: path | nonempty | empty | fact | nofact | command
hold = 1.0                         # extra seconds of reading time
```

Files stage (Dolphin): `go = "/etc"` (typed into the address bar), `select = "hostname"` (typed into the view),
`actions = ["show_hidden_files"]` (Dolphin actions over D-Bus, before the select), `split = true` (Dolphin's split
view after the select: the selected folder opens on the right), `focus = "places"` (the spotlight on the Places
panel), `peek = { file, lines, match, skip, tail, cut, live }` (a card with what's inside a file; `live` re-reads
it every two seconds).

Terminal stage: `run = "ls -l"` (typed, Enter, waits for the prompt), `show = "sudo pacman -Syu"` (typed,
explained, wiped: never run), `type = "cd pho"` + `keys = ["tab", "enter"]`, `paste = "bash <<'CHECK'\n…\nCHECK"`
(pasted whole), `wait = 2.0` (seconds before explaining, for full-screen programs), `then = ["q"]` (keys after the
explanation; `"wait"` pauses), `mark = "regex"` (lights up matches in the terminal; `(?i)` = any case),
`explain = { token = "label" }` (the anatomy card's words for one part), `badge = "reads" | "changes" |
"password" | "shown"`, `bro = "bro about"` (the bro command that does the same job), `settle = 1.2` (wait this
long instead of watching for the prompt: inside bash, after `exit`).

Kinds: `card` (a title card), `map` (the town only), `live` (Dolphin acts, then it explains), `term` (the terminal
acts, then it explains), `turn` (your turn: `turn = "~/Downloads"` or `turn = "ls"`, `done = "…"` explains after),
`quiet` (acts with no words, e.g. hiding hidden files again), `keys`, `end` (the end card with what's next).

Every `run` and every line of a `paste` must pass `lib/walkthrough/safety.py`; `bro tutorial check` (and the
tests) fail otherwise.
