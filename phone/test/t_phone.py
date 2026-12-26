"""A pretend phone against the real server and desk, on the loopback address."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import asyncio
import errno
import faulthandler
import json
import os
from pathlib import Path
import secrets
import select
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HERE), str(HERE / "lib"), str(HERE / "test")]
import app
import front
import inbox
import network
import phones
import sealed
import server
from pretend import Phone, Shut

PAGE = """
const [address, page] = process.argv.slice(1), there = new URL(address), text = Symbol.toPrimitive
const thing = () => new Proxy(function () {}, { get: (t, k) => k === text ? () => "" : k === "children" ? [] : k in t ? t[k] : t[k] = thing(), apply: () => thing() })
const all = { document: Object.assign(thing(), { querySelectorAll: () => [], hidden: false }), location: { hash: there.hash, pathname: there.pathname },
    navigator: { userAgent: "iPhone", standalone: true }, sessionStorage: {}, addEventListener() {}, matchMedia: () => ({ matches: false }),
    fetch: (path, how) => fetch(there.origin + path, { method: how.method, body: how.body, signal: how.signal }) }
new Function(...Object.keys(all), page + "\\nsetInterval(() => { if (line && seen >= 0) { console.log('in'); process.exit(0) } }, 50)")(...Object.values(all))
"""
LOOP = {"interface": "lo", "address": "127.0.0.1", "network": "127.0.0.0/8", "wireless": True, "name": "Home", "open": False}


class Bench(unittest.TestCase):
    place = LOOP

    def setUp(self):
        box = tempfile.TemporaryDirectory()
        self.addCleanup(box.cleanup)
        self.box = Path(box.name)
        env = {"HOME": box.name, "XDG_CONFIG_HOME": f"{box.name}/.config", "HYPRBRO_STATE": f"{box.name}/state",
               "XDG_RUNTIME_DIR": box.name}
        # Somebody turned Phone on (t_first.py is about the time before that).
        for mark in (self.box / "root/on", self.box / "state/phone/on"):
            mark.parent.mkdir(parents=True, exist_ok=True)
            mark.touch()
        for fake in (patch.dict(os.environ, env), patch.object(app, "ROOTS", self.box / "root"), patch.object(inbox, "KEEP_FREE", 0),
                     patch.object(network, "firewall", return_value=False), patch.object(app.Desk, "say")):
            fake.start()
            self.addCleanup(fake.stop)
        self.start()
        self.addCleanup(self.stop)

    def start(self):
        ready = threading.Event()

        def work():
            async def life():
                self.loop = asyncio.get_running_loop()
                self.desk = app.Desk(port=0, window=False, find=lambda: dict(self.place))
                self.desk.follow_network = lambda: asyncio.sleep(0)
                job = asyncio.ensure_future(self.desk.run())
                while self.desk.place is None or (not self.desk.code and not self.desk.place["open"]):
                    await asyncio.sleep(.01)
                    if job.done():
                        await job
                ready.set()
                await job
            asyncio.run(life())
        self.thread = threading.Thread(target=work, daemon=True)
        self.thread.start()
        self.assertTrue(ready.wait(30))

    def stop(self):
        if self.thread.is_alive():
            self.loop.call_soon_threadsafe(self.desk.over.set)
            self.thread.join(10)
        self.assertFalse(self.thread.is_alive())

    def do(self, **ask):
        asyncio.run_coroutine_threadsafe(self.desk.handle(ask), self.loop).result(5)

    def address(self):
        return self.desk.code.address("127.0.0.1", self.desk.listening)

    def phone(self, **more):
        phone = Phone(self.address(), **more)
        self.addCleanup(phone.shut)
        phone.hello()
        self.until(lambda: self.desk.server.codes[phone.path].session, "Phone didn't hear of it")
        return phone

    @property
    def landed(self):
        folder = self.box / "Downloads/From phone"
        return sorted(p.name for p in folder.iterdir()) if folder.exists() else []

    def until(self, true, what):
        end = time.monotonic() + 20
        while not true():
            self.assertLess(time.monotonic(), end, what)
            time.sleep(.05)

    def closed(self):
        with socket.socket() as line:
            return line.connect_ex(("127.0.0.1", self.desk.listening)) != 0

    def on_desk(self, act):
        """Run something in the desk's own loop."""
        asyncio.run_coroutine_threadsafe(act(), self.loop).result(20)


