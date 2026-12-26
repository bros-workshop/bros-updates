# Pipe Up

BrOS's own dialogs. When a component needs a person to type a line, enter a secret, or read a page of text, the
desktop pipes up with a card in the riding deck's colors, and the answer goes back to the caller over a private pipe.
It replaces the stock GNOME dialog tool BrOS used to borrow; nothing here is a fork of it.

Bro Signal uses it for its report preview, the maintainer inbox, the machine ID prompt and the token prompt.

## The dialogs

- **A line** (`ask_line`): the question, one field, Cancel and OK. Focus starts in the field. Enter accepts once the
  answer fits the caller's pattern; otherwise the field shakes once and the line under it says why.
- **A secret** (`ask_secret`): the same card with a masked field. Every character typed or pasted becomes a gem in the
  deck's rainbow that springs into the slot (a paste sweeps in left to right), and a count says how many arrived.
  Holding the eye (the mouse, or Space after Tab moves focus to it) shows the text; letting go hides it.
- **A choice** (`ask_pick`): the question and two or three buttons. Enter takes the first, Escape the last.
- **A page** (`show_text`): a page of monospace text in a dark inset that wraps long lines, a line count, Copy all and
  Close. Drag or Shift and the arrows select, Ctrl C copies, the arrows, Page Up/Down, Space, Home and End scroll, and
  Escape or Enter closes. Copies are handed to `wl-copy` as well, so they outlive the card. Text arrives one frame
  after the card is on screen; a page is capped at 4 MiB with a note saying what was left out.

- **A wait** (`Wait`): what is happening, a bar with a short fact beside it, and a way out. The caller changes all of
  it while the card is up, and can add a button that needs an answer. The card holds the keyboard only while it does.
  Steam's first start uses it, and Keep this copy: a question first (`accept=`), then the work, then Restart.

Escape cancels every ask. If the compositor takes the card away, the caller gets a cancel too.

## Calling it

From Python (put `$HYPRBRO_ROOT/pipeup/lib` on `sys.path`):

```python
import pipeup

machine = pipeup.ask_line("Bro Signal", "Open a machine report", "Paste a machine ID from the maintainer inbox.",
                          accept="Open", pattern=r"[0-9a-f-]{36}", invalid="That is not a machine ID.", mono=True)
token = pipeup.ask_secret("Bro Signal", "Connect delivery", "Paste the fine-grained token.", accept="Save")
answer = pipeup.ask_pick("BrOS", "Bring your apps back?", "BrOS stopped while GIMP was opening.",
                         [("rest", "All but GIMP"), ("all", "Everything"), ("fresh", "Start fresh")])
pipeup.show_text("Bro Signal", "Report preview", text)
with pipeup.Wait("Steam", "Steam is being set up", "Getting Steam's starter from Valve.") as card:
    card.say(progress=0.4, detail="8 of 20 MB")     # -1 while there is nothing to count
    card.say("Steam needs the internet once.", accept="Try again")
    card.pressed(2)                                 # "accept", "cancel", or None after two seconds
```

- The first three arguments are who is asking (shown small, above), the title, and the question (or the page).
- `ask_line(..., accept="OK", cancel="Cancel", initial="", placeholder="", pattern="", invalid="", mono=False)`
- `ask_secret(..., accept="Save", cancel="Cancel", pattern="", invalid="")`
- `show_text(..., accept="Close")`
- The asks return the trimmed text, or `None` when the person cancels or leaves it blank. `pattern` is matched
  against the whole answer and must be in the common subset of Python and JavaScript regular expressions; check the
  answer again in the caller, as Bro Signal does.
- Every call raises `pipeup.Unavailable` when the card cannot be shown: no Wayland session, no Quickshell, the
  window failing to start within 20 seconds, or dying before an answer. `str()` is a sentence a person can read.
  Turn it into your terminal path; Bro Signal falls back to its terminal prompt or prints the page.

From a shell, call the helper by path (it is not a `bro` move):

```sh
answer=$("$HYPRBRO_ROOT/pipeup/libexec/pipeup" line "Top Shelf" "Rename the shelf" "Pick a new name.")
"$HYPRBRO_ROOT/pipeup/libexec/pipeup" secret "Bro Signal" "Connect delivery" "Paste the token." | consumer
"$HYPRBRO_ROOT/pipeup/libexec/pipeup" pick "BrOS" "Bring your apps back?" "BrOS stopped." all=Everything fresh="Start fresh"
some-report | "$HYPRBRO_ROOT/pipeup/libexec/pipeup" text "Bro Signal" "Report preview"
```

