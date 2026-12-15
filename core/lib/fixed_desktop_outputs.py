"""User-owned generated files that cannot be reproduced exactly during first-freeze undo."""
import base64
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import select
import stat
import subprocess
import sys


PREVIEWS = (
    "bands-classic", "bands-glass", "bands-none", "bands-scanlines",
    "clock_style-classic", "clock_style-glitch", "clock_style-neon", "crt-full", "crt-subtle",
    "fonts-chakra-petch", "fonts-michroma", "fonts-orbitron", "fonts-share-tech-mono",
    "preset-golden-era", "preset-minimal", "preset-neon", "preset-terminal",
)
LIMIT = 512 * 1024
SETTINGS_LIMIT = 128 * 1024
# The update record (releases.json) is read with the same bound as promotion_login and promotion_recovery.
RECORD_LIMIT = 8 * 1024**2
MANAGED_KINDS = {"file", "fragment", "link"}
# Four images of every target, with base64 expansion and room for manifest rows.
CHECKPOINT_LIMIT = 64 * 1024**2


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
    with parent_fd(home, path, create=image is not None) as fd:
        if fd is None:
            return
        if image is None:
            try:
                os.unlink(path.name, dir_fd=fd)
            except FileNotFoundError:
                return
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


def matches(image, row, mode):
    if image is None or row is None:
        return False
    owner, kind, _ = row
    if "link" in image:
        return kind == "link" and owner == image["link"]
    return (kind in {"file", "fragment"} and image["mode"] == mode
            and owner == hashlib.sha256(contents(image)).hexdigest())


