"""Pipe Up: BrOS's own dialogs. Ask a person for a line of text or a secret, or show them a block of text.

    import pipeup
    machine = pipeup.ask_line("Bro Signal", "Open a machine report", "Paste a machine ID from the maintainer inbox.")
    token = pipeup.ask_secret("Bro Signal", "Connect delivery", "Paste the fine-grained token.")
    pipeup.show_text("Bro Signal", "Report preview", text)

Each call blocks until the person answers. The asks return the text, or None when the person cancels (Escape, the
Cancel button, or the compositor closing the card). Every call raises `Unavailable` with a sentence a person can read
when the dialog cannot be shown (no Wayland session, no Quickshell, the window failing to start or dying); callers
turn that into their terminal path.

How it works: the card is a Quickshell layer surface drawn in the riding deck's palette (`ui/`). The request and
the answer travel over one Unix stream socket in a fresh 0700 directory under XDG_RUNTIME_DIR. The socket is
unlinked as soon as the dialog process connects, and the connection is accepted only from the exact process this
module started (SO_PEERCRED). Nothing secret is ever put in a command line, an environment variable, a file or a
log: the answer exists in the dialog's memory and in this pipe, nowhere else.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import resource
import selectors
import shutil
import signal
import socket
import stat
import struct
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]
UI = ROOT / "pipeup" / "ui"
STARTUP_SECONDS = 20          # a cold Quickshell start on a busy machine; normally about half a second
ANSWER_LIMIT = 64 * 1024      # nobody types more than this into one line
TEXT_LIMIT = 4 * 1024 * 1024  # a viewer page; longer text is cut with a note saying so
DEFAULT_PALETTE = {
    "bg": "#0b0d12", "surface": "#161a22", "fg": "#e8ecf4", "muted": "#8b93a7", "accent": "#38d9de",
    "accent2": "#b669ff", "good": "#45da72", "warn": "#ffdf44", "bad": "#ff4545",
    "rainbow": ["#ff4545", "#ff922b", "#ffdf44", "#45da72", "#38d9de", "#5185ff", "#b669ff"],
}
QUIET_EXITS = {0, -signal.SIGTERM, -signal.SIGINT, -signal.SIGHUP}


class Unavailable(RuntimeError):
    """The dialog could not be shown, or stopped before the person answered. str() is a readable sentence."""


def ask_line(source, title, prompt, *, accept="OK", cancel="Cancel", initial="", placeholder="", pattern="",
             invalid="", mono=False):
    """Ask for one line of text. Returns the trimmed text, or None if the person cancels.

    `pattern` is an optional regular expression (the common subset of Python and JavaScript) the whole answer must
    match before Enter accepts it; `invalid` is the sentence shown under the field while it does not."""
    return _ask("line", source, title, prompt, accept=accept, cancel=cancel, initial=initial,
                placeholder=placeholder, pattern=pattern, invalid=invalid, mono=bool(mono))


def ask_secret(source, title, prompt, *, accept="Save", cancel="Cancel", pattern="", invalid=""):
    """Ask for a secret in a masked field (held reveal). Returns the trimmed secret, or None if the person cancels.

    The secret reaches this process only over the private socket; see the module notes."""
    return _ask("secret", source, title, prompt, accept=accept, cancel=cancel, pattern=pattern, invalid=invalid,
                mono=True)


def show_text(source, title, text, *, accept="Close"):
    """Show a block of text, read-only, selectable and copyable, until the person closes it."""
    text = str(text)
    if len(text) > TEXT_LIMIT:
        text = text[:TEXT_LIMIT] + "\n\n[Pipe Up showed the first 4 MiB of this text; the rest was left out.]\n"
    _run(_request("text", source, title, "", text=text, accept=accept, cancel=""))


def ticket(title, **fields):
    """Run one ticket screen and return the chosen action with its form values."""
    reply = _run(_request("ticket", "BrOS Support", title, "", **fields))
    if reply is None:
        return None
    try:
        value = json.loads(reply)
    except ValueError:
        raise Unavailable("The ticket dialog sent an invalid reply.") from None
    if not isinstance(value, dict):
        raise Unavailable("The ticket dialog sent an invalid reply.")
    return value


def _ask(kind, source, title, prompt, **fields):
    reply = _run(_request(kind, source, title, prompt, **fields))
    if reply is None:
        return None
    value = reply.strip()
    return value or None


def _request(kind, source, title, prompt, **fields):
    for name, value in (("source", source), ("title", title), ("prompt", prompt)):
        if not isinstance(value, str):
            raise TypeError(f"pipeup: {name} must be text")
    palette, font, calm = _look()
    return {"version": 1, "kind": kind, "source": source, "title": title, "prompt": prompt, "palette": palette,
            "font": font, "calm": calm, "root": str(ROOT), **{k: v for k, v in fields.items() if v is not None}}


# -------------------------------------------------------------------------------------------------- the deck's look
def _home():
    return Path(os.environ.get("HOME") or Path.home())


def _xdg(name, fallback):
    value = os.environ.get(name, "")
    return Path(value) if value.startswith("/") else _home() / fallback


def _deck():
    path = os.environ.get("HYPRBRO_DECK")
    if not path:
        state = os.environ.get("HYPRBRO_STATE") or _xdg("XDG_STATE_HOME", ".local/state") / "hyprbro"
        path = Path(state) / "deck.json"
    try:
        with open(path, encoding="utf-8") as handle:
            deck = json.load(handle)
    except (OSError, ValueError):
        return {}
    return deck if isinstance(deck, dict) else {}


def _look():
    deck = _deck()
    palette = dict(DEFAULT_PALETTE)
    given = deck.get("palette")
    if isinstance(given, dict):
        for key, value in given.items():
            if key == "rainbow":
                if isinstance(value, list) and value and all(isinstance(c, str) for c in value):
                    palette[key] = value
            elif key in palette and isinstance(value, str):
                palette[key] = value
    font = (deck.get("fit") or {}).get("font_ui") if isinstance(deck.get("fit"), dict) else None
    font = font if isinstance(font, str) and font else "Inter"
    family, _, size = font.rpartition(" ")
    font = family if family and size.isdigit() else font
    motion = os.environ.get("HYPRBRO_MOTION")
    resolved = deck.get("_resolved") if isinstance(deck.get("_resolved"), dict) else {}
    calm = motion == "less" or (motion != "full" and resolved.get("less_motion") is True)
    return palette, font, calm


# -------------------------------------------------------------------------------------------------- the dialog run
def _runtime_dir():
    value = os.environ.get("XDG_RUNTIME_DIR", "")
    if not value.startswith("/"):
        raise Unavailable("There is no desktop session here (XDG_RUNTIME_DIR is not set).")
    try:
        info = os.stat(value)
    except OSError:
        raise Unavailable("The session's runtime directory is missing.") from None
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise Unavailable("The session's runtime directory is not private to you.")
    return value


def _wayland(runtime):
    display = os.environ.get("WAYLAND_DISPLAY", "")
    if not display:
        raise Unavailable("There is no Wayland session to show the dialog in.")
    path = display if display.startswith("/") else os.path.join(runtime, display)
    try:
        if not stat.S_ISSOCK(os.stat(path).st_mode):
            raise OSError
    except OSError:
        raise Unavailable("The Wayland session's socket is missing.") from None


def _log_path():
    directory = _xdg("XDG_CACHE_HOME", ".cache") / "hyprbro" / "pipeup"
    try:
        directory.mkdir(parents=True, exist_ok=True)
        return directory / "ui.log"
    except OSError:
        return Path(os.devnull)


def _no_core_dump():
    # The dialog may hold a secret: a crash must not write its memory anywhere (systemd-coredump honors this limit).
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))


def _run(request):
    """Show one dialog. Returns the accepted text (a str, '' for the viewer) or None on cancel."""
    runtime = _runtime_dir()
    _wayland(runtime)
    program = shutil.which("qs")
    if program is None:
        raise Unavailable("Quickshell (qs) is not installed, so the dialog cannot be drawn.")
    payload = (json.dumps(request, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8", "replace")
    directory = tempfile.mkdtemp(prefix="pipeup-", dir=runtime)
    path = os.path.join(directory, "s")
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM | socket.SOCK_CLOEXEC)
    process = connection = None
    log = None
    try:
        listener.bind(path)
        listener.listen(1)
        env = dict(os.environ, PIPEUP_SOCKET=path, QS_DISABLE_CRASH_HANDLER="1", QS_DISABLE_FILE_WATCHER="1",
                   QS_NO_RELOAD_POPUP="1")
        log_path = _log_path()
        log = open(log_path, "wb")
        try:
            process = subprocess.Popen([program, "-p", str(UI / "shell.qml")], env=env, stdin=subprocess.DEVNULL,
                                       stdout=log, stderr=subprocess.STDOUT, preexec_fn=_no_core_dump)
        except OSError as exc:
            raise Unavailable(f"The dialog could not start: {exc.strerror or exc}.") from None
        connection = _accept(listener, process, log_path)
        # Connected: nobody else may reach this conversation, so the rendezvous point goes away now.
        _remove(path, directory)
        connection.sendall(payload)
        answer = _receive(connection)
        return _finish(answer, process, log_path)
    finally:
        if connection is not None:
            connection.close()
        listener.close()
        _remove(path, directory)
        if process is not None and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        if log is not None:
            log.close()


def _remove(path, directory):
    for remove in (lambda: os.unlink(path), lambda: os.rmdir(directory)):
        try:
            remove()
        except FileNotFoundError:
            pass
        except OSError:
            pass


def _accept(listener, process, log_path):
    deadline = time.monotonic() + STARTUP_SECONDS
    listener.setblocking(False)
    with selectors.DefaultSelector() as selector:
        selector.register(listener, selectors.EVENT_READ)
        while True:
            if process.poll() is not None:
                raise Unavailable(f"The dialog window could not open (its log: {log_path}).")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise Unavailable(f"The dialog window did not open in time (its log: {log_path}).")
            if not selector.select(min(remaining, 0.1)):
                continue
            try:
                connection, _ = listener.accept()
            except BlockingIOError:
                continue
            pid, uid, _ = struct.unpack("3i", connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED,
                                                                    struct.calcsize("3i")))
            if pid == process.pid and uid == os.getuid():
                connection.setblocking(True)
                return connection
            # Someone else found the socket in our private directory: refuse them and keep waiting for ours.
            connection.close()


def _receive(connection):
    """Read the dialog's one answer line. The bytes live in a bytearray that is zeroed after decoding."""
    buffer = bytearray()
    try:
        while b"\n" not in buffer:
            chunk = connection.recv(4096)
            if not chunk:
                return None
            buffer += chunk
            if len(buffer) > ANSWER_LIMIT:
                raise Unavailable("The dialog sent an answer that is too long.")
        line = bytes(buffer[:buffer.index(b"\n")])
        try:
            answer = json.loads(line)
        except ValueError:
            raise Unavailable("The dialog sent an answer that could not be read.") from None
        finally:
            line = None
        return answer if isinstance(answer, dict) else {}
    finally:
        buffer[:] = bytes(len(buffer))