class Sending(Bench):
    def test_photos_land_whole_and_nothing_is_overwritten(self):
        phone, first, second = self.phone(), secrets.token_bytes(3_300_000), secrets.token_bytes(900)
        self.assertTrue(phone.send("IMG_1.jpeg", first)["done"])
        self.assertTrue(phone.send("IMG_1.jpeg", second)["done"])
        self.assertTrue(phone.send("empty.txt", b"")["done"])
        self.assertEqual(self.landed, ["IMG_1 2.jpeg", "IMG_1.jpeg", "empty.txt"])
        folder = self.box / "Downloads/From phone"
        self.assertEqual((folder / "IMG_1.jpeg").read_bytes(), first)
        self.assertEqual((folder / "IMG_1 2.jpeg").read_bytes(), second)

    def test_a_name_cannot_leave_the_folder_or_hide_or_run(self):
        phone = self.phone()
        for name in ("../../.bashrc", "/etc/passwd", "..\\..\\evil.exe", "..", "holiday\u202egpj.exe", "a\nb\x00.sh", "x" * 400 + ".jpeg"):
            self.assertEqual(phone.send(name, b"#!/bin/sh\n").get("done"), True, repr(name))
        self.assertEqual([p for p in self.box.iterdir() if p.name in (".bashrc", "evil.exe")], [])
        names = self.landed
        self.assertEqual(len(names), 7)
        for name in names:
            self.assertRegex(name, r"^[^./\\][^/\\\n\x00\u202e]*$")
            self.assertLess(len(name.encode()), 200)
            mode = (self.box / "Downloads/From phone" / name).stat().st_mode
            self.assertEqual(stat.S_IMODE(mode), 0o644)

    def test_a_locked_phone_goes_on_where_it_stopped(self):
        phone, body = self.phone(), secrets.token_bytes(2_000_000)
        ask = {"do": "send", "files": [{"id": "a", "name": "film.mov", "size": len(body), "kind": "video/quicktime"}]}
        phone.ask(ask)
        phone.ask({"do": "put", "id": "a", "at": 0}, body[:1_000_000])
        phone.shut()
        self.assertEqual(self.landed[0][-5:], ".part")
        phone.hello()
        answer, _ = phone.ask(ask)
        self.assertEqual(answer["have"], {"a": 1_000_000})
        # The last piece again, because its answer may have been what got lost.
        self.assertEqual(phone.ask({"do": "put", "id": "a", "at": 0}, body[:1_000_000])[0]["have"], 1_000_000)
        self.assertEqual(phone.ask({"do": "put", "id": "a", "at": 1_500_000}, b"gap")[0]["problem"], "odd")
        self.assertTrue(phone.ask({"do": "put", "id": "a", "at": 1_000_000}, body[1_000_000:])[0]["done"])
        self.assertEqual((self.box / "Downloads/From phone/film.mov").read_bytes(), body)

    def test_too_big_is_refused_before_the_first_byte(self):
        phone = self.phone()
        with patch.object(inbox, "room", return_value=1000):
            self.assertEqual(phone.send("big.mov", b"x" * 5000), {"problem": "full", "missing": 4000})
        self.assertEqual(self.landed, [])

    def test_closing_the_window_ends_it_and_leaves_no_pieces(self):
        phone = self.phone()
        phone.ask({"do": "send", "files": [{"id": "a", "name": "x.mov", "size": 99, "kind": ""}]})
        phone.ask({"do": "put", "id": "a", "at": 0}, b"half")
        self.assertEqual(len(self.landed), 1)
        self.stop()
        self.assertEqual(self.landed, [])
        with self.assertRaises(OSError):
            Phone(f"http://127.0.0.1:{phone.port}/{phone.path}#" + "A" * 43).raw(b"GET / HTTP/1.1\r\n\r\n")
        self.assertFalse((self.box / "bros-phone.sock").exists())


