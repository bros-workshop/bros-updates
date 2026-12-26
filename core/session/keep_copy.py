"""Keep this copy: one question, then the saved copy of BrOS that runs becomes the one the PC starts.

The notice at sign-in opens this (startup.py). Pipe Up's cards ask, show the work and offer the restart. The work is
keep-copy, run on a terminal of its own that nobody sees: it answers the restore tool's questions, and sudo's one for
the password goes to a card. Without a screen for the cards, keep-copy opens in a real terminal.
"""
import codecs
import errno
from datetime import datetime
import os
from pathlib import Path
import pty
import re
import select
import subprocess
import sys
import termios

HOUSE = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(HOUSE / "pipeup/lib"), str(HOUSE / "core/lib")]
import finish_update
import pipeup

KEEP = Path(__file__).resolve().with_name("keep-copy")
RELEASE = Path("/etc/hyprbro/bros-identity.conf")
STARTED = Path("/sys/firmware/efi/efivars/LoaderEntrySelected-4a67b082-0a4c-41cf-b6c7-440b29bb8c4f")
PASSWORD = "@password: "
WORKING = "Keeping this copy…"  # keep-copy says it once sudo let it in
ANSWERS = (  # the end of what the restore tool asks, and what to type
    (r"\[r/l/c\]:", "r"),
    (r"Description for backup [^\n]*:", ""),
    (r"Reboot now\? [^\n]*:", "n"),
    (r"Press Enter to exit:", ""),
)
QUIET = 60  # seconds at a question nobody here knows
ASK_ALWAYS = 10 ** 6  # seconds: until somebody answers


class Canceled(Exception):
    pass


def started_from():
    """When this copy was made, in the name of the menu entry that started it. None if that says something else."""
    try:
        number = re.search(r"/\.snapshots/([1-9][0-9]*)/snapshot", Path("/proc/cmdline").read_text())[1]
        entry = STARTED.read_bytes()[4:].decode("utf-16-le")
        made = re.search(rf"\.{number}-+(\d{{4}}-\d\d-\d\d-\d\d-\d\d-\d\d)", entry)[1]
        return datetime.strptime(made, "%Y-%m-%d-%H-%M-%S")
    except (OSError, ValueError, TypeError):
        return None


def name():
    """BrOS 12.4, from Friday, December 25, 3:58 AM"""
    try:
        version = re.search(r"^BROS_VERSION=(\S+)$", RELEASE.read_text(), re.MULTILINE)[1]
        said = "BrOS " + re.sub(r"^20\d\d\.(?=\d+\.)", "", version)
    except (OSError, TypeError):
        said = "BrOS"
    made = started_from()
    return said + (f", from {made:%A, %B} {made.day}, {made.hour % 12 or 12}:{made:%M %p}" if made else "")


def keep(password, working, quiet=QUIET):
    """Run keep-copy. PASSWORD(again) gives the password or None, WORKING() is called when it was right.

    True when the copy is on the drive. Raises Canceled when nobody gives the password."""
    pid, terminal = pty.fork()
    if not pid:
        settings = termios.tcgetattr(0)
        settings[3] &= ~termios.ECHO  # what is typed here, the password too, never comes back into the log
        termios.tcsetattr(0, termios.TCSANOW, settings)
        os.execve(KEEP, [KEEP], os.environ | {"TERM": "dumb", "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8", "LANGUAGE": "",
                                              "SUDO_PROMPT": PASSWORD})
    decoder, said, answered, asked = codecs.getincrementaldecoder("utf-8")("replace"), "", 0, False
    try:
        while True:
            ready = select.select([terminal], [], [], quiet)[0]
            fresh = said[answered:]
            if not ready:
                if fresh.rpartition("\n")[2].strip():
                    break  # it waits for an answer, and this has none
                continue
            try:
                data = os.read(terminal, 4096)
            except OSError as error:
                if error.errno != errno.EIO:
                    raise
                break  # it ended
            if not data:
                break
            said += re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", decoder.decode(data))
            fresh = said[answered:]
            if fresh.endswith(PASSWORD):
                answer = password(asked)
                asked = True
                if answer is None:
                    raise Canceled
            elif found := [text for ending, text in ANSWERS if re.search(ending + r"\s*\Z", fresh)]:
                answer = found[0]
            else:
                if working and WORKING in said:
                    working()
                    working = None
                continue
            answered = len(said)
            os.write(terminal, answer.encode() + b"\n")
    finally:
        os.close(terminal)
        status = os.waitpid(pid, 0)[1]
        try:
            log = Path(os.environ.get("HYPRBRO_STATE") or Path.home() / ".local/state/hyprbro") / "keep-copy.log"
            log.write_text(said)
        except OSError:
            pass
    return status == 0 and "Restore complete" in said


def ask_password(again):
    return pipeup.ask_secret("BrOS", "That’s not your password" if again else "Your password",
                             "Try it again." if again else "BrOS needs it to put this copy on the drive.",
                             accept="Continue", cancel="Not now")


class Work:
    """The card while the copy is put on the drive. It appears when the password was right, and shows the end too."""
    card = None

    def __call__(self):
        card = pipeup.Wait("BrOS", "Keeping this copy", "Leave your PC on.", cancel="")
        try:
            self.card = card.__enter__()
        except pipeup.Unavailable:
            pass  # the work goes on without it

    def end(self, title, prompt, accept, cancel):
        if self.card and self.card.pressed():  # it's gone, whoever took it away
            self.close()
        if not self.card:
            self()
        if not self.card:
            return False
        self.card.say(prompt, title=title, accept=accept, cancel=cancel)
        try:
            return self.card.pressed(ASK_ALWAYS) == "accept"
        finally:
            self.close()

    def close(self):
        if self.card:
            self.card.__exit__(None, None, None)
            self.card = None


def main():
    with pipeup.Wait("BrOS", "Keep this copy?", f"{name()}.\nYour PC starts with it from now on. Apps and updates since "
                     "then go away.", accept="Keep this copy") as card:
        if card.pressed(ASK_ALWAYS) != "accept":
            return
    while True:
        work = Work()
        try:
            kept = keep(ask_password, work)
        except Canceled:
            work.close()
            return
        if kept:
            done = finish_update.WORDS["full"]
            if work.end("This copy stays", done["finish"], done["button"], "Later"):
                os.execv(HOUSE / "bin/bro", ["bro", *done["run"]])
            return
        if not work.end("BrOS couldn’t keep this copy", "It’s here until you restart. After that, pick it under Earlier "
                        "versions in the startup menu.", "Try again", "Close"):
            return


if __name__ == "__main__":
    try:
        main()
    except pipeup.Unavailable:
        subprocess.run(["/usr/bin/kitty", "-e", KEEP])
