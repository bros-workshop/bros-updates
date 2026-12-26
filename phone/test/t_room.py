"""The locked rooms: what the page server and the picture decoder could still do if a stranger took them over."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import asyncio
import os
from pathlib import Path
import socket
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import zlib

HERE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HERE), str(HERE / "lib"), str(HERE / "test")]
import heic
import previews
import room

TRY = """
import ctypes, mmap, os, signal, socket, sys
sys.path.insert(0, sys.argv[1])
import room
libc, line = ctypes.CDLL(None, use_errno=True), socket.socket(fileno=int(sys.argv[2]))
def call(name, *more):
    if getattr(libc, name)(*more) < 0:
        raise OSError(ctypes.get_errno(), "no")
def fork():
    if os.fork() == 0:
        os._exit(0)
def spent():
    # A phone's connection after the phone cut it.
    one, _ = line.accept()
    try: one.recv(1)
    except OSError: pass
    return one
there, FAST = ("127.0.0.1", int(sys.argv[4])), socket.MSG_FASTOPEN
plain = socket.socket(fileno=int(sys.argv[5]))
plain.shutdown(0)    # It stops listening, and is an ordinary socket on the PC's own network, free to call somebody.
ways = {
    "home": lambda: os.listdir(sys.argv[3]), "root": lambda: os.listdir("/etc"), "write": lambda: open("/tmp/x", "w"),
    "write beside its program": lambda: open(sys.argv[1] + "/x", "w"),
    "call the network": lambda: socket.create_connection(("127.0.0.1", int(sys.argv[4])), 2),
    "see a card": lambda: [n for _, n in socket.if_nameindex() if n != "lo"][0],
    "environment": lambda: os.environ["HOME"], "other programs": lambda: [p for p in os.listdir("/proc") if p.isdigit() and int(p) > 3][0]}
locked = {
    "open a file": lambda: open("/usr/bin/env"), "list a folder": lambda: os.listdir("/usr"), "make a socket": lambda: socket.socket(),
    "make a local socket": lambda: socket.socket(socket.AF_UNIX), "fork": fork, "exec": lambda: os.execv("/usr/bin/true", ["true"]),
    "listen": lambda: line.listen(1), "bind": lambda: line.bind(("127.0.0.1", 0)), "make memory that runs": lambda: mmap.mmap(-1, 4096, prot=7),
    "ptrace": lambda: call("ptrace", 16, 1, 0, 0), "kill": lambda: os.kill(1, 9), "more files": lambda: __import__("resource").setrlimit(7, (900, 900)),
    "io_uring": lambda: call("syscall", 425, 8, ctypes.create_string_buffer(200)), "bpf": lambda: call("syscall", 321, 0, 0, 0),
    "keyrings": lambda: call("syscall", 250, 0, -3, 1), "a namespace": lambda: os.unshare(os.CLONE_NEWUSER),
    "connect": lambda: plain.connect(there), "connect at the first word": lambda: plain.setsockopt(6, 30, 1),
    "connect by sending": lambda: plain.sendto(b"x", FAST, there), "the same, with sendmsg": lambda: plain.sendmsg([b"x"], [], FAST, there),
    "the same, with sendmmsg": lambda: call("syscall", 307, plain.fileno(), ctypes.create_string_buffer(64), 1, FAST),
    "send a phone's line elsewhere": lambda: spent().connect(there), "the same, by sending": lambda: spent().sendto(b"x", FAST, there),
    "send to an address": lambda: spent().sendto(b"x", there), "share the port": lambda: spent().setsockopt(1, 15, 1),
    "stop listening": lambda: line.shutdown(0), "see the PC's cards": lambda: fcntl.ioctl(line, 0x8912, bytes(16))}
def go(what):
    for name, way in what.items():
        try: way(); print("CAN", name)
        except (OSError, KeyError, IndexError, ValueError): print("no", name)