class Strangers(Bench):
    def test_a_wrong_try_gets_not_one_byte(self):
        good = Phone(self.address())
        host = f"127.0.0.1:{good.port}"
        get = "GET /{} HTTP/1.1\r\nHost: " + host + "\r\n\r\n"
        self.assertIn(b"200 OK", good.raw(get.format(good.path).encode()))
        for path in ("", "favicon.ico", "../" + good.path, good.path[:-1] + ("A" if good.path[-1] != "A" else "B"), good.path + "/x"):
            self.assertEqual(good.raw(get.format(path).encode()), b"", path)
        self.assertEqual(good.raw(b"\x16\x03\x01" + bytes(200)), b"")
        self.assertEqual(good.raw(b"A" * 40000), b"")
        # Somebody's web page, open in this PC's own browser: its name is in Origin, or in Host when its name points here.
        for headers in ("Host: evil.example", f"Host: evil.example:{good.port}", f"Host: {host}\r\nOrigin: https://evil.example",
                        f"Host: {host}\r\nOrigin: null", f"Host: {host}\r\nHost: evil.example", "X: y"):
            self.assertEqual(good.raw(f"GET /{good.path} HTTP/1.1\r\n{headers}\r\n\r\n".encode()), b"", headers)
        self.assertIn(b"200 OK", good.raw(f"GET /{good.path} HTTP/1.1\r\nhost: {host}\r\norigin: http://{host}\r\n\r\n".encode()))
        thief = Phone(self.address())
        thief.key = secrets.token_bytes(32)
        with self.assertRaises(Shut):
            thief.hello()
        good.hello()   # The wrong key didn't use up the code.

    def test_the_page_tells_nothing_about_the_pc(self):
        phone = Phone(self.address())
        page = phone.raw(f"GET /{phone.path} HTTP/1.1\r\nHost: 127.0.0.1:{phone.port}\r\n\r\n".encode())
        self.assertIn(b"200 OK", page)
        self.assertNotIn(socket.gethostname().encode(), page.partition(b"\r\n\r\n")[2] if len(socket.gethostname()) > 4 else b"")
        self.assertNotIn(self.address().partition("#")[2].encode(), page)
        self.assertNotRegex(page.decode(), r"(src|href)=\"https?:")

    def test_a_listener_cannot_send_a_request_again(self):
        phone = self.phone()
        phone.ask({"do": "text", "text": "https://example.org"})
        with self.assertRaises(Shut):
            phone.post(phone.session, phone.last)
        self.assertEqual(len(self.desk.words), 1)
        self.assertEqual(self.desk.words[0]["link"], "https://example.org")

    def overhear(self, phone):
        """Everything a listener on the Wi-Fi needs to say a phone's hello again. The key isn't in it."""
        heard, post = [], phone.post
        phone.post = lambda action, body: (heard.append(body) if action == "hi" else None, post(action, body))[1]
        phone.hello()
        thief = Phone(f"http://127.0.0.1:{self.desk.listening}/{phone.path}#{'A' * 43}")
        self.addCleanup(thief.shut)
        return heard[0], thief

    def test_an_overheard_hello_changes_nothing(self):
        """Found by the review of December 25: it threw the phone out, and looked like the phone afterward."""
        phone = self.phone(kind="android")
        hi, thief = self.overhear(phone)
        phone.ask({"do": "text", "text": "me"})       # Phone answers this one itself, so it has heard of the hello too.
        code = self.desk.server.codes[phone.path]
        visit = code.session
        for _ in range(3):
            with self.assertRaises(Shut):
                thief.post("hi", hi)
        self.assertEqual(phone.ask({"do": "text", "text": "still me"})[0], {})
        self.assertIs(code.session, visit)
        # The same on another evening, when the server has forgotten that it heard this one.
        self.do(op="remember", id=phone.path, on=True)
        phone.shut()
        self.stop()
        self.start()
        thief.shut()
        thief.port = self.desk.listening
        self.assertEqual(len(thief.post("hi", hi)) > 48, True)
        time.sleep(.5)
        code = self.desk.server.codes[phone.path]
        self.assertEqual((code.session, code.peer, [p["here"] for p in self.desk.picture()["phones"]]), (None, "", [False]))
        self.do(op="android", on=True)
        self.assertFalse((self.box / "state/phone/android").exists())     # Nobody is asked to pair.
        phone.port = self.desk.listening
        phone.hello()
        self.until(lambda: code.session and code.peer, "the phone itself")

    def test_hellos_from_other_evenings_push_nobody_out(self):
        """Found by the second review: eight of them, right behind the phone's own hello, and its first message found no session."""
        phone, heard = self.phone(), []
        self.do(op="remember", id=phone.path, on=True)
        for _ in range(40):
            hi, thief = self.overhear(phone)
            heard.append(hi)
        phone.shut()
        self.stop()
        self.start()
        phone.port = thief.port = self.desk.listening
        phone.hi()
        for hi in heard:
            self.assertGreater(len(thief.post("hi", hi)), 48)
        self.assertEqual(phone.ask({"do": "text", "text": "I was first"})[0], {})

    def test_a_hello_that_nobody_follows_up_is_soon_over(self):
        code = server.Code("somebody")
        code.key, code.kept = secrets.token_bytes(32), True
        desk = server.Server(b"", b"", None, "", "127.0.0.0/8")
        def hello():
            salt = secrets.token_bytes(16)
            return desk.hello(code, salt + sealed.seal(sealed.subkey(code.key, salt), 0, sealed.pack({"me": "m" * 16})))
        for _ in range(server.WAITING + 9):
            hello()
        self.assertEqual(len(code.waiting), server.WAITING)
        with patch.object(server.time, "monotonic", return_value=time.monotonic() + server.SOON + 1):
            hello()
            self.assertEqual(len(code.waiting), 1)
        late = self.phone()
        late.hi()
        time.sleep(server.SOON + .5)
        with self.assertRaises(Shut):
            late.ask({"do": "text", "text": "too late"})

    def test_a_new_session_takes_over_with_its_first_message(self):
        phone = self.phone()
        again = Phone(f"http://127.0.0.1:{self.desk.listening}/{phone.path}#{phones.b64(phone.key)}", me=phone.me)
        self.addCleanup(again.shut)
        again.hi()
        with self.assertRaises(Shut):
            again.post(again.session, b"\1" + bytes(80))      # not sealed with its key
        self.assertEqual(phone.ask({"do": "text", "text": "one"})[0], {})
        self.assertEqual(again.ask({"do": "text", "text": "two"})[0], {})
        with self.assertRaises(Shut):
            phone.ask({"do": "text", "text": "three"})
        self.assertEqual([w["text"] for w in self.desk.words], ["two", "one"])

    def test_a_code_is_for_one_phone_and_a_few_minutes(self):
        address = self.address()
        first = self.phone()
        with self.assertRaises(Shut):
            Phone(address).hello()
        first.hello()   # The same page after a reload.
        self.do(op="another")
        late, code = Phone(self.address()), self.desk.code

        async def later():
            code.until = time.monotonic() - 1
            self.desk.server.tell_code(code)
        self.on_desk(later)
        with self.assertRaises(Shut):
            late.hello()
        self.until(lambda: not self.desk.code, "the code stayed on the screen")
        self.assertEqual(self.desk.picture()["code"], [])      # and no new one until somebody asks for it

    def test_five_minutes_without_a_phone_shut_the_port(self):
        phone = self.phone()
        self.do(op="remember", id=phone.path, on=True)
        phone.ask({"do": "bye"})
        phone.shut()
        self.desk.last = time.monotonic() - app.QUIET - 1
        self.until(lambda: self.desk.rest == "quiet" and self.closed(), "still listening")
        self.do(op="another")
        self.assertEqual((self.desk.rest, len(self.desk.server.codes)), ("", 2))     # a new code, and the phone it remembers
        phone.port = self.desk.listening
        phone.hello()

    def test_a_crowd_that_says_nothing_cannot_keep_your_phone_out(self):
        crowd = []
        for number in range(40):
            line = socket.socket()
            line.bind((f"127.0.1.{number // 6 + 1}", 0))
            line.connect(("127.0.0.1", self.desk.listening))
            line.sendall(b"GET /")
            crowd.append(line)
            self.addCleanup(line.close)
        began = time.monotonic()
        self.assertTrue(self.phone().send("IMG_1.jpeg", b"x" * 5000)["done"])
        for line in crowd:
            line.settimeout(30)
            try:
                self.assertEqual(line.recv(9), b"")
            except ConnectionResetError:
                pass
        self.assertLess(time.monotonic() - began, 25)

    def test_a_page_server_that_dies_or_talks_nonsense_takes_the_port_with_it(self):
        phone, home = self.phone(), self.box / "Downloads/From phone"
        phone.send("IMG_1.jpeg", b"x")
        self.desk.server.job.kill()
        self.until(lambda: self.desk.rest == "lost" and self.closed(), "still there")
        self.assertEqual(self.desk.picture()["code"], [])

        # What a server that belongs to somebody else could say. It may waste our time, never touch anything outside the folder.
        async def lies():
            for wild in (None, True, -1, 1.5, 1 << 70, "x", "../../../.bashrc", "a\0b", [], {}, [[]], {"a": 1}):
                for do in ("hello", "here", "send", "put", "stop", "text", "get", "bye", "run", "__init__", wild):
                    server, reader = front.Front(home, self.desk), asyncio.StreamReader()
                    code = phones.Code(token="abcdefgh")
                    code.session = front.Visit()
                    server.codes[code.token] = code
                    server.offers = {"a": {"id": "a", "file": str(self.box / "state")}}
                    said = {"do": do, "n": 1, "code": "abcdefgh", "id": wild, "at": wild, "text": wild, "name": wild, "kind": wild, "peer": wild,
                            "files": wild if do != "send" else [{"id": "a", "name": wild, "size": wild, "when": wild, "kind": wild}]}
                    for other in ({}, {"n": wild}, {"code": wild}, {"files": [wild]}, {"files": [{"id": "b", "name": "b", "size": 1}, wild]}):
                        packed = sealed.pack(said | other, b"load")
                        reader.feed_data(len(packed).to_bytes(4, "little") + packed)
                    reader.feed_data(b"\xff" * 9)
                    reader.feed_eof()
                    await asyncio.wait_for(server.follow(reader), 5)
                    server.leave(code)
        before = sorted(str(p) for p in self.box.rglob("*") if "From phone" not in str(p))
        with patch.object(app, "launch") as launched, patch.object(self.desk, "notice"):
            self.on_desk(lies)
        launched.assert_not_called()
        self.assertEqual(sorted(str(p) for p in self.box.rglob("*") if "From phone" not in str(p)), before)

    def test_an_odd_word_from_a_phone_gets_a_no(self):
        """Found by the review of December 25: this one stopped Phone listening to its server, and left the port open."""
        phone = self.phone()
        self.assertEqual(phone.ask({"do": "send", "files": ["x"]})[0], {"problem": "odd"})
        self.assertTrue(phone.send("IMG_1.jpeg", b"x")["done"])

    def test_a_remembered_phone_comes_back_and_a_forgotten_one_does_not(self):
        address = self.address()
        phone = self.phone()
        self.do(op="remember", id=phone.path, on=True)
        file = self.box / "state/phone/phones.json"
        self.assertEqual(stat.S_IMODE(file.stat().st_mode), 0o600)
        self.stop()
        self.start()
        again = Phone(address.replace(f":{phone.port}/", f":{self.desk.listening}/"))
        self.assertTrue(again.hello()["kept"])
        self.do(op="forget", id=phone.path)
        self.assertFalse(file.exists())
        again.shut()
        with self.assertRaises(Shut):
            again.hello()


