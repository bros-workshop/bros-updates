"""Build a dated local timeline on request. Return observations, never commands from a log."""
from dataclasses import dataclass
from datetime import datetime
import json
import os
from pathlib import Path
import re
import stat
import subprocess

from fixed_release_trust import directory
from lingo import env, stats
import app_names
import home_sizes
import words as w


@dataclass(frozen=True)
class Row:
    at: float
    kind: str
    name: str
    detail: str = ""
    page: str = ""
    operation: str = ""


def plain(value):
    return isinstance(value, str) and 0 < len(value) <= 96 and value.isprintable()


def flatpak_events(since):
    """Flatpak's local transaction journal. Ignore raw messages, sources, users and runtime updates."""
    process = subprocess.run(
        ["/usr/bin/flatpak", "history", "--columns=time,change,ref", "--since=" + since],
        env={**os.environ, "LC_ALL": "C"}, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL, timeout=2, encoding="utf-8", errors="replace", check=True)
    return process.stdout.splitlines()[-1500:]


def flatpak(lines, names, gaps):
    for line in lines:
        fields = line.split("\t")
        if len(fields) != 3:
            if line.strip():
                gaps.add("apps")
            continue
        when, verb, ref = fields
        if verb not in ("install", "update", "uninstall", "remove"):
            continue
        match = re.fullmatch(r"app/([A-Za-z0-9_.-]{1,96})/[^/]+/[^/]+", ref)
        if not match:
            continue
        try:
            at = datetime.fromisoformat(when).timestamp()
        except (OSError, ValueError, OverflowError):
            gaps.add("apps")
            continue
        label = names.get(match[1].casefold()) or match[1]
        yield Row(at, "apps", w.RECENT_APP[verb].format(app=label), w.RECENT_FLATPAK, operation=verb)


def package_rows(events, names):
    groups = {}
    for e in events:
        if e.kind not in ("installed", "upgraded", "removed") or not re.fullmatch(r"[\w@.+-]{1,96}", e.name):
            continue
        app = names.get(e.name.casefold())
        verb = {"installed": "install", "upgraded": "update", "removed": "remove"}[e.kind]
        version = e.version if re.fullmatch(r"[A-Za-z0-9._~+:\- ]+(?: -> [A-Za-z0-9._~+:\- ]+)?", e.version) else ""
        if app:
            yield Row(e.at, "apps", w.RECENT_APP[verb].format(app=app), version[:120], operation=verb)
        else:
            groups.setdefault((int(e.at // 60), verb), []).append((e.at, e.name, version[:120]))
    for (_, verb), items in groups.items():
        if len(items) == 1:
            at, name, version = items[0]
            yield Row(at, "packages", w.RECENT_PACKAGE[verb].format(name=name), version, operation=verb)
            continue
        ranked = sorted(items, key=lambda item: not stats.desktop_package(item[1]))
        detail = "\n".join(f"{name}  {v}".rstrip() for _, name, v in ranked[:10])
        if len(items) > 10:
            detail += "\n" + w.RECENT_MORE_PACKAGES.format(n=len(items) - 10)
        yield Row(items[-1][0], "packages", w.RECENT_PACKAGES[verb].format(n=len(items)), detail, operation=verb)


class Records:
    def __init__(self):
        self.table = home_sizes.mounts()
        self.gaps = set()

    def local(self, path, *, limit=0):
        """Fixed paths, regular files only. A missing record is distinct from a failed read."""
        path = Path(path)
        if not home_sizes.local(path, self.table):
            raise OSError
        with directory(path.parent) as parent:
            fd = os.open(path.name, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=parent)
            try:
                info = os.fstat(fd)
                if not stat.S_ISREG(info.st_mode):
                    raise OSError
                if not limit:
                    return info.st_mtime, ""
                with os.fdopen(fd, "rb", closefd=False) as handle:
                    if info.st_size > limit:
                        handle.seek(-limit, os.SEEK_END)
                        handle.readline(limit)
                        self.gaps.add("partial")
                    return info.st_mtime, handle.read(limit).decode("utf-8", "replace")
            finally:
                os.close(fd)

    def tail(self, path):
        system = isinstance(path, str)
        try:
            return self.local(path, limit=2 << 20 if system else 65536)[1]
        except FileNotFoundError:
            if system:
                self.gaps.add("packages")
        except OSError:
            self.gaps.add("packages" if system else "settings")
        return ""

    def settings(self, verified):
        # These files tell us when a group was saved, never which switch moved.
        files = (("notices", env.config_dir() / "notices.json"),
                 ("copies", env.config_dir() / "bigbro.json"),
                 ("bar", env.config_dir() / "topshelf.json"),
                 ("mouse", env.state_dir() / "fluid/mouse.json"),
                 ("plasma", env.state_dir() / "fluid/plasma.json"))
        for area, path in files:
            try:
                at, _ = self.local(path)
            except FileNotFoundError:
                continue
            except OSError:
                self.gaps.add("settings")
                continue
            if not any((r.page == area or area == "copies" and r.page == "bigbro")
                       and abs(at - r.at) < 3 for r in verified):
                yield Row(at, "settings", w.RECENT_FILE.format(group=w.RECENT_GROUPS[area]),
                          w.RECENT_FILE_TIP, area)

    def release(self):
        try:
            at, text = self.local(env.state_dir() / "updates/releases.json", limit=4 << 20)
            record = json.loads(text)
            if not isinstance(record, dict) or record.get("pending"):
                self.gaps.add("updates")
                return
            current = record.get("current")
            tag = current.get("tag") if isinstance(current, dict) else None
            if isinstance(tag, str) and re.fullmatch(r"v?20\d\d\.\d{1,2}\.\d{1,5}", tag):
                # A factory installation also seeds "current", without an earlier release.
                earlier = record.get("previous")
                updated = isinstance(earlier, dict) and earlier.get("tag") and earlier["tag"] != tag
                label = w.RECENT_RELEASE if updated else w.RECENT_SYSTEM
                yield Row(at, "updates", label.format(version=tag.lstrip("v")), w.RECENT_RELEASE_TIP, "updates")
        except FileNotFoundError:
            return
        except (OSError, ValueError, RecursionError):
            self.gaps.add("updates")

    def read(self, now, verified):
        events = [e for e in stats.change_records(read=self.tail, setup=False) if e.at <= now]
        yield from verified
        for event in events:
            if event.kind == "deck" and plain(event.name):
                if not any(r.page == "deck" and abs(event.at - r.at) < 4 for r in verified):
                    yield Row(event.at, "settings", w.RECENT_DECK.format(deck=event.name), w.RECENT_RIDE, "deck")
            elif event.kind == "send" and event.name in w.RECENT_LEVELS:
                yield Row(event.at, "settings", w.RECENT_POWER.format(level=w.RECENT_LEVELS[event.name]), w.RECENT_POWER_TIP, "saving")
            elif event.kind == "recovery" and re.search(r"\b(?:un)?bail\b", event.name):
                yield Row(event.at, "settings", w.RECENT_RECOVERY, w.RECENT_RECOVERY_TIP)
        yield from self.settings(verified)
        yield from self.release()
        names = app_names.desktop_names()
        yield from package_rows(events, names)
        try:
            since = datetime.fromtimestamp(now - 72 * 3600).strftime("%Y-%m-%d")
            yield from flatpak(flatpak_events(since), names, self.gaps)
        except (OSError, subprocess.SubprocessError):
            self.gaps.add("apps")
