"""Bro Signal's dialogs: the report preview, the maintainer inbox and the token prompt, drawn by Pipe Up (pipeup/)."""

from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "pipeup" / "lib"))
import pipeup  # noqa: E402
from pipeup import Unavailable  # noqa: E402,F401  (callers catch report_dialog.Unavailable)
from signal_cli import UUID4  # noqa: E402
from transport import TOKEN_PATTERN  # noqa: E402

BRO = ROOT / "bin" / "bro"
SOURCE = "Bro Signal"
TITLES = {"preview": "Report preview", "list": "Maintainer inbox", "show": "Machine report"}


def ask_machine_id():
    """The machine ID to open, or None if the person cancels. Raises Unavailable when no dialog can be shown."""
    return pipeup.ask_line(
        SOURCE, "Open a machine report", "Paste a machine ID from the maintainer inbox.",
        accept="Open", placeholder="00000000-0000-4000-8000-000000000000", pattern=UUID4.pattern,
        invalid="A machine ID is five groups of lowercase hex, as the inbox lists them.", mono=True,
    )


def prompt_token(prompt):
    """The token from a masked dialog, or None if the person cancels. Raises Unavailable when no dialog can be shown.

    The token travels only over Pipe Up's private socket into this process; see pipeup/README.md."""
    return pipeup.ask_secret(
        SOURCE, "Connect delivery", prompt, accept="Save", pattern=TOKEN_PATTERN.pattern,
        invalid="That is not a fine-grained token. Those start with github_pat_.",
    )


def open_dialog(command, report_id=None):
    """Show a command's output in the viewer, asking for a machine ID first for an inbox lookup without one.

    When no dialog can be shown, a terminal gets the terminal path instead (the same prompt and text)."""
    try:
        if command == "show" and report_id is None:
            try:
                report_id = ask_machine_id()
            except Unavailable:
                if not sys.stdin.isatty():
                    raise
                report_id = input("Machine ID from the maintainer inbox: ").strip() or None
            if report_id is None:
                return 0
            if UUID4.fullmatch(report_id) is None:
                raise ValueError("Enter a machine ID from bro signal list.")
        text = signal_output(command, report_id)
        try:
            pipeup.show_text(SOURCE, TITLES[command], text + "\n")
        except Unavailable:
            if not sys.stdout.isatty():
                raise
            print(text)
    except Unavailable as exc:
        spoken = "bro signal show ID" if command == "show" else f"bro signal {command}"
        print(f"Bro Signal: {exc} Run {spoken} in a terminal to read it there.", file=sys.stderr)
        return 1
    except (OSError, ValueError, EOFError, subprocess.TimeoutExpired) as exc:
        print(f"Bro Signal: {exc}", file=sys.stderr)
        return 1
    return 0


def signal_output(command, report_id=None):
    argv = [str(BRO), "signal", command]
    if report_id is not None:
        argv.extend(["--", report_id])
    result = subprocess.run(argv, capture_output=True, text=True, errors="replace", timeout=40, check=False)
    if result.returncode:
        raise ValueError(result.stderr.strip() or result.stdout.strip() or "Report unavailable.")
    return result.stdout.rstrip() or "No reports found."