class Keys(unittest.TestCase):
    def test_no_key_seals_two_messages_with_one_number(self):
        """The same hellos again and again, to a server that remembers them and to three that start fresh."""
        used, seal, sent = [], sealed.seal, []
        key, salt, me = secrets.token_bytes(32), secrets.token_bytes(16), "f" * 32
        hi = salt + seal(sealed.subkey(key, salt), 0, sealed.pack({"me": me, "kind": "iphone", "name": "iPhone"}))

        class Pipe:
            write = staticmethod(sent.append)

        async def evening():
            desk = server.Server(b"", b"", Pipe, "127.0.0.1:1", "127.0.0.0/8")
            code = desk.codes["a"] = server.Code("a")
            code.key, code.kept = key, True
            back = desk.hello(code, hi)
            self.assertIsNone(desk.hello(code, hi))
            self.assertEqual((code.session, sent), (None, []))
            session = code.waiting[next(iter(code.waiting))]
            for number in (1, 2, 1, 2, 9, 0):
                ask = number.to_bytes(8, "little") + seal(session.up, number, sealed.pack({"do": "wait", "seen": -1}))
                self.assertEqual(await desk.talk(session, ask, "127.0.0.1") is None, number in (0,) or number in seen)
                seen.add(number)
            self.assertIs(code.session, session)
            sent.clear()
            return back
        backs = []
        with patch.object(sealed, "seal", lambda key, number, body: (used.append((key, number)), seal(key, number, body))[1]):
            for _ in range(3):
                seen = set()
                backs.append(asyncio.run(evening()))
        self.assertEqual((len(used), len(set(used)), len(set(backs))), (12, 12, 3))


