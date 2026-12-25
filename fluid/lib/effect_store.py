"""Serialize Fluid's mouse store and its derived renderer file. No UI or CLI dependencies."""
from __future__ import annotations
import contextlib
import copy
import fcntl
import functools
import hashlib
import json
import os
import re
import secrets
import stat
import sys
import tempfile
import threading


class Conflict(ValueError):
    """Caller must reread. Never replay a previous request automatically."""


def _read(path):
    try:
        mode = path.lstat().st_mode
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(mode):
        raise Conflict(f"Check {path.name} before editing. It must be a regular file.")
    return path.read_bytes()


def _document(data, name):
    try:
        obj = json.loads(data)
    except (ValueError, RecursionError) as error:
        raise Conflict(f"Cannot read {name}. No settings were written.") from error
    if not isinstance(obj, dict):
        raise Conflict(f"Invalid {name}. No settings were written.")
    return obj


def _digest(data):
    return None if data is None else hashlib.sha256(data).hexdigest()


def _json(obj):
    return (json.dumps(obj, indent=1, sort_keys=True, allow_nan=False) + "\n").encode()


def _replace(path, value):
    """Durable rename. Deletion represents the default effect with no overlay."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if value is None:
        path.unlink(missing_ok=True)
    else:
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix="." + path.name + ".")
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(value)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(tmp, path)
        finally:
            with contextlib.suppress(FileNotFoundError):
                os.unlink(tmp)
    directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


_held = threading.local()


@contextlib.contextmanager
def locked(plasma):
    """A live reload in the same thread can reenter its own lock."""
    plasma.env_ok_for_writes()
    path = plasma.state_dir() / "fluid" / "mouse.lock"
    key = (os.getpid(), path)
    if getattr(_held, "key", None) == key:
        yield
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_CLOEXEC | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        _held.key = key
        yield
    finally:
        _held.key = None
        os.close(fd)


def _part(st, group):
    return st if group in ("effect", "glass") else st["params"]


def _view(st, group):
    values = _part(st, group)
    return (group in values, values.get(group))


def _validate(st, cat, aliases):
    """Preserve unfamiliar settings and custom numbers. Reject malformed renderer values."""
    if not isinstance(st, dict) or not isinstance(st.get("params", {}), dict):
        raise Conflict("Invalid mouse settings")
    for key in ("effect", "glass"):
        if st.get(key) is not None and not isinstance(st[key], str):
            raise Conflict("Invalid mouse setting for " + key)
    for name, params in st.get("params", {}).items():
        if not isinstance(params, dict):
            raise Conflict("Invalid mouse parameter group")
        for row in cat.get(aliases.get(name, name), {}).get("params", []):
            if row["name"] not in params:
                continue
            value = params[row["name"]]
            if row["type"] == "choice":
                valid = isinstance(value, str) and value.isprintable()
            else:
                valid = type(value) in (int, float) and -float("inf") < value < float("inf")
            if not valid:
                raise Conflict("Invalid mouse value for " + name + "." + row["name"])


class Writer:
    """One edit per lock acquisition. Undo receipts stay with the caller in memory: (group, revision, value before),
    or a list of those for a whole outfit."""
    def __init__(self, owner, cat):
        self.owner, self.cat = owner, cat
        self.path, self.config = owner.state_file(), owner.conf_path()
        self.pending = self.path.with_name("mouse.pending")
        self.epochs = self.path.with_name("mouse.epochs")
        raw_epochs = _read(self.epochs)
        self.generations = {} if raw_epochs is None else _document(raw_epochs, "mouse change history")
        if not all(
            isinstance(value, str) and re.fullmatch("[0-9a-f]{32}", value)
            for value in self.generations.values()
        ):
            raise Conflict("Invalid mouse change history. No settings were written.")
        self.receipt = None
        self.raw = _read(self.path)
        source = {} if self.raw is None else _document(self.raw, "mouse settings")
        _validate(source, cat, owner.EFFECT_ALIASES)
        self.before = owner.normalize_state(source)
        self.deck = copy.deepcopy(owner.deck())
        self.original = _read(self.config)
        self.started = self.before
        self.result = None

    def recover(self):
        marker = _read(self.pending)
        if marker is not None:
            journal = _document(marker, "mouse recovery record")
            configs = journal.get("config")
            if not isinstance(configs, list) or len(configs) != 2 or not all(
                item is None or (isinstance(item, str) and re.fullmatch("[0-9a-f]{64}", item))
                for item in configs
            ):
                raise Conflict("Invalid mouse recovery record. No settings were written.")
            if _digest(self.original) not in configs:
                raise Conflict("The renderer file changed during recovery")
            # No stored values are replayed. The surviving owner file and current Deck win.
            self.sync(force=True)
            self.original = _read(self.config)

    def check(self, group, expected):
        if expected != self.revision(group):
            raise Conflict("This effect changed. Refresh its settings.")

    def revision(self, group, st=None):
        if group not in ("effect", "glass") and group not in self.cat:
            raise Conflict("Unknown effect")
        return _digest(_json([group, self.generations.get(group), self.deck,
                              _view(self.before if st is None else st, group)]))

    def _render(self, st):
        text = self.owner.render(self.cat, st, self.deck)
        return None if text is None else text.encode()

    def _check_files(self, raw, config):
        if getattr(_held, "writer", None) is not self:
            raise Conflict("The mouse transaction is no longer active")
        if (raw != _read(self.path) or config != _read(self.config)
                or self.deck != self.owner.deck()):
            raise Conflict("Mouse settings or Deck changed during the edit")

    def _publish(self, raw, target, force=False):
        self._check_files(raw, self.original)
        changed = self.original != target
        if changed:
            _replace(self.config, target)
        self._check_files(raw, target)
        if changed or force:
            result = self.owner.plasma.apply_live()
        else:
            result = "already like that"
            self.owner.plasma.end_trial()
        self._check_files(raw, target)
        if self.pending.exists():
            _replace(self.pending, None)
        return result

    def sync(self, force=False):
        return self._publish(self.raw, self._render(self.before), force)

    def commit(self, st, outfit=False):
        """Save one changed group, or with outfit every changed one in the same step."""
        self._check_files(self.raw, self.original)
        if st == self.before:
            return self.sync()
        _validate(st, self.cat, self.owner.EFFECT_ALIASES)
        if "params" not in st:
            raise Conflict("Missing mouse parameter groups")
        groups = {"effect", "glass", *st["params"], *self.before["params"]}
        changed = [k for k in groups if _view(st, k) != _view(self.before, k)]
        if self.receipt is not None or len(changed) != 1 and not (outfit and changed):
            raise Conflict("Only one effect group can change at a time")
        check = copy.deepcopy(self.before)
        for group in changed:
            if group == "effect":
                if st.get("effect") is not None and st["effect"] not in self.cat:
                    raise Conflict("Unknown effect")
            elif group == "glass":
                if "glass" in st and st["glass"] not in self.owner.GLASS:
                    raise Conflict("Unknown glass update rate")
            elif group not in self.cat:
                raise Conflict("Unknown effect")
            part = _part(check, group)
            present, value = _view(st, group)
            if present:
                part[group] = value
            else:
                part.pop(group, None)
        if check != st:
            raise Conflict("Unexpected change outside the selected group")
        target, raw = self._render(st), _json(st)
        self._check_files(self.raw, self.original)
        for group in changed:
            self.generations[group] = secrets.token_hex(16)
        _replace(self.epochs, _json(self.generations))
        _replace(self.pending, _json({"config": [_digest(self.original), _digest(target)]}))
        try:
            self._check_files(self.raw, self.original)
            _replace(self.path, raw)
            result = self._publish(raw, target)
        except Conflict:
            raise
        except Exception:
            # Do not clobber a newer writer, even when the original operation failed.
            actual, rendered = _read(self.path), _read(self.config)
            if actual not in (self.raw, raw) or rendered not in (self.original, target):
                raise Conflict("State diverged. Refresh before retrying.")
            self._check_files(actual, rendered)
            if actual != self.raw:
                _replace(self.path, self.raw)
            self._check_files(self.raw, rendered)
            if rendered != self.original:
                _replace(self.config, self.original)
                self.owner.plasma.apply_live()
            self._check_files(self.raw, self.original)
            _replace(self.pending, None)
            raise
        receipts = [(group, self.revision(group, st), copy.deepcopy(_view(self.before, group))) for group in changed]
        self.receipt = receipts if outfit else receipts[0]
        return result

    def undo(self, receipt):
        outfit = isinstance(receipt, list)
        st = copy.deepcopy(self.before)
        for group, revision, (present, value) in receipt if outfit else [receipt]:
            self.check(group, revision)
            part = _part(st, group)
            if present:
                part[group] = copy.deepcopy(value)
            else:
                part.pop(group, None)
        return self.commit(st, outfit)


@contextlib.contextmanager
def writer(owner, cat):
    with locked(owner.plasma):
        if getattr(_held, "writer", None) is not None:
            raise Conflict("Nested mouse writes are unavailable")
        txn = Writer(owner, cat)
        _held.writer = txn
        try:
            txn.recover()
            yield txn
        finally:
            _held.writer = None


def edit(fn):
    """Existing cmd_set/cmd_reset signatures also work for direct module callers."""
    @functools.wraps(fn)
    def call(cat, st, d, *args, **kwargs):
        txn = getattr(_held, "writer", None)
        if txn is None:
            with writer(sys.modules[fn.__module__], cat):
                return call(cat, st, d, *args, **kwargs)
        if not getattr(txn, "editing", False):
            txn.editing = True
            txn.started = copy.deepcopy(st)
            txn.request_deck = copy.deepcopy(d)
        return fn(cat, st, d, *args, **kwargs)
    return call


def save(owner, st):
    txn = getattr(_held, "writer", None)
    if txn is None:
        with writer(owner, owner.catalog()) as tx:
            if getattr(st, "loaded", None) != _digest(tx.raw):
                raise Conflict("Read the current settings before saving")
            tx.commit(st)
        return
    if txn.started != txn.before or getattr(txn, "request_deck", txn.deck) != txn.deck:
        raise Conflict("Settings changed before the edit")
    txn.result = txn.commit(st)


def apply(owner, cat, st, d):
    txn = getattr(_held, "writer", None)
    if txn is None:
        with writer(owner, cat):
            return apply(owner, cat, st, d)
    if txn.result is not None:
        if owner.load_state() != st or d != owner.deck():
            raise Conflict("The saved version changed")
        return txn.result
    if st != txn.before or d != txn.deck:
        raise Conflict("Refusing to reapply an older result")
    return txn.sync()


class Loaded(dict):
    """Direct read/edit/save callers keep a private fingerprint, outside the JSON."""


def uninstall(plasma):
    with locked(plasma):
        _replace(plasma.state_dir() / "fluid" / "mouse.pending", None)
        _replace(plasma.conf_dir() / "config.effect", None)


def reread(plasma, callback):
    pending = plasma.state_dir() / "fluid" / "mouse.pending"
    nested = getattr(_held, "key", None) == (os.getpid(), pending.with_name("mouse.lock"))
    with locked(plasma):
        if not nested and pending.exists():
            return "reload deferred until the next mouse sync"
        return callback()


if __name__ == "__main__":
    from pathlib import Path
    if sys.argv[1:] != ["uninstall"]:
        raise SystemExit(2)
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import plasma
    uninstall(plasma)