def _finish(answer, process, log_path):
    try:
        status = process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.terminate()
        status = 0
    if answer is None:
        # No answer line: the card went away (closed by the compositor or a signal) or the toolkit died.
        if status in QUIET_EXITS:
            return None
        raise Unavailable(f"The dialog stopped unexpectedly (its log: {log_path}).")
    kind = answer.get("answer")
    if kind == "cancel":
        return None
    if kind == "accept":
        value = answer.get("value", "")
        return value if isinstance(value, str) else ""
    if kind == "error":
        raise Unavailable(str(answer.get("message") or "The dialog could not be drawn."))
    raise Unavailable("The dialog sent an answer that could not be read.")


# -------------------------------------------------------------------------------------------------- shell callers
USAGE = """usage: pipeup line SOURCE TITLE PROMPT      prints the line; exit 1 when canceled
       pipeup secret SOURCE TITLE PROMPT    prints the secret to a pipe (never a terminal); exit 1 when canceled
       pipeup text SOURCE TITLE < FILE      shows the text until closed
exit 3 when the dialog cannot be shown (the reason is on stderr)"""


def main(argv):
    if len(argv) < 3 or argv[0] not in {"line", "secret", "text"} or len(argv) != (3 if argv[0] == "text" else 4):
        print(USAGE, file=sys.stderr)
        return 2
    kind, source, title = argv[:3]
    if kind == "secret" and os.isatty(sys.stdout.fileno()):
        print("pipeup: a secret is printed only into a pipe, never onto a terminal.", file=sys.stderr)
        return 2
    try:
        if kind == "text":
            show_text(source, title, sys.stdin.read())
            return 0
        value = (ask_line if kind == "line" else ask_secret)(source, title, argv[3])
    except Unavailable as exc:
        print(f"pipeup: {exc}", file=sys.stderr)
        return 3
    if value is None:
        return 1
    sys.stdout.write(value + "\n")
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