@unittest.skipUnless(shutil.which("node"), "needs a JavaScript engine")
class RealPage(Bench):
    def test_the_page_itself_gets_in(self):
        """The page's own program, with a pretend page around it. It says hi, asks what's new, and goes on asking."""
        page = "".join((HERE / "page" / name).read_text() for name in ("sealed.js", "page.js"))
        address = self.address()
        job = subprocess.run(["node", "-e", PAGE, address, page], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)
        self.assertEqual((job.stdout, job.returncode), ("in\n", 0), job.stderr[-600:])
        phone = self.desk.picture()["phones"][0]
        self.assertEqual((phone["name"], phone["kind"]), ("iPhone", "iphone"))


class Offering(Bench):
    def test_the_phone_gets_what_the_pc_holds_out_and_nothing_else(self):
        body = secrets.token_bytes(1_200_000)
        file = self.box / "trip.jpg"
        file.write_bytes(body)
        (self.box / "secret").write_text("no")
        phone = self.phone()
        seen = phone.ask({"do": "wait", "seen": -1})[0]["seen"]
        self.do(op="offer", paths=[str(file), str(self.box / "missing")])
        news = phone.ask({"do": "wait", "seen": seen})[0]
        self.assertEqual([(o["name"], o["size"], o["kind"]) for o in news["offers"]], [("trip.jpg", len(body), "image/jpeg")])
        self.assertNotIn(str(self.box), json.dumps(news))
        mark = news["offers"][0]["id"]
        got = b""
        while len(got) < len(body):
            got += phone.ask({"do": "get", "id": mark, "at": len(got)})[1]
        self.assertEqual(got, body)
        self.assertEqual(phone.ask({"do": "get", "id": str(self.box / "secret"), "at": 0})[0], {"problem": "odd"})
        self.do(op="take-back", id=mark)
        self.assertEqual(phone.ask({"do": "get", "id": mark, "at": 0})[0], {"problem": "odd"})

    def test_an_android_phones_notices_know_which_phone_and_only_then(self):
        home = self.box / "state/phone/android"
        self.do(op="android", on=True)
        self.assertFalse(home.exists())      # No phone was here, so nobody gets asked.
        phone = self.phone(kind="android", name="Android phone")
        self.do(op="android", on=True)
        self.assertEqual((home / "address").read_text(), "127.0.0.1\n")
        self.assertEqual(stat.S_IMODE((home / "key.pem").stat().st_mode), 0o600)
        self.assertEqual(app.android_notices()["state"], "asleep")
        self.assertEqual((home / "on").read_text(), "ask\n")       # This click may ask it, once.
        offers = phone.ask({"do": "wait", "seen": -1})[0]["offers"]
        self.assertTrue(offers[0]["text"].startswith("https://play.google.com/"))
        self.do(op="android", on=False)
        self.assertEqual(app.android_notices()["state"], "off")
        # It said no, and the window says so. Then the phone left: nobody else at its old address is asked.
        (home / "print").write_text("00" * 32)
        self.do(op="android", on=True)
        self.assertEqual((home / "on").read_text(), "")            # Paired already, so there's nothing to ask.
        self.do(op="android", on=False)
        (home / "print").unlink()
        (self.box / "bros-phone-android").write_text("refused")
        self.assertEqual(app.android_notices()["state"], "refused")
        # The letters: the window says what the person saw, and only that goes to the helper.
        for state in app.LETTERS:
            (self.box / "bros-phone-android").write_text(state + " 3F2A 91C7")
            self.assertEqual(app.android_notices() | {"known": 0}, {"state": state, "word": "3F2A 91C7", "known": 0})
        for said, word in (({"same": True, "word": "3F2A 91C7"}, "3F2A 91C7\n"), ({"same": False}, "no\n"), ({"word": "3F2A 91C7"}, "no\n")):
            self.do(op="letters", **said)
            self.assertEqual((home / "answer").read_text(), word)
        (home / "answer").unlink()
        self.do(op="letters", same=True, word="3F2A 91C7\nor so")
        self.assertFalse((home / "answer").exists())
        self.do(op="forget", id=phone.path)
        self.do(op="android", on=True)
        self.assertFalse((home / "on").exists())
        self.assertEqual(app.android_notices()["state"], "off")


