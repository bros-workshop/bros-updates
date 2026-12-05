"""Graphical reader for the Bro Signal preview and maintainer inbox."""

from pathlib import Path
import subprocess
import sys


BRO = Path(__file__).resolve().parents[2] / "bin" / "bro"
TITLES = {"preview": "Bro Signal · Report preview", "list": "Bro Signal · Maintainer inbox",
          "show": "Bro Signal · Machine report summary"}


def zenity(*args, text=None):
    return subprocess.run(["zenity", *args], input=text, capture_output=True, text=True,
                          errors="replace", check=False)


def open_dialog(command, report_id=None):
    """Show command output, prompting for a machine ID for inbox lookups."""
    try:
        if command == "show" and report_id is None:
            entry = zenity("--entry", "--title=Bro Signal", "--text=Paste a machine ID from the maintainer inbox.")
            if entry.returncode == 1:
                return 0
            if entry.returncode != 0:
                raise ValueError("Could not open the machine ID prompt.")
            report_id = entry.stdout.strip()
        argv = [str(BRO), "signal", command]
        if report_id is not None:
            argv.extend(["--", report_id])
        result = subprocess.run(argv, capture_output=True, text=True, errors="replace",
                                timeout=40, check=False)
        if result.returncode:
            raise ValueError(result.stderr.strip() or result.stdout.strip() or "Report unavailable.")
        title = TITLES[command]
        text = result.stdout.rstrip() or "No reports found."
        dialog = zenity("--text-info", f"--title={title}", "--width=740", "--height=570",
                        "--font=monospace 11", "--ok-label=Close", text=text + "\n")
        if dialog.returncode not in (0, 1):
            raise ValueError("Could not open the report reader.")
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        print(f"Bro Signal: {exc}", file=sys.stderr)
        return 1
    return 0


def prompt_token(prompt):
    """Read a masked token directly from a local dialog."""
    result = zenity("--entry", "--hide-text", "--title=Connect Bro Signal", f"--text={prompt}")
    if result.returncode == 1:
        return None
    if result.returncode != 0:
        raise ValueError("Could not open the GitHub token prompt.")
    return result.stdout.strip() or None
