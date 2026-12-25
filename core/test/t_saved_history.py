#!/usr/bin/env python3
"""The key to the shell's saved history: copied from an open keyring, never asked for, and no history left behind."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BOX = Path(tempfile.mkdtemp(prefix="saved-history."))
BUS = Path(tempfile.mkdtemp(prefix="bus.", dir="/tmp")) / "bus"  # a socket's path has room for 107 letters
os.environ.update(HOME=str(BOX), XDG_STATE_HOME=f"{BOX}/state", XDG_CACHE_HOME=f"{BOX}/cache", XDG_CONFIG_HOME=f"{BOX}/config",
                  DBUS_SESSION_BUS_ADDRESS=f"unix:path={BUS}")
sys.path.insert(0, str(ROOT / "core/session"))
import saved_history as h

OLD = bytes(range(32))
KEYRING = """
import sys, time
from gi.repository import Gio, GLib
mode, key, asked = sys.argv[1], bytes.fromhex(sys.argv[2]), sys.argv[3]
info = Gio.DBusNodeInfo.new_for_xml('''<node><interface name="org.freedesktop.Secret.Service">
<method name="SearchItems"><arg type="a{ss}" direction="in"/><arg type="ao" direction="out"/><arg type="ao" direction="out"/></method>
<method name="OpenSession"><arg type="s" direction="in"/><arg type="v" direction="in"/><arg type="v" direction="out"/><arg type="o" direction="out"/></method>
<method name="Unlock"><arg type="ao" direction="in"/><arg type="ao" direction="out"/><arg type="o" direction="out"/></method></interface>
<interface name="org.freedesktop.Secret.Item"><method name="GetSecret"><arg type="o" direction="in"/><arg type="(oayays)" direction="out"/></method></interface></node>''')
def called(bus, sender, path, interface, method, arguments, answer):
    if mode == "silent":
        return
    if method == "SearchItems":
        answer.return_value(GLib.Variant("(aoao)", (["/i"], []) if mode == "open" else ([], ["/i"])))
    elif method == "OpenSession":
        answer.return_value(GLib.Variant("(vo)", (GLib.Variant("s", ""), "/s")))
    elif method == "GetSecret" and mode == "open":
        answer.return_value(GLib.Variant("((oayays))", (("/s", b"", key, "text/plain"),)))
    else:
        open(asked, "w").write(method)
        answer.return_dbus_error("org.freedesktop.Secret.Error.IsLocked", "closed")
bus = Gio.bus_get_sync(Gio.BusType.SESSION)
for path, interface in (("/org/freedesktop/secrets", info.interfaces[0]), ("/i", info.interfaces[1])):
    bus.register_object(path, interface, called, None, None)