class OpenWifi(Bench):
    place = dict(LOOP, open=True, name="Cafe")

    def test_no_code_without_a_password_on_the_wifi_until_the_person_says_so(self):
        self.assertTrue(self.desk.picture()["refused"])
        self.assertIsNone(self.desk.server.listener)
        self.do(op="anyway")
        self.assertIsNotNone(self.desk.server.listener)
        self.phone()


class TakenPort(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(app, "is_on", return_value=True))

    def test_somebody_else_on_the_port(self):
        """No code, no knock at the firewall, and a line that says why. On another address of this PC it's the same."""
        for address in ("127.0.0.1", "127.0.0.2"):
            self.taken(address)

    def taken(self, address):
        with socket.create_server((address, 0)) as other, tempfile.TemporaryDirectory() as box, \
                patch.dict(os.environ, {"HOME": box, "XDG_CONFIG_HOME": box, "HYPRBRO_STATE": box}):
            async def life():
                desk = app.Desk(port=other.getsockname()[1], window=False, find=lambda: dict(LOOP))
                await desk.look()
                self.assertEqual((desk.wanted.is_set(), desk.code), (False, None))
                self.assertIn("Something else", desk.trouble)
            asyncio.run(life())

    SHARED = socket.SO_REUSEADDR, socket.SO_REUSEPORT

    def somebody(self, ways, family=socket.AF_INET):
        one = socket.socket(family)
        self.addCleanup(one.close)
        for way in ways:
            one.setsockopt(socket.SOL_SOCKET, way, 1)
        return one

    def claim(self, port=0):
        door, held = network.claim("127.0.0.1", port)
        for one in (door, *held):
            self.addCleanup(one.close)
        return door, held

    def test_nobody_gets_it_on_another_address_either(self):
        door, held = self.claim()
        port = door.getsockname()[1]
        for family, address in ((socket.AF_INET, "127.0.0.2"), (socket.AF_INET, "127.0.0.1"), (socket.AF_INET, "0.0.0.0"), (socket.AF_INET, "10.99.0.1"),
                                (socket.AF_INET6, "::"), (socket.AF_INET6, "::ffff:127.0.0.2"), (socket.AF_INET6, "::1")):
            for ways in ((), self.SHARED[:1], self.SHARED[1:], self.SHARED):
                one = self.somebody(ways, family)
                if address == "10.99.0.1":
                    one.setsockopt(socket.IPPROTO_IP, 15, 1)      # IP_FREEBIND: an address this PC doesn't have yet
                with self.assertRaises(OSError, msg=(address, ways)):
                    one.bind((address, port))
                    one.listen()
        with socket.create_connection(("127.0.0.1", port)) as phone:
            door.accept()[0].close()                     # We hang up first, so this end lingers for a minute.
            self.assertEqual(phone.recv(1), b"")
        with socket.socket() as phone:
            self.assertEqual(phone.connect_ex(("127.0.0.2", port)), 111)
        for one in (door, *held):
            one.close()
        self.claim(port)

    def test_nobody_slips_in_while_we_take_it(self):
        for listens in (True, False):
            sly = self.somebody(self.SHARED)

            class Slow(socket.socket):
                def setsockopt(self, *what):
                    if what == (socket.SOL_SOCKET, socket.SO_REUSEADDR, 0):     # the last moment it still can
                        sly.bind(("127.0.0.2", self.getsockname()[1]))
                        if listens:
                            sly.listen()
                    super().setsockopt(*what)
            with patch.object(network.socket, "socket", Slow):
                if listens:
                    self.assertRaises(OSError, self.claim)
                else:
                    self.claim()
                    self.assertRaises(OSError, sly.listen)

    def test_without_ipv6_somebody_who_slipped_in_is_noticed(self):
        """Found by the second review: only the bind on IPv6 keeps the one above from listening later."""
        with socket.create_server(("127.0.0.1", 0)) as free:
            port = free.getsockname()[1]
        sly = self.somebody(self.SHARED)

        class Without(socket.socket):
            def __init__(self, family=socket.AF_INET, *more, **words):
                if family == socket.AF_INET6:
                    raise OSError(errno.EAFNOSUPPORT, "no IPv6 here")
                super().__init__(family, *more, **words)

            def setsockopt(self, *what):
                if what == (socket.SOL_SOCKET, socket.SO_REUSEADDR, 0):
                    sly.bind(("127.0.0.2", port))
                super().setsockopt(*what)

        async def life():
            desk = app.Desk(port=port, window=False, find=lambda: dict(LOOP))
            with patch.object(network.socket, "socket", Without):
                await desk.look()
            follow = asyncio.ensure_future(desk.follow_code())
            await asyncio.sleep(.5)
            self.assertEqual((desk.wanted.is_set(), bool(desk.code)), (True, True))
            sly.listen()
            for _ in range(80):
                await asyncio.sleep(.1)
                if desk.trouble:
                    break
            follow.cancel()
            self.assertEqual((desk.wanted.is_set(), desk.code, desk.server.listener), (False, None, None))
            self.assertIn("Something else", desk.trouble)
        with tempfile.TemporaryDirectory() as box, patch.dict(os.environ, {"HOME": box, "XDG_CONFIG_HOME": box, "HYPRBRO_STATE": box}):
            asyncio.run(life())


