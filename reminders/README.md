# Reminders

`bro remind me at 6 to call Oz`, `bro set a timer for ten minutes`, `bro wake me at 7`. The same words work with Big Bro
and in the search bar (`hypr/scripts/search_reminders.py`), which shows the time while you type and sets it on Enter. The
calendar behind the clock has them all on their days. Click a day to see what is on it and to set something there.

What a person can count on:

- The answer is the real day and time. A time that could be two is a question with the two as answers.
- It comes when nothing of ours is running, after a restart, and at sign-in when the PC was off, saying when it was due.
- It stays until somebody answers: Done, in 10 minutes, or tomorrow.
- "At 6" is 6 on the wall, in any time zone and across the clock change. "In 20 minutes" is 20 minutes.
- Do Not Disturb holds a reminder until it ends, unless the person said "even if it's quiet". Timers and alarms always come.
- The lock screen says that there is a reminder, never what it says.

## How it works

| File | What it does |
| --- | --- |
| `lib/when.py` | reads a sentence as a day and time, and writes one back |
| `lib/say.py` | understands every sentence about reminders: `hear()` makes a plan and changes nothing, `do()` carries it out |
| `lib/book.py` | the list: `~/.local/share/hyprbro/reminders.json`, one lock, one atomic write |
| `lib/clockwork.py` | systemd, the bar, the sound, the lock screen, the charger |
| `lib/due.py` | what is due, what is held, the answers, the sound |
| `remind.py` | `bro remind`, for a terminal, the bar, systemd and `bro-session` |

Each one that waits is a systemd user unit of its own (`bros-reminder-…`) that runs `bro remind @ring` and closes. An
alarm's timer may wake a sleeping PC. "When I get back" and "when I'm plugged in" are path units. At sign-in
`bro-session` runs `bro remind @start`, which sets the units again. Nothing is saved when systemd will not take a time.

A file that does not read is renamed `reminders-unread-….json` and a new one starts. The last change can be put back
(`bro remind undo`); it is kept in `$XDG_RUNTIME_DIR`, which is memory and ends with the session.

Defaults: morning 9, noon 12, afternoon 2, evening 6, tonight 8.

The file is in the Backpack with the BrOS settings.

Tests: `reminders/test/t_when.py` with `sentences.tsv`, `t_due.py`, `bigbro/test/t_timer_cards.py`,
`hypr/test/t_search_reminders.py` and `topshelf/test/reminders.lua`.