class Checkpoint:
    def __init__(self, home, updates, release_lib, data, predecessor, transition, snapshot, components, *, undo=False):
        if (not all(re.fullmatch(r"[0-9a-f]{40}", oid) for oid in (predecessor, transition))
                or predecessor == transition or not re.fullmatch(r"[1-9][0-9]*", snapshot)):
            raise ValueError("Invalid desktop checkpoint identity.")
        config_home = Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config")
        config = Path(os.environ.get("HYPRBRO_CONFIG") or config_home / "hyprbro")
        hypr = Path(os.environ.get("HYPRBRO_HYPR") or config_home / "hypr")
        for path in (home, updates, release_lib, data, config_home, config, hypr):
            if not path.is_absolute() or path.resolve() != path or not path.is_relative_to(home):
                raise ValueError(f"Desktop checkpoint paths must stay inside the user's home: {path}")
        self.home = home
        self.components = set(components)
        self.undo = undo
        self.updates = updates
        self.release = release_lib / "release"
        self.path = updates / f"fixed-desktop-{predecessor}-{transition}-{snapshot}.json"
        self.launcher = data / "applications/hyprbro-term.desktop"
        owned = {
            "lingo": [self.launcher],
            "lift": [release_lib / "lift/lift-helper"],
            "bouncer": [data / f"hyprbro/customize/bouncer/{name}.jpg" for name in PREVIEWS],
        }
        customize = data / "hyprbro/customize"
        settings = {
            "drip": [customize / "drip.json"],
            "dropin": [customize / "boot.json"],
            "fit": [customize / "appearance.json", customize / "fit.json"],
            "kickflip": [customize / "kickflip.json"],
            "lingo": [customize / "lingo.json", hypr / "hyprbro/70-lingo.lua", config / "lingo/kitty.conf"],
            "longboard": [customize / f"{name}.json" for name in ("longboard", "wallpapers", "windows")],
            "peaceout": [customize / "power.json", hypr / "hyprbro/63-peaceout.lua"],
            "topshelf": [config_home / "noctalia/topshelf.toml"],
            "welcome": [customize / "welcome.json"],
            "zone": [customize / "zone.json"],
        }
        self.settings = {str(path) for paths in settings.values() for path in paths}
        self.coverage = {str(path): component for group in (owned, settings)
                         for component, paths in group.items() for path in paths}
        self.targets = {name: component for name, component in self.coverage.items() if component in self.components}

    def manifest(self, component):
        return self.updates.parent / "manifest" / f"{component}.tsv"

    def installed_mode(self, name):
        return 0o755 if self.targets[name] == "lift" else 0o644

    def rows(self, component):
        image = inspect(self.home, self.manifest(component))
        if image is None:
            return []
        if "link" in image:
            raise ValueError("Desktop checkpoint manifest must be a regular file.")
        return [row.split("\t", 2) for row in contents(image).decode().splitlines()]

    def inspect_target(self, name):
        return inspect(self.home, Path(name), limit=SETTINGS_LIMIT if name in self.settings else LIMIT)

    def collect(self):
        return {name: self.inspect_target(name) for name in self.targets}

    def reinstall_id(self, old_id, *, factory):
        record = self.read()
        name = str(self.launcher)
        if record and name in self.targets:
            launcher = record["before"].get(name)
            if matches(launcher, record["owners"].get(name), 0o644) and "data" in launcher:
                commands = [line for line in contents(launcher).splitlines() if line.startswith(b"Exec=")]
                for ident in (old_id, "current"):
                    command = b"Exec=" + os.fsencode(self.release / ident / "lingo/bin/bro-term")
                    if commands == [command]:
                        return ident
        return "current" if factory else old_id

    def read(self):
        image = inspect(self.home, self.path, limit=CHECKPOINT_LIMIT)
        if image is None:
            return None
        if image.get("mode") != 0o600:
            raise ValueError("Desktop checkpoint must be private.")
        record = json.loads(contents(image))
        before = set(record["before"])
        if self.undo:
            # Older controllers recorded only the covered paths. Validate the
            # original set before projecting it onto components we can refresh.
            components = record["components"] if "components" in record else {self.coverage[name] for name in before}
            if "components" in record and (not isinstance(components, dict) or any(
                    not re.fullmatch(r"[a-z0-9][a-z0-9-]*", name)
                    or instance is not None and not isinstance(instance, str)
                    for name, instance in components.items())):
                raise ValueError("Invalid desktop checkpoint component registrations.")
            expected = {name for name, component in self.coverage.items() if component in components}
            if "applied" not in record:
                raise ValueError("Desktop checkpoint was not sealed.")
        else:
            expected = self.targets.keys()
        if before != expected or set(record["owners"]) != expected:
            raise ValueError("Desktop checkpoint does not match its original components.")
        if "applied" in record and set(record["applied"]) != expected:
            raise ValueError("Desktop checkpoint does not match its applied files.")
        if "wanted" in record or "observed" in record:
            if not set(record["wanted"]) == set(record["observed"]) <= expected:
                raise ValueError("Desktop checkpoint does not match its undo files.")
        return record

    def save(self, record):
        data = json.dumps(record).encode()
        if len(data) > CHECKPOINT_LIMIT:
            raise ValueError("Desktop checkpoint is too large.")
        put(self.home, self.path, file_image(data, 0o600))

    def registrations(self):
        registrations = {}
        for component in sorted(self.components):
            if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", component):
                raise ValueError("Invalid desktop checkpoint component name.")
            row = inspect(self.home, self.updates.parent / "installed" / component)
            lines = contents(row).decode().splitlines() if row else ()
            registrations[component] = next((line.removeprefix("instance=") for line in lines
                                             if line.startswith("instance=")), None)
        return registrations

    def capture(self):
        if self.read() is None:
            rows = {component: self.rows(component) for component in set(self.targets.values())}
            owners = {name: next((row for row in rows[component]
                                 if len(row) == 3 and row[2] == name and row[1] in MANAGED_KINDS), None)
                      for name, component in self.targets.items()}
            self.save({"before": self.collect(), "owners": owners, "components": self.registrations()})

    def record_registrations(self):
        # v12.0 already captured the desktop outputs before calling the new
        # installer. Attach its original component list before any user hooks.
        record = self.read()
        if record is None:
            raise ValueError("The predecessor desktop checkpoint was not captured.")
        if "components" not in record:
            self.save(record | {"components": self.registrations()})

    def seal(self):
        record = self.read()
        if record is None:
            raise ValueError("The predecessor desktop checkpoint was not captured.")
        if "applied" not in record:
            self.save(record | {"applied": self.collect()})

    def prepare_undo(self):
        record = self.read()
        if record is None:
            return
        observed = {name: self.inspect_target(name) for name in self.targets if name in record["before"]}
        for name in observed:
            owner = record["owners"][name]
            if owner is not None and (not isinstance(owner, list) or len(owner) != 3
                                      or not isinstance(owner[0], str) or owner[1] not in MANAGED_KINDS
                                      or owner[2] != name):
                raise ValueError(f"Invalid desktop checkpoint ownership: {name}")
            for section in ("before", "applied", "wanted", "observed"):
                image = record.get(section, {}).get(name)
                if image is None:
                    continue
                if "link" in image:
                    if not isinstance(image["link"], str) or "\0" in image["link"] or not image["link"]:
                        raise ValueError(f"Invalid desktop checkpoint link: {name}")
                elif type(image["mode"]) is not int or not 0 <= image["mode"] <= 0o777:
                    raise ValueError(f"Invalid desktop checkpoint mode: {name}")
                else:
                    contents(image)
        wanted = record.get("wanted", {}).copy()
        prior = record.get("observed", {})
        rows = {row[2]: row for component in set(self.targets.values())
                for row in self.rows(component) if len(row) == 3 and row[2] in self.targets}
        for name, image in observed.items():
            if name not in wanted:
                wanted[name] = record["before"][name] if image == record["applied"][name] else image
            elif (image != wanted[name] and image != prior[name]
                  and not matches(image, rows.get(name), self.installed_mode(name))):
                wanted[name] = image
        observed = prior | observed
        if observed != prior or wanted != record.get("wanted"):
            prepared = record | {"observed": observed, "wanted": wanted}
            if len(json.dumps(prepared).encode()) > CHECKPOINT_LIMIT:
                raise ValueError("Desktop checkpoint is too large.")
            return prepared

    def restore(self, *, failed_apply=False):
        record = self.read()
        if record is None:
            return
        if failed_apply:
            if record.get("failed_restored"):
                return
            record = record | {"wanted": record["before"], "observed": record.get("applied", record["before"])}
        targets = {name: owner for name, owner in self.targets.items() if name in record["wanted"]}
        for component in sorted(set(targets.values())):
            rows = self.rows(component)
            names = {name for name, owner in targets.items() if owner == component}
            generated = {row[2]: row for row in rows
                         if len(row) == 3 and row[2] in names and row[1] in MANAGED_KINDS}
            for name in sorted(names):
                path = Path(name)
                current = self.inspect_target(name)
                wanted = record["wanted"][name]
                if (current != wanted and (matches(current, generated.get(name), self.installed_mode(name)) or
                                           current == record["observed"][name] or
                                           current == record.get("applied", record["before"])[name])):
                    put(self.home, path, wanted)
            retained = [row for row in rows
                        if len(row) != 3 or row[2] not in names or row[1] not in MANAGED_KINDS]
            retained.extend(record["owners"][name] for name in sorted(names) if record["owners"][name])
            path = self.manifest(component)
            if retained or rows:
                data = "".join("\t".join(row) + "\n" for row in retained).encode()
                put(self.home, path, file_image(data, 0o644))
        if failed_apply:
            self.save({key: value for key, value in record.items() if key not in {"wanted", "observed"}}
                      | {"failed_restored": True})