class Door(Bench):
    """Phone's side of the firewall helper. The helper itself is in t_door.py."""
    def setUp(self):
        self.lines, self.answer, self.slow = [], b"open\n", 0
        self.gate = socket.socket(socket.AF_UNIX)
        box = tempfile.TemporaryDirectory()
        self.addCleanup(box.cleanup)
        self.gate.bind(box.name + "/door")
        self.gate.listen(4)
        self.addCleanup(self.gate.close)

        def serve():
            try:
                while True:
                    line = self.gate.accept()[0]
                    self.lines.append(line)
                    time.sleep(self.slow)
                    line.sendall(self.answer)
                    if not self.answer:
                        line.close()
            except OSError:
                pass
        threading.Thread(target=serve, daemon=True).start()
        fake = patch.object(app, "DOOR", Path(box.name) / "door")
        fake.start()
        self.addCleanup(fake.stop)
        super().setUp()

    def start(self):
        with patch.object(network, "firewall", return_value=True):
            super().start()
            self.until(lambda: self.desk.door, "no word about the door")

    def ended(self, line):
        line.settimeout(20)
        return line.recv(9) == b""

    def test_the_line_is_held_while_the_port_is_open_and_no_longer(self):
        self.until(lambda: self.desk.door == "open", "not open")
        self.lines[0].close()           # fifteen minutes are over, or the helper died
        self.until(lambda: len(self.lines) == 2 and self.desk.door == "open", "didn't knock again")
        self.desk.last = time.monotonic() - app.QUIET - 1
        self.assertTrue(self.ended(self.lines[1]))
        self.until(lambda: self.desk.door is None, "still says open")
        self.do(op="another")
        self.until(lambda: len(self.lines) == 3 and self.desk.door == "open", "didn't open again")
        self.stop()
        self.assertTrue(self.ended(self.lines[2]))

    def test_the_port_stays_ours_until_the_helper_is_gone(self):
        """Found by the second review: for a few milliseconds the door was open and the port was nobody's."""
        self.until(lambda: self.desk.door == "open", "not open")
        line, port, seen = self.lines[0], self.desk.listening, []

        def taken():
            with socket.socket() as other:
                try:
                    return other.bind(("127.0.0.2", port))
                except OSError:
                    return "ours"

        def helper():
            line.shutdown(socket.SHUT_RD)
            bell = select.poll()
            bell.register(line, 0)
            seen.append(bool(bell.poll(20000)) and "heard")
            for _ in range(5):
                time.sleep(.1)
                seen.append(taken())
            line.close()
        slow = threading.Thread(target=helper)
        slow.start()
        time.sleep(.2)
        self.on_desk(self.desk.shut)
        slow.join()
        self.assertEqual((seen, taken()), (["heard"] + ["ours"] * 5, None))

    def test_a_door_that_opens_too_late_shuts_again(self):
        self.slow = 1
        self.lines[0].close()
        self.until(lambda: len(self.lines) == 2, "didn't knock again")
        self.on_desk(self.desk.shut)          # The port went away while the helper was still looking.
        self.assertEqual(self.lines[1].recv(9), b"")
        self.assertNotEqual(self.desk.door, "open")

    def test_any_trouble_at_our_end_shuts_the_port_and_the_door(self):
        self.until(lambda: self.desk.door == "open", "not open")
        with patch.object(self.desk.server, "hello", side_effect=RuntimeError("nobody thought of this one")):
            Phone(self.address()).hello()
            self.assertTrue(self.ended(self.lines[-1]))
            self.until(lambda: self.desk.rest == "lost" and self.closed(), "still there")
        self.assertIsNone(self.desk.server.job)

    def test_refused(self):
        self.answer = b""
        self.lines[0].close()
        self.until(lambda: self.desk.door == "shut", "didn't notice")
        self.assertLess(len(self.lines), 9)


