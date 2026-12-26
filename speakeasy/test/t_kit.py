"""The speech kit's download against a little server of its own: sizes, a lost connection, damage, a full disk and a new Python."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import kit  # noqa: E402


def python_part():
    """The small part, with stand-ins that import."""
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:xz") as tar:
        for name in ("numpy", "sentencepiece", "sherpa_onnx"):
            item = tarfile.TarInfo(f"{kit.SITE}/{name}/__init__.py")
            tar.addfile(item, io.BytesIO())
    return out.getvalue()


FILES = {"parts.tar.xz": python_part(), "tokens.txt": b"a 1\n", "encoder.onnx": bytes(range(256)) * 4000}
FULL = {"full-tokens.txt": b"b 1\n", "full-encoder.onnx": bytes(range(256)) * 9000}


def pins(files):
    return [dict(name=name, bytes=len(data), sha256=hashlib.sha256(data).hexdigest(), **(dict(unpacked=1000) if "tar" in name else {}))
            for name, data in files.items()]


class Kit(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.asked, self.drop, self.ranges, self.gone, self.sent = [], [], True, False, FILES | FULL
        test = self

        class Server(BaseHTTPRequestHandler):
            def do_GET(self):
                name, start = self.path.rsplit("/", 1)[1], 0
                test.asked.append((name, self.headers.get("Range")))
                if test.gone:
                    return self.send_error(404)
                if test.ranges and self.headers.get("Range"):
                    start = int(self.headers["Range"][6:-1])
                self.send_response(206 if start else 200)
                self.send_header("Content-Length", str(len(test.sent[name]) - start))
                self.end_headers()
                data = test.sent[name][start:]
                if test.drop and name == "encoder.onnx":        # the connection breaks after this many bytes
                    data = data[:test.drop.pop(0)]
                self.wfile.write(data)
                self.close_connection = True

            def log_message(self, *_):
                pass
        server = ThreadingHTTPServer(("127.0.0.1", 0), Server)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.base = f"http://127.0.0.1:{server.server_port}/kit"
        part, *small = pins(FILES)
        pin = dict(python=kit.PIN["python"], python_part=[part], small=dict(model="model", files=small), full=dict(model="better", files=pins(FULL)))
        folder = self.home / "parakeet"
        for name, value in dict(PIN=pin, HOME=folder, PARTS=folder / ".getting", STATE=self.home / "state.json", SPARE=0).items():
            self.enterContext(patch.object(kit, name, value))
        folder.mkdir()
        self.naps = []

        self.unpack = kit.unpack        # making a Python folder is slow, so only the test about it does

        def quick(archive):
            with tarfile.open(archive) as tar:
                tar.extractall(folder / "venv", filter="data")
            (folder / "venv/bin").mkdir(exist_ok=True)
            (folder / "venv/bin/python").touch()
            archive.unlink()
        self.enterContext(patch.object(kit, "unpack", quick))

    def run_it(self, which="small"):
        return kit.run(which, self.base, self.naps.append)

    def test_nothing_then_everything(self):
        self.enterContext(patch.object(kit, "unpack", self.unpack))
        self.assertEqual((kit.status()["state"], kit.status()["total"]), ("none", sum(map(len, FILES.values()))))
        self.assertTrue(self.run_it())
        self.assertEqual((kit.status()["state"], kit.missing()), ("ready", []))
        self.assertEqual((kit.folder("small") / "encoder.onnx").read_bytes(), FILES["encoder.onnx"])
        self.assertTrue((kit.HOME / "CREDITS.md").is_file())
        self.assertFalse(kit.PARTS.exists() or kit.STATE.exists())
        self.assertEqual(self.asked, [("tokens.txt", None), ("encoder.onnx", None), ("parts.tar.xz", None)])
        self.assertEqual(oct((kit.folder("small") / "tokens.txt").stat().st_mode & 0o022), "0o0")

    def test_a_lost_connection_goes_on_where_it_was(self):
        self.drop = [300_000, 200_000]
        self.assertTrue(self.run_it())
        self.assertEqual([more for name, more in self.asked if name == "encoder.onnx"], [None, "bytes=300000-", "bytes=500000-"])
        self.assertEqual(len(self.naps), 2)

    def test_a_server_that_cannot_continue_starts_over(self):
        self.drop, self.ranges = [300_000], False
        self.assertTrue(self.run_it())
        self.assertEqual((kit.folder("small") / "encoder.onnx").read_bytes(), FILES["encoder.onnx"])

    def test_a_stopped_job_keeps_what_it_has(self):
        self.drop = [300_000]

        def pulled(_):
            raise SystemExit
        with self.assertRaises(SystemExit):
            kit.run("small", self.base, pulled)
        kit.stop()
        now = kit.status()
        self.assertEqual((now["state"], now["done"]), ("paused", 300_000))
        self.assertIn("waiting at", kit.sentence())
        self.assertTrue(self.run_it())
        self.assertIn(("encoder.onnx", "bytes=300000-"), self.asked)

    def test_a_long_silence_ends_it_and_nothing_is_lost(self):
        self.drop = [300_000] + [0] * 9
        with patch.object(kit, "PATIENCE", 0):
            self.assertFalse(self.run_it())
        self.assertEqual((kit.status()["state"], kit.status()["done"]), ("failed", 300_000))
        self.assertIn("connection", kit.sentence())

    def test_a_changed_file_never_gets_in(self):
        self.sent["encoder.onnx"] = FILES["encoder.onnx"][:-1] + b"!"
        self.assertFalse(self.run_it())
        self.assertFalse((kit.folder("small") / "encoder.onnx").exists())
        self.assertEqual(sum(name == "encoder.onnx" for name, _ in self.asked), 2)
        self.assertIn("damaged", kit.sentence())
        self.sent = FILES | FULL
        self.assertTrue(self.run_it())
        self.sent["encoder.onnx"] += b"more"        # nothing longer than promised is kept either
        (kit.folder("small") / "encoder.onnx").unlink()
        self.assertFalse(self.run_it())

    def test_not_there_yet_and_a_full_disk_say_so(self):
        self.gone = True
        self.assertFalse(self.run_it())
        self.assertIn("isn’t there yet", kit.sentence())
        self.asked.clear()
        with patch.object(kit, "SPARE", 10 ** 15):
            self.assertFalse(self.run_it())
        self.assertIn("too full", kit.sentence())
        self.assertFalse(self.asked)

    def test_a_new_python_needs_only_the_small_part(self):
        self.assertTrue(self.run_it())
        shutil.rmtree(kit.HOME / "venv" / kit.SITE / "sherpa_onnx")
        self.asked.clear()
        self.assertEqual(kit.status()["total"], len(FILES["parts.tar.xz"]))
        self.assertTrue(self.run_it())
        self.assertEqual(self.asked, [("parts.tar.xz", None)])
        with patch.object(kit, "right_python", return_value=False):
            shutil.rmtree(kit.HOME / "venv")
            self.assertFalse(self.run_it())
        self.assertIn("another version", kit.sentence())

    def test_two_at_once_is_one(self):
        inside = []

        def nap(_):
            inside.append((kit.running(), kit.run("small", self.base), kit.status()["state"]))
        self.drop = [300_000]
        self.assertTrue(kit.run("small", self.base, nap))
        self.assertEqual(inside, [(True, True, "waiting")])
        self.assertFalse(kit.running())

    def test_removing_takes_only_the_kit(self):
        self.assertTrue(self.run_it())
        (kit.HOME / "mine.txt").write_text("mine")
        kit.remove()
        self.assertEqual([path.name for path in kit.HOME.iterdir()], ["mine.txt"])

    def test_an_unsafe_redirect_is_refused(self):
        with self.assertRaises(kit.Stop):
            kit.Secure().redirect_request(kit.urllib.request.Request("https://a.example/x"), None, 302, "", {}, "http://a.example/x")

    def test_the_address_is_where_updates_come_from(self):
        sys.path.insert(0, str(Path(kit.HERE).parent / "core/lib"))
        import update
        with patch.object(update, "update_source", return_value="https://example.org/bro/bros.git"), patch.object(kit, "PIN", dict(tag="speech-kit-1")):
            self.assertEqual(kit.address(), "https://example.org/bro/bros/releases/download/speech-kit-1")
        with patch.object(update, "update_source", return_value=""), self.assertRaises(kit.Stop):
            kit.address()

    def test_what_is_pinned(self):
        pin = json.loads((kit.HERE / "kit.json").read_text())
        files = pin["python_part"] + pin["small"]["files"] + pin["full"]["files"]
        self.assertTrue(all(len(item["sha256"]) == 64 and item["bytes"] > 0 and "/" not in item["name"] for item in files))
        self.assertEqual(len({item["name"] for item in files}), len(files))     # one release holds them all
        said = json.loads(subprocess.run([sys.executable, "-B", str(kit.HERE / "kit.py"), "status"], capture_output=True, text=True, check=True).stdout)
        self.assertEqual((said["total"], said["have"], said["other"]), (sum(item["bytes"] for item in pin["python_part"] + pin["small"]["files"]), "", None))
        self.assertIn("154 MB", said["text"])

    def test_big_bro_gets_what_he_uses(self):
        sys.path.append(str(kit.HERE.parent / "bigbro"))
        import parakeet
        pin = json.loads((kit.HERE / "kit.json").read_text())
        self.assertEqual((parakeet.FULL.name, parakeet.SMALL.name), (pin["full"]["model"], pin["small"]["model"]))
        self.assertEqual({item["name"] for item in pin["small"]["files"]}, {"small-tokens.txt", "small-model.int8.onnx"})

    def test_the_full_one_replaces_the_small_one_and_back(self):
        self.assertTrue(self.run_it())
        self.asked.clear()
        now = kit.status("full")
        self.assertEqual((kit.have(), now["state"], now["total"]), ("small", "none", sum(map(len, FULL.values()))))
        self.sent["full-tokens.txt"] = b"b 2\n"
        self.assertFalse(self.run_it("full"))       # a bad file changes nothing about what's here
        self.assertEqual((kit.have(), kit.status()["state"], kit.status("full")["state"]), ("small", "ready", "failed"))
        self.sent = FILES | FULL
        self.assertTrue(self.run_it("full"))
        self.assertEqual((kit.have(), kit.status()["state"], kit.folder("small").exists()), ("full", "ready", False))
        self.assertNotIn("parts.tar.xz", [name for name, _ in self.asked])
        self.assertEqual(kit.status("small")["total"], len(FILES["tokens.txt"]) + len(FILES["encoder.onnx"]))
        self.assertTrue(self.run_it("small"))
        self.assertEqual((kit.have(), kit.folder("full").exists()), ("small", False))

    def test_a_pc_with_the_full_one_is_asked_nothing(self):
        self.assertTrue(self.run_it("full"))
        self.asked.clear()
        self.assertEqual((kit.missing(), kit.status()["state"]), ([], "ready"))
        with patch.object(kit.subprocess, "run") as start, patch.dict(_tg_o.environ):
            for name in ("HYPRBRO_NO_LIVE", "HYPRBRO_TEST_JAIL"):
                _tg_o.environ.pop(name, None)
            kit.get()
            kit.get("full")
            start.assert_not_called()
            kit.get("small")
            self.assertEqual(start.call_args[0][0][-2:], ["fetch", "small"])

    def test_big_bros_download_counts_for_typing_too(self):
        seen, fetch = [], kit.fetch

        def look(*args):
            seen.append((kit.status()["kit"], kit.status()["state"], kit.status("small")["state"]))
            return fetch(*args)
        with patch.object(kit, "fetch", look):
            self.assertTrue(self.run_it("full"))
        self.assertEqual(seen[0], ("full", "getting", "none"))


if __name__ == "__main__":
    unittest.main()
