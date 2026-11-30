"""User-owned generated files that cannot be reproduced exactly during first-freeze undo."""
import base64
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import stat
import sys


PREVIEWS = (
    "bands-classic", "bands-glass", "bands-none", "bands-scanlines",
    "clock_style-classic", "clock_style-glitch", "clock_style-neon", "crt-full", "crt-subtle",
    "fonts-chakra-petch", "fonts-michroma", "fonts-orbitron", "fonts-share-tech-mono",
    "preset-golden-era", "preset-minimal", "preset-neon", "preset-terminal",
)
LIMIT = 2 * 1024**2


@contextmanager
def parent_fd(home, path, *, create=False):
    relative = path.relative_to(home)
    fd = os.open(home, os.O_RDONLY | os.O_DIRECTORY)
    try:
        for part in relative.parts[:-1]:
            if part == "..":
                raise ValueError(f"Unsafe desktop checkpoint path: {path}")
            try:
                child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            except FileNotFoundError:
                if not create:
                    yield None
                    return
                os.mkdir(part, mode=0o700, dir_fd=fd)
                child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


def inspect(home, path, *, limit=LIMIT):
    with parent_fd(home, path) as fd:
        if fd is None:
            return None
        try:
            info = os.stat(path.name, dir_fd=fd, follow_symlinks=False)
        except FileNotFoundError:
            return None
        if info.st_uid != os.getuid():
            raise ValueError(f"Desktop checkpoint requires a user-owned file: {path}")
        if stat.S_ISLNK(info.st_mode):
            return {"link": os.readlink(path.name, dir_fd=fd)}
        if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o7000 or info.st_size > limit:
            raise ValueError(f"Unsupported desktop checkpoint file: {path}")
        with os.fdopen(os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd), "rb") as stream:
            if not os.path.samestat(info, os.fstat(stream.fileno())):
                raise ValueError(f"Desktop checkpoint file changed while reading: {path}")
            data = stream.read(limit + 1)
        if len(data) > limit:
            raise ValueError(f"Desktop checkpoint file is too large: {path}")
        return {"data": base64.b64encode(data).decode("ascii"), "mode": stat.S_IMODE(info.st_mode)}


def contents(image):
    return base64.b64decode(image["data"], validate=True)


def put(home, path, image):
    if inspect(home, path, limit=80 * LIMIT) == image:
        return
    with parent_fd(home, path, create=image is not None) as fd:
        if fd is None:
            return
        if image is None:
            os.unlink(path.name, dir_fd=fd)
        else:
            staged = ".bros-desktop-" + secrets.token_hex(16)
            try:
                if "link" in image:
                    os.symlink(image["link"], staged, dir_fd=fd)
                else:
                    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
                    with os.fdopen(os.open(staged, flags, 0o600, dir_fd=fd), "wb") as stream:
                        stream.write(contents(image))
                        stream.flush()
                        os.fchmod(stream.fileno(), image["mode"] & 0o777)
                        os.fsync(stream.fileno())
                os.replace(staged, path.name, src_dir_fd=fd, dst_dir_fd=fd)
            finally:
                try:
                    os.unlink(staged, dir_fd=fd)
                except FileNotFoundError:
                    pass
        os.fsync(fd)


def file_image(data, mode):
    return {"data": base64.b64encode(data).decode("ascii"), "mode": mode}


def matches(image, row):
    if image is None or row is None:
        return False
    owner, kind, _ = row
    if "link" in image:
        return kind == "link" and owner == image["link"]
    return kind == "file" and owner == hashlib.sha256(contents(image)).hexdigest()