class Network(unittest.TestCase):
    def test_the_address_is_the_wifis_and_never_a_tunnels(self):
        def link(name, address, bits=24):
            return {"ifname": name, "addr_info": [{"local": address, "prefixlen": bits, "scope": "global"}]}
        said = {"address": json.dumps([link("tun0", "10.8.0.2"), link("virbr0", "192.168.122.1"), link("eth0", "8.8.8.8"),
                                       link("eth1", "172.20.10.2", 28),
                                       link("wlan0", "192.168.1.23")]),
                "route": json.dumps([{"dev": "tun0"}, {"dev": "wlan0", "metric": 600}]),
                "device": "*:wlan0:WPA2:Mike\\: home\n:wlan0::Cafe\n"}
        with tempfile.TemporaryDirectory() as box:
            for name, driver, bus in (("eth0", "r8169", "pci"), ("wlan0", "iwlwifi", "pci"), ("eth1", "ipheth", "usb")):
                (Path(box) / name / "device").mkdir(parents=True)
                (Path(box) / name / "device/driver").symlink_to(f"x/{driver}")
                (Path(box) / name / "device/subsystem").symlink_to(f"x/{bus}")
            (Path(box) / "wlan0/wireless").mkdir()
            run = lambda *c: next(v for k, v in said.items() if k in c)
            found = network.find(run, Path(box))
            self.assertEqual((found["address"], found["network"], found["name"], found["open"]),
                             ("192.168.1.23", "192.168.1.0/24", "Mike: home", False))
            said["device"] = "*:wlan0::Cafe\n"
            self.assertTrue(network.find(run, Path(box))["open"])
            said["address"] = json.dumps([link("wlan0", "100.64.0.9"), link("eth1", "172.20.10.2", 28), link("wlan0", "10.0.0.9", 8)])
            self.assertIsNone(network.find(run, Path(box)))
            said["address"] = "[]"
            self.assertIsNone(network.find(run, Path(box)))


if __name__ == "__main__":
    faulthandler.dump_traceback_later(110, exit=True)   # A hang says where it is.
    unittest.main()