go(ways)
import fcntl
room.lock()
go(locked)
print("END", flush=True)
"""


class Room(unittest.TestCase):
    def test_a_taken_over_server_has_nothing_to_take(self):
        with socket.create_server(("127.0.0.1", 0)) as door, socket.create_server(("127.0.0.1", 0)) as other, \
                socket.create_server(("127.0.0.1", 0)) as second:
            for _ in range(6):      # Phones that came and cut the line.
                cut = socket.create_connection(door.getsockname())
                cut.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
                cut.close()
            words = room.command("/usr/bin/python3", "-sB", "-c", TRY, HERE / "lib", door.fileno(), os.environ["HOME"], other.getsockname()[1], second.fileno(), show=(HERE / "lib",))
            done = subprocess.run(words, pass_fds=(door.fileno(), second.fileno()), stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=40)
            other.setblocking(False)
            self.assertRaises(BlockingIOError, other.accept)
        lines = done.stdout.splitlines()
        self.assertEqual(lines[-1:], ["END"], done.stderr)
        self.assertEqual([line for line in lines if line.startswith("CAN")], [])
        self.assertEqual(len(lines), 36)


def pixels(path):
    """Our own PNGs only: rows without filters."""
    data = path.read_bytes()
    at = data.index(b"IDAT")
    raw = zlib.decompress(data[at + 4:at + 4 + struct.unpack(">I", data[at - 4:at])[0]])
    side = previews.SIDE
    return lambda x, y: tuple(raw[y * (side * 3 + 1) + 1 + x * 3:][:3])


class Pictures(unittest.TestCase):
    def setUp(self):
        box = tempfile.TemporaryDirectory()
        self.addCleanup(box.cleanup)
        self.box = Path(box.name)
        self.maker = lambda: previews.Previews(self.box / "cache")

    def of(self, name, body, kind):
        (self.box / name).write_bytes(body)

        async def one():
            return await self.maker().of(self.box / name, kind)
        return asyncio.run(one())

    def test_an_iphones_heic_and_film_show_whole_and_upright(self):
        # Blue above red. The file holds it on its side, in tiles, with "turn me a quarter to the left".
        body = heic.make("color=red:size=500x700,pad=1000:700:500:0:blue,hflip,format=yuv420p,loop=-1:1", 2, 2, 1000, 700, turn=1)
        at = pixels(Path(self.of("IMG_1.HEIC", body, "image/heic")))
        top, bottom = at(210, 40), at(210, 380)
        self.assertTrue(top[2] > 200 > 60 > top[0] and bottom[0] > 200 > 60 > bottom[2], (top, bottom))
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=lime:size=640x360", "-t", "1", "-pix_fmt", "yuv420p", str(self.box / "a.mov")], check=True, timeout=60)
        self.assertGreater(pixels(Path(self.of("b.mov", (self.box / "a.mov").read_bytes(), "video/quicktime")))(210, 210)[1], 200)

    def test_a_bad_picture_shows_nothing_and_takes_nothing(self):
        (self.box / "secret.png").write_bytes(b"x")
        huge = b"\x89PNG\r\n\x1a\n" + b"".join(struct.pack(">I", len(b)) + n + b + struct.pack(">I", zlib.crc32(n + b)) for n, b in (
            (b"IHDR", struct.pack(">IIBBBBB", 60000, 60000, 8, 2, 0, 0, 0)), (b"IDAT", zlib.compress(bytes(9_000_000))), (b"IEND", b"")))
        began = time.monotonic()
        for name, body in (("a.jpeg", b"\xff\xd8\xff" + os.urandom(5000)), ("b.png", huge), ("c.heic", b"\0\0\0\x18ftypheic" + os.urandom(3000)),
                           ("d.jpeg", f"#EXTM3U\n#EXTINF:1,\nfile://{self.box}/secret.png\n".encode()), ("e.jpeg", f"ffconcat version 1.0\nfile {self.box}/secret.png\n".encode()),
                           ("f.png", b"")):
            self.assertEqual(self.of(name, body, "image/heic" if "heic" in name else "image/jpeg"), "", name)
        self.assertLess(time.monotonic() - began, 60)
        self.assertEqual(self.of("g.svg", b"<svg/>", "image/svg+xml"), "")

    def test_a_decoder_that_never_stops_is_stopped(self):
        """Found by the review of December 25: everything a taken-over decoder wrote was kept, for thirty seconds."""
        began = time.monotonic()

        async def one(command):
            with patch.object(previews, "command", lambda what, filter: command):
                return await self.maker().pixels(HERE / "app.py", "0:v:0")
        self.assertEqual(asyncio.run(one(["/usr/bin/cat", "/dev/zero"])), b"")
        self.assertLess(time.monotonic() - began, 10)
        whole = previews.SIDE ** 2 * 3
        for size in (whole - 1, whole, whole + 1):
            self.assertEqual(len(asyncio.run(one(["/usr/bin/head", "-c", str(size), "/dev/zero"]))), whole if size == whole else 0)


if __name__ == "__main__":
    unittest.main()
