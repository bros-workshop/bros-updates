"""Collect bounded, reviewable diagnostics on explicit request."""
import json
import os
from pathlib import Path
import re
import subprocess

from store import MAX_DIAGNOSTICS

ROOT = Path(__file__).resolve().parents[2]
SECRET = re.compile(
    r"(?im)(?:github_pat_[a-z0-9_]{10,}|gh[pousr]_[a-z0-9]{10,}|sk-[a-z0-9_-]{12,}|"
    r"\b(?:password|passwd|secret|token|api[_ -]?key|authorization|cookie)[\x22\x27]?\s*[:=].*$|"
    r"\b(?:bearer|basic)\s+[a-z0-9+/=._-]{6,})"
)
PATH = re.compile(  # What people name themselves may have spaces, so there it runs to the last folder or file ending.
    r"(?<![A-Za-z0-9])/(?:(?:home|media|mnt|run/media)/[^<>\x22\x27,;:)\n]*(?:/|\.[a-z0-9]{1,5}\b)[^\s<>\x22\x27,;:)]*|"
    r"(?:[^\s<>\x22\x27,;:)]+)(?:/[^\s<>\x22\x27,;:)]+)*)"
)
ADDRESS = re.compile(
    r"(?i)\b(?:[\w.%+-]+@[\w.-]+\.[a-z]{2,}\b|(?:\d{1,3}\.){3}\d{1,3}\b|(?:[a-f0-9]{1,4}:){3,7}[a-f0-9]{1,4}\b|"
    r"[a-f0-9]{1,4}(?::[a-f0-9]{1,4})*::(?:[a-f0-9]{1,4}\b:?)*)"
)
URL = re.compile(r"(?i)\b(?:https?|ftp|ssh|file)://[^\s<>\x22\x27]+")


def scrub(text):
    text = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", text)
    text = "".join(c for c in text if c in "\n\t" or not (ord(c) < 32 or 127 <= ord(c) < 160))
    text = re.sub(r"-----BEGIN [^-\n]+-----.*?-----END [^-\n]+-----", "[redacted block]", text, flags=re.S)
    text = SECRET.sub("[redacted secret]", text)
    text = URL.sub("[redacted URL]", text)
    text = PATH.sub("[redacted path]", text)
    return ADDRESS.sub("[redacted address]", text)


def command(args, *, limit, timeout):
    # Read only a fixed number of bytes even if an installed diagnostic prints an enormous line.
    from selectors import DefaultSelector, EVENT_READ
    from time import monotonic
    data = bytearray()
    try:
        with subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, start_new_session=True,
                              env=os.environ | {"HYPRBRO_DESKTOP_NOTICE": "0"}) as process, DefaultSelector() as ready:
            ready.register(process.stdout, EVENT_READ)
            end = monotonic() + timeout
            try:
                while len(data) < limit and ready.select(max(0, end - monotonic())) and monotonic() < end:
                    chunk = os.read(process.stdout.fileno(), min(4096, limit - len(data)))
                    if not chunk:
                        break
                    data.extend(chunk)
            finally:
                if process.poll() is None:
                    try:
                        os.killpg(process.pid, 9)
                    except ProcessLookupError:
                        pass
    except OSError:
        return ""
    return data.decode("utf-8", "replace").strip()


UNITS = {
    "general": ("hyprbro-guard.service",),
    "steam": (),
    "nvidia": (),
    "update": ("hyprbro-update.service",),
    "service": ("hyprbro-fluid.service", "hyprbro-roam.service", "hyprbro-boombox.service"),
}


def collect(category):
    from preview import _directories, _hardware, _undo_failure
    config = Path(os.environ.get("HYPRBRO_CONFIG") or
                  Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "hyprbro")
    hardware = _hardware(config)
    hardware = {key: hardware[key] for key in ("cpu", "gpus", "sound") if key in hardware}
    version = command([ROOT / "bin/bro", "--version"], limit=512, timeout=4)
    doctor = command([ROOT / "bin/bro", "doctor"], limit=22_000, timeout=35)
    flags = ["--since=-2h", "--no-pager", "--quiet", "-o", "cat", "-n", "30"]
    if os.environ.get("HYPRBRO_NO_LIVE") == "1":
        logs = ""
    elif category == "nvidia":
        logs = command(["journalctl", "-k", *flags, "--grep", "NVRM|nvidia|nouveau|i915"],
                       limit=8000, timeout=5)
    elif category == "steam":
        logs = command(["journalctl", "--user", *flags, "_COMM=steam"], limit=8000, timeout=5)
    else:
        args = [arg for unit in UNITS[category] for arg in ("-u", unit)]
        logs = command(["journalctl", "--user", *flags, *args], limit=8000, timeout=5)
    undo = _undo_failure(_directories()[1]) if category == "update" else {}
    reason = undo.get("detail")
    result = "\n\n".join((
        "BrOS version\n" + (version or "Unavailable"),
        "Hardware summary\n" + json.dumps(hardware, indent=2),
        *(["Last failed update undo (past seven days)\n" + reason[-8192:]] if isinstance(reason, str) else []),
        "bro doctor\n" + (doctor or "Unavailable"),
        "Selected log messages from the past two hours\n" + (logs or "No matching messages available"),
    ))
    return scrub(result).encode()[:MAX_DIAGNOSTICS].decode("utf-8", "ignore")
