"""Emit the two-file late-hook overlay in Linux initramfs newc format."""
import sys
from pathlib import Path

root = Path(sys.argv[1])
out = sys.stdout.buffer
for inode, (name, mode) in enumerate(
    [("config", 0o100644), ("hooks/bros", 0o100755), ("TRAILER!!!", 0)], 1
):
    data = (root / name).read_bytes() if mode else b""
    filename = name.encode("ascii") + b"\0"
    fields = [inode, mode, 0, 0, 1, 0, len(data), 0, 0, 0, 0, len(filename), 0]
    header = b"070701" + "".join(f"{field:08x}" for field in fields).encode("ascii")
    out.write(header + filename + bytes(-(len(header) + len(filename)) % 4))
    out.write(data + bytes(-len(data) % 4))