bus.call_sync("org.freedesktop.DBus", "/", "org.freedesktop.DBus", "RequestName", GLib.Variant("(su)", ("org.freedesktop.secrets", 0)), None, 0, 2000, None)
print("up", flush=True)
GLib.MainLoop().run()
"""


class Keyring:
    def __init__(self, mode):
        self.mode = mode

    def __enter__(self):
        self.process = subprocess.Popen([sys.executable, "-c", KEYRING, self.mode, OLD.hex(), f"{BOX}/asked"], stdout=subprocess.PIPE, text=True)
        assert self.process.stdout.readline() == "up\n"

    def __exit__(self, *_):
        self.process.kill()
        self.process.wait()


def fresh():
    for folder in ("state", "cache"):
        subprocess.run(["rm", "-rf", "--", BOX / folder], check=True)
    h.private(h.STATE)


def clip(key, name, at, pinned=False):
    h.seal(h.STATE, f"clipboard/entries/{name}.enc", key, name.encode())
    return {"id": name, "captured_at_ms": at, "pinned": pinned}


def note(name, number, at):
    return {"notification": {"id": number, "summary": name, "app_name": "Mail", "received_wall_ms": at}, "event_serial": number}


def history(key, clips, notes):
    h.seal(h.STATE, h.INDEX, key, json.dumps({"entries": clips}).encode())
    h.seal(h.STATE, h.NOTES, key, json.dumps({"version": 3, "next_id": len(notes) + 1, "change_serial": 9, "entries": notes}).encode())


def said(key):
    clips = h.entries(h.STATE, h.INDEX, key)["entries"]
    assert all(h.unseal(h.STATE, f"clipboard/entries/{c['id']}.enc", key) == c["id"].encode() for c in clips)
    notes = h.entries(h.STATE, h.NOTES, key)["entries"]
    numbers = [n["notification"]["id"] for n in notes]
    assert len(set(numbers)) == len(numbers)
    return [c["id"] for c in clips], [n["notification"]["summary"] for n in notes]


def mode(path):
    return path.stat().st_mode & 0o777


def main():
    # The shell must still seal its files the way the helper opens them. A published release carries the shell's source as a file beside it.
    if (ROOT / "qoopa/src").is_dir():
        sources = "".join(p.read_text() for p in (ROOT / "qoopa/src").rglob("*.cpp")) + (ROOT / "qoopa/src/security/encrypted_file_store.h").read_text()
        for _, purpose, _ in h.SEALS.values():
            assert f'"{purpose.decode()}"' in sources, purpose
        assert '"clipboard-payload-v1"' in sources and '"notification-image-v1"' in sources
        assert "EncryptedFileFormatVersion = 1;" in sources and "EncryptedFileAlgorithmXChaCha20Poly1305 = 1;" in sources

    # No keyring at all: a key appears once and stays.
    fresh()
    h.ready()
    first = h.read_key()
    assert len(first) == 32 and mode(h.KEY) == 0o600 and mode(h.STATE) == 0o700
    h.ready()
    assert h.read_key() == first and h.write_key(OLD) == first and [p.name for p in h.STATE.iterdir()] == ["storage.key"]

    # An open keyring: the same key, and the history stays where it is.
    fresh()
    history(OLD, [clip(OLD, "a", 1)], [note("mail", 1, 1)])
    with Keyring("open"):
        h.look()
    assert h.read_key() == OLD and said(OLD) == (["a"], ["mail"])

    # A closed one: no question, a new start, and the old history back when it opens.
    fresh()
    history(OLD, [clip(OLD, "pin", 1, True), clip(OLD, "b", 5), clip(OLD, "a", 2)], [note("mail", 1, 1), note("mail 2", 2, 2)])
    with Keyring("closed"):
        h.look()
        assert h.read_key() is None
        h.ready()
        new = h.read_key()
        assert new and new != OLD and said(new) == ([], []) and len(list(h.STATE.glob("locked-history-*"))) == 1
        history(new, [clip(new, "c", 9), clip(new, "z", 3)], [note("new mail", 1, 7)])
        h.ready()
        assert said(new) == (["c", "z"], ["new mail"])
    with Keyring("open"):
        h.ready()
        assert h.read_key() == new and said(new) == (["pin", "c", "b", "z", "a"], ["mail", "mail 2", "new mail"])
        assert not list(h.STATE.glob("locked-history-*"))
    assert not (BOX / "asked").exists()

    # A keyring that never answers does not hold up the desktop.
    fresh()
    with Keyring("silent"):
        began = time.monotonic()
        h.ready()
        assert time.monotonic() - began < 3 and h.read_key()

    # An empty or damaged key is kept under another name, and what it closed waits.
    for broken in (b"", b"0" * 63 + b"\n", b"\0" * 64):
        fresh()
        history(OLD, [clip(OLD, "a", 1)], [])
        h.KEY.write_bytes(broken)
        h.ready()
        assert h.read_key() and said(h.read_key()) == ([], [])
        assert [p.read_bytes() for p in h.STATE.glob("storage.key.damaged-*")] == [broken]
        with Keyring("open"):
            h.ready()
        assert said(h.read_key()) == (["a"], [])

    # Forget the clipboard: only pins stay on disk, and notifications are not touched.
    fresh()
    h.ready()
    key = h.read_key()
    history(key, [clip(key, "pin", 1, True), clip(key, "b", 5), clip(key, "a", 2)], [note("mail", 1, 1)])
    for name in ("pin.png", "b.png"):
        (h.private(h.STATE / "clipboard/exports") / name).touch()
    h.forget()
    assert said(key) == (["pin"], ["mail"])
    assert sorted(p.name for p in (h.STATE / "clipboard").glob("*/*")) == ["pin.enc", "pin.png"]
    h.forget()
    assert said(key) == (["pin"], ["mail"])
    print("saved history: the key is copied, never asked for, and no history is lost")


if __name__ == "__main__":
    # Without service folders, so the bus cannot start the keyring this computer has.
    (BOX / "bus.conf").write_text(f"""<busconfig><type>session</type><listen>unix:path={BUS}</listen><policy context="default">
<allow send_destination="*"/><allow eavesdrop="true"/><allow own="*"/></policy></busconfig>""")
    bus = subprocess.Popen(["dbus-daemon", f"--config-file={BOX}/bus.conf", "--nofork", "--nopidfile"])
    try:
        while not BUS.exists():
            assert bus.poll() is None
            time.sleep(.02)
        main()
    finally:
        bus.kill()
        shutil.rmtree(BUS.parent, ignore_errors=True)
