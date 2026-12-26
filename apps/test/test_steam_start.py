"""Steam's first start: the real launcher and setup step, with a made-up starter from a server on this machine."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import threading
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "apps/lib"))
import steam_start as start

STEAM_SH = b'#!/bin/sh\necho "$STEAMSCRIPT $*" >>"$HOME/opened"\n'


def tar(mode, files):
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode=mode) as archive:
        for name, body, bits in files:
            entry = tarfile.TarInfo(name)
            entry.size, entry.mode = len(body), bits
            archive.addfile(entry, io.BytesIO(body))
    return data.getvalue()


class Card:
    """What the person sees, and when they press something."""
    def __init__(self, answers=()):
        self.said, self.answers = [], list(answers)

    def say(self, prompt=None, **change):
        self.said.append((prompt, change))

    def pressed(self, seconds=0):
        return self.answers.pop(0) if seconds and self.answers else None


class FirstStart(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.home = Path(scratch.name) / "home"
        (self.home / ".local/bin").mkdir(parents=True)
        self.steam = self.home / ".local/share/Steam"
        self.starter = tar("w:xz", [("steam.sh", STEAM_SH, 0o755), ("ubuntu12_32/steam", os.urandom(300_000), 0o755)])
        valve = tar("w:gz", [("steam-launcher/README", b"hello", 0o644),
                             ("steam-launcher/" + start.STARTER, self.starter, 0o644)])
        self.files, self.asked, self.cut = {"/valve": valve, "/archive": valve}, [], 0
        test = self

        class Server(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.0"

            def do_GET(self):
                first = int((self.headers.get("Range") or "bytes=0-")[6:-1])
                test.asked.append((self.path, first))
                body = test.files.get(self.path)
                if body is None:
                    return self.send_error(404)
                self.send_response(206 if first else 200)
                self.send_header("Content-Length", str(len(body) - first))
                self.end_headers()
                if test.cut:
                    body, test.cut = body[:test.cut], 0
                self.wfile.write(body[first:])

            def log_message(self, *_):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Server)
        threading.Thread(target=self.server.serve_forever, args=(0.05,), daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        address = f"http://127.0.0.1:{self.server.server_port}"
        self.change = {"SOURCES": (address + "/valve", address + "/archive"), "SIZE": len(self.starter),
                       "SHA256": hashlib.sha256(self.starter).hexdigest()}
        for name, value in (self.change | {"PACKAGED": self.home / "no-package"}).items():
            self.enterContext(patch.object(start, name, value))
        self.env = {"HOME": str(self.home), "PATH": "/usr/bin", "XDG_CACHE_HOME": str(self.home / ".cache")}
        self.enterContext(patch.dict(os.environ, self.env))
        os.environ.pop("XDG_DATA_HOME", None)
        self.addCleanup(os.umask, os.umask(0o077))

    def launcher(self, *words):
        """The installed launcher, with a desktop whose setup step knows the made-up starter."""
        desktop = self.home / "desktop"
        (desktop / "apps/lib").mkdir(parents=True, exist_ok=True)
        (desktop / "apps/lib/steam_start.py").write_text(
            f"import sys\nfrom pathlib import Path\nsys.path.insert(0, {str(ROOT / 'apps/lib')!r})\n"
            f"import steam_start as start\nvars(start).update({self.change!r}, PACKAGED=Path('/nowhere'))\n"
            "sys.exit(start.main(sys.argv[1:]))\n")
        bro = self.home / ".local/bin/bro"
        bro.write_text(f"#!/bin/sh\necho {desktop}\n")
        bro.chmod(0o755)
        return subprocess.Popen([ROOT / "installer/apps/steam", *words], env=self.env, stderr=subprocess.DEVNULL)

    def test_the_first_start_fetches_the_starter_once_and_opens_steam(self):
        self.assertEqual(self.launcher("-silent").wait(timeout=30), 0)
        self.assertEqual(self.launcher("steam://open/games").wait(timeout=30), 0)
        self.assertEqual((self.home / "opened").read_text(),
                         "/usr/local/bin/steam -silent\n/usr/local/bin/steam steam://open/games\n")
        self.assertEqual(self.asked, [("/valve", 0)])
        self.assertEqual((self.home / ".steam/steam").resolve(), self.steam)
        self.assertEqual((self.steam / "bootstrap.tar.xz").read_bytes(), self.starter)
        self.assertEqual(self.steam.stat().st_mode & 0o777, 0o700)
        self.assertEqual([path.name for path in (self.home / ".cache/hyprbro/steam-start").iterdir()], ["lock"])

    def test_two_starts_share_one_download(self):
        both = [self.launcher("-silent"), self.launcher("-silent")]
        self.assertEqual([one.wait(timeout=30) for one in both], [0, 0])
        self.assertEqual(self.asked, [("/valve", 0)])

    def test_a_steam_that_was_here_before_is_used_as_it_is(self):
        self.steam.mkdir(parents=True)
        (self.steam / "steam.sh").write_bytes(STEAM_SH)
        (self.steam / "steam.sh").chmod(0o755)
        self.assertEqual(self.launcher().wait(timeout=30), 0)
        self.assertEqual((self.home / ".steam/steam").resolve(), self.steam)
        self.assertEqual(self.asked, [])

    def test_a_kept_starter_is_not_fetched_again(self):
        self.steam.mkdir(parents=True)
        (self.steam / "bootstrap.tar.xz").write_bytes(self.starter)
        (self.steam / "steamapps").mkdir()
        start.setup()
        self.assertTrue(start.ready(self.steam) and (self.steam / "steamapps").is_dir())
        self.assertEqual(self.asked, [])

    def test_the_day_valve_takes_the_version_away(self):
        for body in (None, tar("w:gz", [(start.STARTER, b"x" * len(self.starter), 0o644)]), b"not an archive"):
            with self.subTest(body=body and body[:9]):
                self.files["/valve"] = body
                self.asked.clear()
                work = self.home / "work"
                work.mkdir(exist_ok=True)
                self.assertEqual(start.fetch(work, lambda *_: None).read_bytes(), self.starter)
                self.assertEqual([path for path, _ in self.asked], ["/valve", "/archive"])

    def test_nothing_is_unpacked_before_it_is_checked(self):
        self.files = dict.fromkeys(self.files, tar("w:gz", [(start.STARTER, b"x" * len(self.starter), 0o644)]))
        with self.assertRaises(start.Refused):
            start.setup()
        self.assertFalse(self.steam.exists())

    def test_a_cut_download_goes_on_where_it_stopped(self):
        self.cut = 100_000
        self.files["/archive"] = None
        card = Card(["accept"])
        with patch.object(start, "connected", return_value=True):
            start.setup(card)
        self.assertEqual([row for row in self.asked if row[0] == "/valve"], [("/valve", 0), ("/valve", 100_000)])
        self.assertTrue(start.ready(self.steam))

    def test_offline_says_so_and_goes_on_by_itself(self):
        sources, start.SOURCES = start.SOURCES, ("http://127.0.0.1:1/nobody",)
        connections = iter([False, False, True])

        def connected():
            here = next(connections)
            if here:
                start.SOURCES = sources
            return here

        card = Card()
        with patch.object(start, "connected", connected), patch.object(card, "pressed", lambda seconds=0: None):
            start.setup(card)
        self.assertIn((start.OFFLINE, {"detail": "", "accept": "Try again"}), card.said)
        self.assertEqual(card.said[-1][1]["detail"], "Unpacking")
        self.assertTrue(start.ready(self.steam))

    def test_closing_the_card_leaves_steam_alone(self):
        card = Card()
        with patch.object(card, "pressed", lambda seconds=0: "cancel"), self.assertRaises(start.Closed):
            start.setup(card)
        self.assertFalse(self.steam.exists())

    def test_a_full_disk_is_said_in_plain_words(self):
        card = Card(["cancel"])
        with patch.object(start, "unpack", side_effect=OSError(28, "No space left on device")), \
                patch.object(start, "connected", return_value=True), self.assertRaises(start.Closed):
            start.setup(card)
        self.assertEqual(card.said[-1][0], start.FULL)


if __name__ == "__main__":
    unittest.main()