class Checkpoint:
    def __init__(self, home, updates, release_lib, data, predecessor, transition, snapshot, components):
        if (not all(re.fullmatch(r"[0-9a-f]{40}", oid) for oid in (predecessor, transition))
                or predecessor == transition or not re.fullmatch(r"[1-9][0-9]*", snapshot)):
            raise ValueError("Invalid desktop checkpoint identity.")
        self.home = home
        self.updates = updates
        self.path = updates / f"fixed-desktop-{predecessor}-{transition}-{snapshot}.json"
        owned = {
            "lingo": [data / "applications/hyprbro-term.desktop"],
            "lift": [release_lib / "lift/lift-helper"],
            "bouncer": [data / f"hyprbro/customize/bouncer/{name}.jpg" for name in PREVIEWS],
        }
        self.targets = {
            str(path): component for component, paths in owned.items() if component in components for path in paths
        }

    def manifest(self, component):
        return self.updates.parent / "manifest" / f"{component}.tsv"

    def rows(self, component):
        image = inspect(self.home, self.manifest(component))
        if image is None:
            return []
        if "link" in image:
            raise ValueError("Desktop checkpoint manifest must be a regular file.")
        return [row.split("\t", 2) for row in contents(image).decode().splitlines()]

    def collect(self):
        return {name: inspect(self.home, Path(name)) for name in self.targets}

    def read(self):
        image = inspect(self.home, self.path, limit=80 * LIMIT)
        if image is None:
            return None
        if image.get("mode") != 0o600:
            raise ValueError("Desktop checkpoint must be private.")
        record = json.loads(contents(image))
        for key in ("before", "owners", "applied", "wanted", "observed"):
            if key in record and set(record[key]) != self.targets.keys():
                raise ValueError("Desktop checkpoint does not match the installed components.")
        return record

    def save(self, record):
        put(self.home, self.path, file_image(json.dumps(record).encode(), 0o600))

    def capture(self):
        if self.read() is None:
            rows = {component: self.rows(component) for component in set(self.targets.values())}
            owners = {name: next((row for row in rows[component]
                                 if len(row) == 3 and row[2] == name and row[1] in {"link", "file"}), None)
                      for name, component in self.targets.items()}
            self.save({"before": self.collect(), "owners": owners})

    def seal(self):
        record = self.read()
        if record is None:
            raise ValueError("The predecessor desktop checkpoint was not captured.")
        if "applied" not in record:
            self.save(record | {"applied": self.collect()})

    def prepare_undo(self):
        record = self.read()
        if record is not None and "wanted" not in record:
            observed = self.collect()
            applied = record["applied"]
            wanted = {name: record["before"][name] if image == applied[name] else image
                      for name, image in observed.items()}
            self.save(record | {"observed": observed, "wanted": wanted})

    def restore(self):
        record = self.read()
        if record is None:
            return
        for component in sorted(set(self.targets.values())):
            rows = self.rows(component)
            names = {name for name, owner in self.targets.items() if owner == component}
            generated = {row[2]: row for row in rows
                         if len(row) == 3 and row[2] in names and row[1] in {"file", "link"}}
            for name in sorted(names):
                path = Path(name)
                current = inspect(self.home, path)
                wanted = record["wanted"][name]
                if (current != wanted and (matches(current, generated.get(name)) or
                                           current == record["observed"][name] or
                                           current == record["applied"][name])):
                    put(self.home, path, wanted)
            retained = [row for row in rows
                        if len(row) != 3 or row[2] not in names or row[1] not in {"link", "file"}]
            retained.extend(record["owners"][name] for name in sorted(names) if record["owners"][name])
            path = self.manifest(component)
            if retained or rows:
                data = "".join("\t".join(row) + "\n" for row in retained).encode()
                put(self.home, path, file_image(data, 0o644))


def staged(action, tree, home, updates, release_lib, data):
    pending_image = inspect(home, updates / "releases.json")
    pending = json.loads(contents(pending_image))["pending"]
    old = pending["old"]
    current = (release_lib / "release/current").readlink().name
    if tree.parent != release_lib / "release":
        raise ValueError("Desktop checkpoint requires a staged release.")
    if current != (old["id"] if action == "capture" else tree.name):
        raise ValueError("Active desktop differs from the checkpoint.")
    checkpoint = Checkpoint(home, updates, release_lib, data, old["commit"], tree.name,
                            pending["snapshot"], pending["components"])
    if action == "capture":
        checkpoint.capture()
    else:
        checkpoint.seal()


if __name__ == "__main__":
    try:
        action, tree, home, state, release_lib, data = sys.argv[1:]
        if os.geteuid() == 0 or action not in {"capture", "seal"}:
            raise ValueError("Run the desktop checkpoint as the update user.")
        staged(action, Path(tree), Path(home), Path(state) / "updates", Path(release_lib), Path(data))
    except (OSError, ValueError, KeyError, TypeError) as error:
        sys.exit(f"Desktop checkpoint: {error}")
