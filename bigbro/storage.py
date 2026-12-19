"""Presentation and navigation for the on-demand disk answer."""
from pathlib import Path
import secrets
import subprocess

import home_sizes
import words as w


def printable(name):
    return "".join(c if c.isprintable() else "�" for c in name)


def label(path):
    return w.DISK_NAMES.get(str(path), printable(path.name))


def breakdown(scan, disk, size):
    # Report only measured allocations. Never apportion shared snapshot extents.
    rows = []
    counted = scan.total
    for key, title in (("system", w.SYSTEM), ("packages", w.PACKAGES)):
        available, denied, amount = scan.outside.get(key, (False, False, 0))
        counted += amount
        value = size(amount) if available else w.ELSEWHERE
        if denied:
            value = w.AT_LEAST.format(size=value) if available else w.PERMISSION
        elif not scan.done and not available:
            value = w.COUNTING_MORE
        rows.append(dict(label=title, amount=value, bytes=amount))
    rows.append(dict(label=w.RESTORE, amount=w.SHARED if scan.shared else w.RESTORE_UNKNOWN))
    if disk:
        remaining = disk["used"] - counted
        balance = w.OTHER if scan.done else w.REMAINING
        if remaining < 0:
            balance = w.SHARED_NOTE if scan.shared else w.OVERLAP
        rows.append(dict(label=balance, amount=size(remaining) if remaining >= 0 else "−" + size(-remaining)))
        reserve = disk["total"] - disk["used"] - disk["free"]
        if reserve > 0:
            rows.append(dict(label=w.SET_ASIDE, amount=size(reserve)))
    return rows


class Browser:
    def __init__(self, size):
        self.size = size
        self.history = []
        self.scan = home_sizes.Survey(Path.home())
        self.page = secrets.token_hex(4)
        self.notice = ""

    def close(self):
        self.scan.close()

    def choose(self, target):
        current = self.scan
        self.notice = ""
        if target == "open":
            try:
                if current.show():
                    self.notice = w.FOLDER_SENT.format(name=label(current.path.relative_to(current.home)))
                    return
            except (OSError, subprocess.TimeoutExpired):
                pass
            self.notice = w.FOLDER_FAILED
            return
        if target == "back":
            previous = self.history.pop()
            self.scan = previous if previous.done else home_sizes.Survey(previous.home, previous.chain,
                                                                         system=not self.history)
        else:
            self.scan = home_sizes.Survey(current.home, [*current.chain, target], system=False)
            self.history.append(current)
        current.close()
        self.page = secrets.token_hex(4)

    def view(self, disk, targets):
        scan, size = self.scan, self.size
        scan.advance()
        path = scan.path.relative_to(scan.home)
        targets.clear()
        rows = []
        hidden = scan.total - sum(row[2] for row in scan.rows)
        for name, stamp, amount in scan.rows:
            if name in (".ssh", ".gnupg", ".pki"):
                hidden += amount
                continue
            key = f"dir-{self.page}-{stamp[0]}-{stamp[1]}"
            targets[key] = (name, stamp)
            rows.append(dict(id=key, label=label(path / name), bytes=amount))
        if hidden or not rows and scan.done:
            rows.append(dict(id="loose", label=w.LOOSE if hidden == scan.direct else w.LOOSE_MORE,
                             bytes=hidden))
        rows.sort(key=lambda row: -row["bytes"])
        for row in rows:
            row.update(amount=size(row["bytes"]), fraction=row["bytes"] / max(1, rows[0]["bytes"]))
            row["text"] = w.FOLDER_ROW.format(name=row["label"], size=row["amount"])
        choices = [row for row in rows if row["id"] in targets]
        if self.history:
            targets["folder-back"] = "back"
            choices.append(dict(id="folder-back", text=w.FOLDER_BACK))
        if scan.chain:
            targets["open-folder"] = "open"
            choices.append(dict(id="open-folder", text=w.OPEN_FILES))
        if not scan.done:
            choices.append(dict(id="stop", text=w.CHOICES["stop"][0]))
        outside = [] if self.history else breakdown(scan, disk, size)
        title = label(path)
        status = (w.COUNTED if scan.done else w.COUNTING).format(count=scan.files)
        if scan.skipped:
            status += w.SKIPPED.format(count=scan.skipped)
        if self.notice and not scan.done:
            status = w.COUNTING_MORE + "  ·  " + self.notice
        leaders = sorted((row for row in rows + outside if row.get("bytes")), key=lambda r: -r["bytes"])[:2]
        spoken = w.LEAD.join(w.LEADER.format(name=row["label"][:36], size=size(row["bytes"])) for row in leaders)
        detail = "~" if not self.history else "~/" + printable(str(path))
        return dict(title=title, body=status, detail=detail, scan=not scan.done, phase="idle" if scan.done else "checking",
                    checks=int(not scan.done), spoken=spoken + "." if spoken else status, choices=choices,
                    storage=dict(page=self.page, nested=bool(self.history), rows=rows, outside=outside,
                                 notice=self.notice if scan.done else "", total=size(scan.total), disk=disk,
                                 used=w.USED_LABEL.format(size=size(disk["used"])) if disk else w.NO_DISK,
                                 free=w.FREE.format(free=size(disk["free"])) if disk else "",
                                 back=w.FOLDER_BACK, heading=w.OUTSIDE, open=w.OPEN_FILES, stop=w.CHOICES["stop"][0],
                                 ready=bool(scan.chain), partial=bool(scan.skipped)))
