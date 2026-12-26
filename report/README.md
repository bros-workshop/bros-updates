# Bro Signal

Open **Toggles → Bro Signal → Read the local preview**, or run `bro signal preview`. The preview shows the issue body. Reports use an installation-specific random ID. Name sharing is separately controlled with `bro signal name on` and `bro signal name off`.

Use `bro signal on` to allow reporting and `bro signal off` to withdraw permission. `bro signal status` shows the local settings and delivery status. `bro signal now` requests a delivery. A credential in the desktop keyring gives access to one private repository dedicated to this installation. The owner can revoke it from GitHub. See enrollment and owner setup.

The hardware section uses Spotter's saved rig, local disk sizes and the sound chip: its model, how its sockets are wired, which of the kernel's corrections it got, and what the sockets feel right now. That is what a microphone nobody hears needs, and nothing is recorded. A missing rig or unavailable probe leaves fields unavailable. The collector selects public command words and fixed diagnostic fields from BrOS records. Recent crash evidence includes dates, signals and recognizable stack modules from eligible processes. The doctor section reports check names and statuses. The preview omits raw diagnostic messages and memory dumps.

For maintainers, `bro signal list` lists enrolled machine IDs and `bro signal show ID` summarizes reports in that machine's repository. Sign in to GitHub CLI as a maintainer on the reading machine. The participant needs a desktop keyring for sending.

The preview, the maintainer inbox, the machine ID prompt and the token prompt open as BrOS dialogs drawn by [Pipe Up](../pipeup/README.md), in the riding deck's colors. The token travels from Pipe Up's masked field to this process over a private pipe and from here only to the keyring's standard input. When no dialog can be shown (no desktop session), a terminal gets the same prompt or text instead.

## One-time support tickets

Say `bro report a problem` or open **SUPER+X → Report a problem**. Saved tickets stay local until you export or separately queue one for your own private ticket repository. See [BrOS support tickets](TICKETS.md) for enrollment and the maintainer intake.

## Local verification

From the checkout in a disposable home with all XDG directories isolated, run:

```bash
PYTHONPATH=report/lib python3 -m unittest discover -s report/test -v
bin/bro lingo check
bin/bro welcome check
bin/bro studio check
```

The delivery tests use substitutes for GitHub and the keyring. See the component report for tested behavior and outstanding release gates.
