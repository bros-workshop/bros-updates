"""Choosing the Android phone whose notices show up here. notices/android.c does the rest."""
import os
from pathlib import Path
import re
import secrets
import subprocess

STORE = "https://play.google.com/store/apps/details?id=org.kde.kdeconnect_tp"


def make_key(path, name):
    """This PC's own key. The phone remembers it, and only its owner can read it here."""
    path = Path(path)
    fresh = path.with_name(path.name + ".new")
    fresh.unlink(missing_ok=True)
    os.close(os.open(fresh, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
    made = subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-noenc", "-days", "3650",
                           "-subj", f"/O=KDE/OU=KDE Connect/CN={name}", "-keyout", "-"], stdin=subprocess.DEVNULL,
                          capture_output=True, check=True, timeout=20)
    fresh.write_bytes(made.stdout)
    os.replace(fresh, path)


def choose(home, address):
    """Remember where the phone is. A phone that paired before stays paired."""
    home = Path(home)
    home.mkdir(parents=True, exist_ok=True, mode=0o700)
    if not (home / "key.pem").exists():
        make_key(home / "key.pem", secrets.token_hex(16))
    (home / "address").write_text(address + "\n")


def answer(home, word):
    """What the person said in Phone: the eight letters they saw on both, or "no". The helper compares them with its own."""
    if re.fullmatch("[0-9A-F]{4} [0-9A-F]{4}|no", word):
        fresh = Path(home) / "answer.new"
        fresh.write_text(word + "\n")
        os.replace(fresh, Path(home) / "answer")


def forget(home):
    for name in ("print", "address", "key.pem", "answer"):
        (Path(home) / name).unlink(missing_ok=True)