Exit 0 with the answer on stdout, 1 when canceled, 3 when the card cannot be shown (the reason is on stderr),
2 for a usage mistake. `secret` refuses to print onto a terminal; it only writes into a pipe. Keep the secret out of
shell variables and arguments on your side too: pipe it straight into the program that needs it.

## How the secret stays out of sight

- The caller makes a fresh directory under `$XDG_RUNTIME_DIR` (mode 0700), listens on a Unix socket in it, and starts
  `qs -p pipeup/ui/shell.qml` with only the socket's path in `PIPEUP_SOCKET`. The request (title, question, the deck's
  look) goes down that socket; the answer comes back up it. No answer is ever in a command line or an environment.
- The caller accepts the connection only from the exact process it started (`SO_PEERCRED` pid and uid), refuses any
  other, and unlinks the socket and its directory as soon as the dialog connects.
- The dialog process runs with core dumps off (`RLIMIT_CORE` 0, which systemd-coredump honors) and Quickshell's crash
  handler off (`QS_DISABLE_CRASH_HANDLER=1`), so a crash cannot write its memory anywhere.
- The field is a password-mode `TextInput` drawn with transparent ink under the gems: input methods are told it is
  hidden, sensitive and not for prediction, copy and cut are off, and the text is shown only while the eye is held.
  Nothing in the QML prints, logs or stores it. On accept it is sent once, the field is cleared, and the process
  exits about 170 ms later, which ends the only toolkit memory that held it.
- The toolkit's log goes to `$XDG_CACHE_HOME/hyprbro/pipeup/ui.log`, never to the caller's terminal; it carries
  Quickshell's own notes, never what was typed.
- The caller reads the answer into a `bytearray` it zeroes after decoding. Python strings cannot be wiped, so the
  returned `str` lives until the caller drops it; hand it on (Bro Signal pipes it into `secret-tool`'s stdin) and let
  it go.

## Look

A chamfered smoked-glass card (Peace Out's geometry) with the deck's rainbow as a neon edge and an accent halo, a
white-hot beam along the top that grows as the card warms up, and the house scanlines strong for that first moment,
then a hint. Eyebrows and keycaps in Chakra Petch (from `bouncer/fonts`), the deck's UI font for the rest, JetBrains
Mono in the fields and the page. Colors come from the riding deck (`$HYPRBRO_DECK` or
`$XDG_STATE_HOME/hyprbro/deck.json`), with Golden Era's palette when there is none. Less motion (the deck's
`less_motion`, or `HYPRBRO_MOTION=less`) drops the spring, the gem sweep, the shake and the blinking caret.

The card is a layer surface (`bro-pipeup`), centered on the focused output: asks on the overlay layer with the
keyboard held, the page on the top layer. The fragment `24-pipeup.lua` blurs only what is behind the glass body and
turns off the layer animation, since the card animates itself.

## Files

- `lib/pipeup.py`: the caller side (API, socket, process, fallbacks) and the shell entry point.
- `libexec/pipeup`: the shell helper.
- `ui/`: the card (`shell.qml`, `Card`, `Prompt`, `Picker`, `LineField`, `SecretField`, `Reader`, `Viewer`, `NeonButton`, …).
- `assets/`: grain and scanline tiles, generated for Welcome (MIT).
- `hypr/pipeup.lua`, `hooks/install`: the layer rule.

## Testing

```sh
python3 -m unittest discover -s pipeup/test -v         # caller side, with a stand-in for the dialog process
python3 -m unittest discover -s report/test -v         # Bro Signal's flows, including the token's route
pipeup/test/nested.sh OUTDIR 1 && pipeup/test/nested.sh OUTDIR 1.5
```

The unit tests replace `qs` with `test/standin_qs.py`, which speaks the socket protocol and records its argv,
environment and core limit. `nested.sh` opens Bro Signal's real dialogs in a hidden nested Hyprland (Studio's
pattern: a private HOME and runtime dir, the parent output disabled, a headless output), drives them with keys sent
by the nested compositor, checks what came back, and saves a screenshot of each per deck and scale. It takes the
shared nested lock only while the compositor runs.
