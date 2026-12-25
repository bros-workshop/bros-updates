"""The key to the shell's saved clipboard, notification and calendar history.

saved_history.py look   copy the key an open keyring already holds into the shell's own file, when it has none
saved_history.py ready  the same, then make sure there is a key and that it opens everything the shell will read
saved_history.py forget  leave only the pinned things in the saved clipboard (bro privacy set forget on)

The key is a file beside the history (~/.config/noctalia/bros-storage.toml points the shell at it), so the history
stays without a keyring, or with one that password-free sign-in left closed. Up to 12.4 it was in the keyring, and it
stays there too. History whose key is behind a closed keyring waits in locked-history-DATE and comes back at the
first sign-in that finds the keyring open. shell.sh runs `ready`, and only when there is something to do. It runs
`forget` once per sign-in, for people who asked for that, before the shell reads anything.
"""
import ctypes
import functools
import json
import os
import re
import secrets
import shutil
import struct
import sys
import time
from pathlib import Path

STATE = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "noctalia"
CACHE = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "noctalia"
KEY = STATE / "storage.key"
CLIPS, NOTES, IMAGES, EVENTS = "clipboard", "notification_history.enc", "notification_history_assets", "events.enc"
INDEX = CLIPS + "/index.enc"

# What each of the shell's files is sealed with: the key's branch, the purpose, and the name for the ones that have one.
SEALS = {INDEX: (b"NOCTCLIP", b"clipboard-manifest-v1", b"index"), NOTES: (b"NOCTNOTI", b"notification-history-v1", b"history"),
         EVENTS: (b"NOCTCALE", b"calendar-events-v1", b"events")}
HEAD = b"NOCTALIAENC1\x01\x01"


# --- files

def private(folder):
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    folder.chmod(0o700)
    return folder


