"""One local CUPS snapshot for an on-demand answer. Never run setup or a printer probe."""
from collections import Counter
import json
import os
from pathlib import Path
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from hardware.lib import inventory, printing


def collect(desk):
    """Only the sanitized display name, queue state and this person's active job states leave here."""
    names = desk.names()
    try:
        default = desk.default()
        known = default is None or default in names
    except printing.PrintError:
        default, known = None, False
    rows = []
    book = inventory.Inventory()
    if default in names:
        names = [default, *(name for name in names if name != default)]
    for name in names[:32]:
        try:
            queue = desk.read(name)
        except printing.PrintError:
            continue
        item, = book.refresh(queues=[queue])
        rows.append(dict(name=item.name, state=queue.state, reason=queue.reason, accepting=queue.accepting,
                         default=name == default, jobs=[
                             dict(number=j.number, state=j.state.name, reason=j.reason) for j in queue.jobs]))
    counts = Counter(row["name"].casefold() for row in rows)
    for index, row in enumerate(rows, 1):
        if counts[row["name"].casefold()] > 1:
            row["name"] = f"{index} · {row['name']}"
    return dict(queues=rows, incomplete=len(rows) != len(names),
                defaultKnown=known and (not default or any(row["default"] for row in rows)))


def main():
    if os.environ.get("HYPRBRO_NO_LIVE") == "1" or os.environ.get("HYPRBRO_TEST_SANDBOX"):
        return 1
    try:
        snapshot = collect(printing.PrintDesk.local())
    except printing.PrintError:
        return 1
    print(json.dumps(snapshot))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
