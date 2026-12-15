"""Flush files written by Git and desktop hooks before committing an update."""
import subprocess
import sys
from pathlib import Path


def flush(*paths):
    mounts = {}
    for path in map(Path, paths):
        while True:
            try:
                device = path.stat().st_dev
            except FileNotFoundError:
                if path == path.parent:
                    raise
                path = path.parent
            else:
                mounts.setdefault(device, path)
                break
    if mounts:
        subprocess.run(["/usr/bin/sync", "-f", "--", *mounts.values()], check=True)


if __name__ == "__main__":
    flush(*sys.argv[1:])