def draft(path, data):
    """A finished private file beside PATH, ready to take its name."""
    temporary = path.with_name(f".{path.name}.{secrets.token_hex(6)}")
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC, 0o600)
    try:
        with open(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
    except BaseException:
        temporary.unlink()
        raise
    return temporary


def read_key():
    try:
        text = KEY.read_bytes()
    except FileNotFoundError:
        return None
    return bytes.fromhex(text.decode()) if re.fullmatch(rb"[0-9a-f]{64}\n?", text) else None


def write_key(key, first=lambda: None):
    """Give the shell KEY. A key that is already there stays. FIRST runs once the new one is safely on disk."""
    temporary = draft(private(STATE) / KEY.name, key.hex().encode() + b"\n")
    try:
        first()
        if os.path.lexists(KEY) and read_key() is None:
            KEY.rename(KEY.with_name(f"{KEY.name}.damaged-{time.strftime('%Y-%m-%d-%H%M%S')}"))
        try:
            os.link(temporary, KEY)
        except FileExistsError:
            pass
    finally:
        temporary.unlink()
    return read_key()


# --- the keyring

def keyring_key():
    """The shell's key from a keyring that is open now, or None. Searching never asks for a password, and nothing here
    unlocks anything. A keyring that does not answer counts as closed."""
    address = os.environ.get("DBUS_SESSION_BUS_ADDRESS")
    if not address:
        bus = Path(os.environ.get("XDG_RUNTIME_DIR") or "/nonexistent") / "bus"
        if not bus.exists():
            return None
        address = f"unix:path={bus}"
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lib"))
    import light_gi  # noqa: F401
    from gi.repository import Gio, GLib
    deadline = time.monotonic() + 2
    flags = Gio.DBusConnectionFlags
    try:
        bus = Gio.DBusConnection.new_for_address_sync(
            address, flags.AUTHENTICATION_CLIENT | flags.MESSAGE_BUS_CONNECTION, None, None)

        def call(path, interface, method, signature, *arguments):
            wait = max(1, int((deadline - time.monotonic()) * 1000))
            return bus.call_sync("org.freedesktop.secrets", path, "org.freedesktop.Secret." + interface, method,
                                 GLib.Variant(signature, arguments), None, Gio.DBusCallFlags.NONE, wait, None).unpack()

        service = "/org/freedesktop/secrets"
        found, _closed = call(service, "Service", "SearchItems", "(a{ss})", {
            "application": "noctalia", "scope": "storage", "owner": "encrypted-state", "name": "master-key"})
        if not found:
            return None
        session = call(service, "Service", "OpenSession", "(sv)", "plain", GLib.Variant("s", ""))[1]
        for item in found:
            key = bytes(call(item, "Item", "GetSecret", "(o)", session)[0][2])
            if len(key) == 32:
                return key
    except GLib.Error:
        pass
    return None


# --- the shell's sealed files (qoopa/src/security/encrypted_file_store.cpp)

@functools.cache
def sodium():
    library = ctypes.CDLL("libsodium.so.26")
    if library.sodium_init() < 0:
        raise OSError("libsodium did not start")
    return library


def sealing(name, key):
    branch, purpose, label = SEALS.get(name) or (
        (b"NOCTCLIP", b"clipboard-payload-v1", Path(name).stem.encode()) if name.startswith(CLIPS + "/")
        else (b"NOCTNOTI", b"notification-image-v1", Path(name).name.encode()))
    own = ctypes.create_string_buffer(32)
    if sodium().crypto_kdf_derive_from_key(own, ctypes.c_size_t(32), ctypes.c_uint64(1), branch, key):
        raise OSError("no key for " + name)
    return own, HEAD + b"".join(struct.pack(">Q", len(part)) + part for part in (purpose, label))


def unseal(folder, name, key):
    """What FOLDER/NAME says, or None when it is not there or KEY does not open it."""
    try:
        data = (folder / name).read_bytes()
    except FileNotFoundError:
        return None
    own, about = sealing(name, key)
    nonce, body = data[14:38], data[38:]
    text, size = ctypes.create_string_buffer(len(body) + 1), ctypes.c_ulonglong()
    if not data.startswith(HEAD) or len(body) < 16 or sodium().crypto_aead_xchacha20poly1305_ietf_decrypt(
            text, ctypes.byref(size), None, body, ctypes.c_ulonglong(len(body)), about,
            ctypes.c_ulonglong(len(about)), nonce, own):
        return None
    return text.raw[:size.value]


def seal(folder, name, key, text):
    own, about = sealing(name, key)
    nonce, body, size = secrets.token_bytes(24), ctypes.create_string_buffer(len(text) + 16), ctypes.c_ulonglong()
    if sodium().crypto_aead_xchacha20poly1305_ietf_encrypt(
            body, ctypes.byref(size), text, ctypes.c_ulonglong(len(text)), about,
            ctypes.c_ulonglong(len(about)), None, nonce, own):
        raise OSError("could not seal " + name)
    path = folder / name
    private(path.parent)
    os.replace(draft(path, HEAD + nonce + body.raw[:size.value]), path)


# --- history from before

def home_of(name):
    return CACHE / "calendar" if name == EVENTS else STATE


def shut(key):
    """The saved histories that KEY does not open."""
    return [name for name in SEALS if (home_of(name) / name).exists() and (key is None or unseal(home_of(name), name, key) is None)]


def set_aside(names):
    if not names:
        return
    stem = f"locked-history-{time.strftime('%Y-%m-%d')}"
    folder = next(f for f in (STATE / (stem + (f"-{n}" if n > 1 else "")) for n in range(1, 1000)) if not f.exists())
    folder.mkdir(mode=0o700)
    for name in names:
        for part in {INDEX: [CLIPS], NOTES: [IMAGES, NOTES]}.get(name, [name]):
            if (home_of(name) / part).exists():
                shutil.move(home_of(name) / part, folder / part)


def entries(folder, name, key):
    text = unseal(folder, name, key)
    return json.loads(text) if text else {"entries": []}


def bring_back(folder, old, key):
    """Add what waits in FOLDER to what the shell has now. Stopping halfway leaves FOLDER for the next time."""
    if any((folder / name).exists() and unseal(folder, name, old) is None for name in SEALS):
        folder.rename(folder.with_name(folder.name.replace("locked", "unreadable")))  # another key's: stop asking
        return
    clips, now = entries(folder, INDEX, old)["entries"], entries(STATE, INDEX, key)
    known = {clip["id"] for clip in now["entries"]}
    for clip in clips:
        name = f"{CLIPS}/entries/{clip['id']}.enc"
        text = None if clip["id"] in known else unseal(folder, name, old)
        if text is not None:
            seal(STATE, name, key, text)
            now["entries"].append(clip)
    if clips:
        now["entries"].sort(key=lambda clip: (not clip.get("pinned"), -clip.get("captured_at_ms", 0)))
        seal(STATE, INDEX, key, json.dumps(now).encode())

    before, now = entries(folder, NOTES, old), entries(STATE, NOTES, key)
    if before["entries"]:
        what = lambda e: [e["notification"].get(k) for k in ("received_wall_ms", "app_name", "summary", "body")]  # noqa: E731
        known = [what(entry) for entry in now["entries"]]
        back = [entry for entry in before["entries"] if what(entry) not in known]
        number = max(now.get("next_id", 1), before.get("next_id", 1))
        for entry in back:
            entry["notification"]["id"], number = number, number + 1
            image = (entry["notification"].get("image_data") or {}).get("image_file")
            text = unseal(folder, f"{IMAGES}/{Path(image).name}", old) if image else None
            if text is not None:
                seal(STATE, f"{IMAGES}/{Path(image).name}", key, text)
        seal(STATE, NOTES, key, json.dumps({
            "version": 3, "next_id": number, "entries": back + now["entries"],
            "change_serial": max(now.get("change_serial", 0), before.get("change_serial", 0))}).encode())

    events = unseal(folder, EVENTS, old)
    if events is not None and not (home_of(EVENTS) / EVENTS).exists():
        seal(home_of(EVENTS), EVENTS, key, events)
    shutil.rmtree(folder)


def ready():
    key, old = read_key(), keyring_key()
    if key is None:
        key = old or secrets.token_bytes(32)
        key = write_key(key, lambda: set_aside(shut(old)))
    if old and key:
        for folder in sorted(STATE.glob("locked-history-*")):
            bring_back(folder, old, key)


def look():
    if read_key() is None and (old := keyring_key()):
        write_key(old)


def forget():
    pins = []
    if (STATE / INDEX).exists():
        key = read_key() or keyring_key()
        text = unseal(STATE, INDEX, key) if key else None
        if text is None:
            sys.exit("The saved clipboard is closed, so its pinned things can't be told apart. It was left as it is.")
        saved = json.loads(text)
        pins = [clip for clip in saved["entries"] if clip.get("pinned")]
        if len(pins) != len(saved["entries"]):
            seal(STATE, INDEX, key, json.dumps(saved | {"entries": pins}).encode())
    kept = {clip["id"] for clip in pins}
    # What was copied, and pictures opened from the clipboard.
    for path in [*(STATE / CLIPS / "entries").glob("*.enc"), *(STATE / CLIPS / "exports").glob("*")]:
        if path.stem not in kept:
            path.unlink()


if __name__ == "__main__":
    os.umask(0o077)
    {"look": look, "ready": ready, "forget": forget}[sys.argv[1]]()
