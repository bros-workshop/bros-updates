"""Small pictures of what came in, HEIC and films too.

A picture from a phone is a stranger's bytes, and decoders have had holes. So ffmpeg opens it in an empty room (room.py):
the picture comes in on its input, plain pixels come out, and there's nothing else in there. The window and the desktop
only ever see the pixels, in a PNG written here.
"""
import asyncio
import hashlib
import os
from pathlib import Path
import struct
import subprocess
import zlib

import room

SIDE = 420
LONG = 30        # seconds for one picture


def png(pixels, side=SIDE):
    rows = b"".join(b"\0" + pixels[at:at + side * 3] for at in range(0, len(pixels), side * 3))
    part = lambda name, body: struct.pack(">I", len(body)) + name + body + struct.pack(">I", zlib.crc32(name + body))
    return b"\x89PNG\r\n\x1a\n" + part(b"IHDR", struct.pack(">IIBBBBB", side, side, 8, 2, 0, 0, 0)) + part(b"IDAT", zlib.compress(rows, 2)) + part(b"IEND", b"")


def command(what, filter):
    size = f"scale={SIDE}:{SIDE}:force_original_aspect_ratio=increase:flags=area,crop={SIDE}:{SIDE},format=rgb24"
    return ["prlimit", "--as=3221225472", f"--cpu={LONG}", "--fsize=0", "--core=0", "--nofile=64", "nice", "-n", "10",
            *room.command("/usr/bin/ffmpeg", "-nostdin", "-v", "quiet", "-threads", "2", "-protocol_whitelist", "fd", "-fd", "0", "-i", "fd:",
                          "-filter_complex", f"[{what}]{size}", "-frames:v", "1", "-f", "rawvideo", "-fd", "1", "fd:", filter=filter)]


class Previews:
    def __init__(self, folder=None):
        self.folder = Path(folder or Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "hyprbro/phone")
        self.turn = asyncio.Semaphore(2)

    def spot(self, path):
        about = path.stat()
        return self.folder / (hashlib.sha256(f"{path}\0{about.st_size}\0{about.st_mtime_ns}".encode()).hexdigest()[:32] + ".png")

    async def of(self, path, kind):
        """The PNG's path, or "" when there's nothing to see."""
        if not kind.startswith(("image/", "video/")) or kind.startswith("image/svg"):
            return ""
        try:
            spot = self.spot(path)
            if spot.exists():
                return str(spot)
            async with self.turn:
                pixels = b""
                for what in (["0:g:0"] if kind in ("image/heic", "image/heif") else []) + ["0:v:0"]:    # an iPhone's photo is a grid of tiles
                    pixels = pixels or await self.pixels(path, what)
            if not pixels:
                return ""
            self.folder.mkdir(parents=True, exist_ok=True, mode=0o700)
            fresh = spot.with_suffix(".new")
            fresh.write_bytes(await asyncio.to_thread(png, pixels))
            fresh.replace(spot)
            return str(spot)
        except (OSError, RuntimeError, asyncio.TimeoutError):
            return ""

    async def pixels(self, path, what):
        filter = room.sheet()
        try:
            with open(path, "rb") as file:
                job = await asyncio.create_subprocess_exec(*command(what, filter), stdin=file, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, pass_fds=(filter,))
        finally:
            os.close(filter)
        whole, pixels = SIDE * SIDE * 3, b""
        try:         # One byte too many, and it isn't the picture we asked for. Nothing past that is kept.
            async with asyncio.timeout(LONG):
                while len(pixels) <= whole and (part := await job.stdout.read(whole + 1 - len(pixels))):
                    pixels += part
        finally:
            if job.returncode is None:
                job.kill()
            while await job.stdout.read(65536):
                pass
            await job.wait()
        return pixels if len(pixels) == whole else b""

    def tidy(self, files):
        """No picture stays here after its photo is gone from the folder, or from the ones the window shows."""
        try:
            keep = {self.spot(path).name for path in files}
            for old in self.folder.iterdir():
                if old.name not in keep:
                    old.unlink()
        except OSError:
            pass