def legacy_pidfd():
    pid = os.getppid()
    while pid > 1:
        proc = Path("/proc") / str(pid)
        fields = (proc / "stat").read_text().rsplit(")", 1)[1].split()
        if proc.stat().st_uid == os.getuid():
            args = (proc / "cmdline").read_bytes().split(b"\0")
            if any(arg.endswith(b"/core/lib/update.py") for arg in args[1:]):
                return os.pidfd_open(pid)
        pid = int(fields[1])
    raise ValueError("The update controller is no longer running.")


def failed_apply(checkpoint, release, old_id, transition, snapshot, pidfd):
    # The historical controller can reinstall the predecessor itself. Wait for
    # it before replaying exact bytes so its generators cannot overwrite them.
    poll = select.poll()
    poll.register(pidfd, select.POLLIN)
    poll.poll()
    home_fd = os.open(checkpoint.home, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(home_fd, fcntl.LOCK_EX)
        image = inspect(checkpoint.home, checkpoint.updates / "releases.json", limit=RECORD_LIMIT)
        record = json.loads(contents(image)) if image else {}
        pending = record.get("pending", {})
        if (record.get("current", {}).get("commit") == transition or pending.get("fixed_undo")
                or record.get("snapshots", {}).get("fixed_release") == snapshot):
            return
        if (release / "current").readlink() == Path(old_id):
            checkpoint.restore(failed_apply=True)
    finally:
        os.close(home_fd)


def staged(action, tree, home, updates, release_lib, data, *, supervise=False):
    release = release_lib / "release"
    image = inspect(home, updates / "releases.json", limit=RECORD_LIMIT)
    pending = (json.loads(contents(image)) if image else {}).get("pending", {})
    if action == "record-registrations" and pending.get("generation_request", {}).get("commit") != tree.name:
        return
    old = pending["old"]
    current = (release / "current").readlink()
    if tree.parent != release_lib / "release":
        raise ValueError("Desktop checkpoint requires a staged release.")
    if current != Path(tree.name if action == "seal" else old["id"]):
        raise ValueError("Active desktop differs from the checkpoint.")
    checkpoint = Checkpoint(home, updates, release_lib, data, old["commit"], tree.name,
                            pending["snapshot"], pending["components"])
    if action == "capture":
        checkpoint.capture()
        if supervise and checkpoint.targets:
            fd = legacy_pidfd()
            try:
                subprocess.Popen(
                    [sys.executable, "-IB", __file__, "monitor", str(tree), str(home), str(updates),
                     str(release_lib), str(data), old["id"], old["commit"], pending["snapshot"],
                     ",".join(pending["components"]), str(fd)],
                    pass_fds=(fd,), start_new_session=True, stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )
            finally:
                os.close(fd)
    elif action == "record-registrations":
        checkpoint.record_registrations()
    else:
        checkpoint.seal()


if __name__ == "__main__":
    action = sys.argv[1] if len(sys.argv) > 1 else None
    try:
        action, tree, home, state, release_lib, data, *args = sys.argv[1:]
        if os.geteuid() == 0 or action not in {"capture", "seal", "monitor", "record-registrations"}:
            raise ValueError("Run the desktop checkpoint as the update user.")
        tree, home, state, release_lib, data = map(Path, (tree, home, state, release_lib, data))
        if action == "monitor":
            old_id, old_commit, snapshot, components, fd = args
            checkpoint = Checkpoint(home, state, release_lib, data, old_commit, tree.name,
                                    snapshot, components.split(","))
            failed_apply(checkpoint, release_lib / "release", old_id, tree.name, snapshot, int(fd))
        else:
            staged(action, tree, home, state / "updates", release_lib, data, supervise=True)
    except (OSError, ValueError, KeyError, TypeError) as error:
        if action in {"capture", "seal"}:
            sys.exit("BrOS couldn't save the desktop files it needs for undo, so the update stopped. "
                     "Your system packages haven't changed. Let it finish rolling back, then run bro doctor. "
                     f"Details: {error}")
        sys.exit(f"Desktop checkpoint: {error}")
