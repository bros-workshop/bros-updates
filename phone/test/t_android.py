"""A pretend Android phone with KDE Connect's app on it, over real TLS on the loopback address, and a pretend desktop."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import base64
import faulthandler
import hashlib
import json
import os
from pathlib import Path
import re
import select
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import unittest

import dbus
import dbus.mainloop.glib
import dbus.service
from gi.repository import GLib

HERE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HERE), str(HERE / "lib"), str(HERE / "test")]
from t_iphone import Desktop
import android


def public(der):
    pem = subprocess.run(["openssl", "x509", "-inform", "DER", "-pubkey", "-noout"], input=der, capture_output=True, check=True).stdout
    return base64.b64decode(b"".join(pem.splitlines()[1:-1]))


class App:
    """What the app does when a PC opens a connection: it reads a name in the clear and then plays the TLS client."""

    def __init__(self, box, version=8, name="a", blurt=None, no=False):
        self.version, self.key, self.blurt, self.no = version, Path(box) / f"{name}.pem", blurt, no
        if not self.key.exists():
            android.make_key(self.key, "f" * 32)
        self.heard, self.line, self.pc = [], None, None
        self.door = socket.create_server(("127.0.0.1", 1716), reuse_port=False)
        threading.Thread(target=self.wait, daemon=True).start()

    def wait(self):
        while True:
            try:
                plain, _ = self.door.accept()
                self.clear = json.loads(self.first(plain))
                rules = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
                rules.check_hostname, rules.verify_mode = False, ssl.CERT_NONE
                rules.load_cert_chain(self.key)
                line = rules.wrap_socket(plain)
                self.pc, self.line = line.getpeercert(True), line
                if self.no:
                    self.say("kdeconnect.pair", pair=False)
                if self.version >= 8:
                    self.say("kdeconnect.identity", deviceId="f" * 32, deviceName="Pixel", deviceType="phone", protocolVersion=8)
                if self.blurt:
                    self.note(*self.blurt)
                rest = b""
                while part := line.recv(65536):
                    rest += part
                    *whole, rest = rest.split(b"\n")
                    self.heard += [json.loads(w) for w in whole]
            except (OSError, ValueError):
                if self.door.fileno() < 0:
                    return
            self.line = None

    @staticmethod
    def first(plain):
        """The app takes the clear line byte by byte, so none of the handshake is lost."""
        line = b""
        while not line.endswith(b"\n"):
            line += plain.recv(1)
        return line

    def say(self, kind, **body):
        self.line.sendall(json.dumps({"id": int(time.time() * 1000), "type": kind, "body": body}).encode() + b"\n")

    def note(self, mark, title, text, **more):
        self.say("kdeconnect.notification", **{"id": mark, "appName": "WhatsApp", "title": title, "text": text, "isClearable": True} | more)

    def got(self, kind):
        return [p["body"] for p in self.heard if p["type"] == kind]

    def close(self):
        self.door.shutdown(socket.SHUT_RDWR)
        self.door.close()
        try:
            if line := self.line:
                line.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass     # The PC hung up first.

    def code(self, when=""):
        """The app's own sum: both keys, the larger first, and since version 8 the second it was asked."""
        keys = sorted((public(self.pc), public(ssl.PEM_cert_to_DER_cert(self.key.read_text()[self.key.read_text().index("-----BEGIN CERT"):]))), reverse=True)
        sum_ = hashlib.sha256(b"".join(keys) + str(when).encode()).hexdigest()[:8].upper()
        return f"{sum_[:4]} {sum_[4:]}"


class Android(unittest.TestCase):
    def setUp(self):
        dbus.mainloop.glib.DBusGMainLoop(set_as_default=True)
        box = tempfile.TemporaryDirectory()
        self.addCleanup(box.cleanup)
        self.box = Path(box.name)
        bus = f"unix:path={box.name}/bus"
        job = subprocess.Popen(["dbus-daemon", "--session", "--nofork", "--address=" + bus, "--print-address"],
                               stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        job.stdout.readline()
        self.addCleanup(lambda: (job.kill(), job.wait(), job.stdout.close()))
        session = dbus.bus.BusConnection(bus)
        self.addCleanup(session.close)
        session.set_exit_on_disconnect(False)
        session.request_name("org.freedesktop.Notifications")
        self.desktop = Desktop(session)
        self.env = dict(os.environ, HYPRBRO_STATE=box.name, XDG_RUNTIME_DIR=box.name, DBUS_SESSION_BUS_ADDRESS=bus)
        self.home = self.box / "phone/android"
        android.choose(self.home, "127.0.0.1")
        self.helper = self.app = None
        self.addCleanup(self.stop)

    def stop(self):
        if self.app:
            self.app.close()
        if self.helper and self.helper.poll() is None:
            self.helper.kill()
        if self.helper:
            self.helper.wait()

    def start(self, click=False):
        if click:
            (self.home / "on").write_text("ask\n")     # What a click in Phone leaves.
        self.helper = subprocess.Popen([os.environ["NOTICES"]], env=self.env)

    def until(self, test, seconds=6):
        loop, end = GLib.MainContext.default(), time.monotonic() + seconds
        while not test():
            while loop.iteration(False):
                pass
            self.assertLess(time.monotonic(), end, f"never happened; status is {self.status()!r}")
            time.sleep(.01)

    def rest(self, seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            GLib.MainContext.default().iteration(False)
            time.sleep(.005)

    def status(self):
        try:
            return (self.box / "bros-phone-android").read_text()
        except OSError:
            return ""

    def asked(self, version=8):
        """The PC asks, and both show the same letters."""
        self.app = App(self.box, version)
        self.start(click=True)
        self.until(lambda: self.app.got("kdeconnect.pair"), 9)
        asked = self.app.got("kdeconnect.pair")[0]
        self.letters = self.app.code(asked.get("timestamp", ""))
        self.until(lambda: self.status() == "asking " + self.letters)
        return asked

    def kept(self):
        return [name for name in ("print", "on", "answer") if (self.home / name).exists()]

    def pair(self, version=8, pc_first=False):
        asked = self.asked(version)
        yes = [lambda: self.app.say("kdeconnect.pair", pair=True), lambda: android.answer(self.home, self.letters)]
        yes[pc_first]()
        self.until(lambda: self.status() == ("matched " if pc_first else "accepted ") + self.letters)
        self.assertEqual(self.kept(), [])
        yes[not pc_first]()
        self.until(lambda: self.status() == "on")
        self.assertEqual(self.kept(), ["print", "on"])
        return asked

    def test_pairing_and_notices_both_ways(self):
        self.assertIn("timestamp", self.pair())
        self.assertEqual((self.home / "print").stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.app.clear["body"]["protocolVersion"], 8)
        self.app.note("0|chat|1", "Oz", "Bring <b>wax</b> & tape")
        self.until(lambda: self.desktop.shown)
        app, title, body, _, hints = self.desktop.shown[0]
        self.assertEqual((app, title, body), ("WhatsApp", "Oz", "Bring &lt;b&gt;wax&lt;/b&gt; &amp; tape"))
        self.assertTrue(hints["x-bros-from-phone"])
        self.assertEqual(self.status(), "flowing")
        # The same again says nothing new. New words go in the same notice.
        self.app.note("0|chat|1", "Oz", "Bring <b>wax</b> & tape")
        self.app.note("0|chat|1", "Oz", "And the ramp")
        # A song, and what was on the phone before we came, stay there.
        self.app.note("0|song|2", "Song", "Playing", isClearable=False)
        self.app.note("0|old|3", "Old", "Yesterday", silent=True)
        self.app.note("0|mail|4", "Mail", "")
        self.until(lambda: len(self.desktop.shown) >= 3)
        self.assertEqual([s[1] for s in self.desktop.shown], ["Oz", "Oz", "Mail"])
        self.assertEqual(self.desktop.shown[1][3], 1)
        # Cleared here, cleared there. And the other way round.
        self.rest(.2)
        self.desktop.NotificationClosed(1, 2)
        self.until(lambda: self.app.got("kdeconnect.notification.request"))
        self.assertEqual(self.app.got("kdeconnect.notification.request"), [{"cancel": "0|chat|1"}])
        self.app.say("kdeconnect.notification", id="0|mail|4", isCancel=True)
        self.until(lambda: 2 not in self.desktop.up)

    def test_an_older_app_pairs_too(self):
        self.assertNotIn("timestamp", self.pair(7, pc_first=True))

    def test_the_phones_yes_alone_keeps_nothing(self):
        """Found by the second review: whoever had the phone's address when you turned its notices on only had to say yes."""
        self.asked()
        self.app.say("kdeconnect.pair", pair=True)
        self.app.note("1", "Your bank", "Call us")
        self.until(lambda: self.status() == "accepted " + self.letters)
        for word in ("0000 0000", self.letters.lower(), self.letters[:4], ""):      # Only the very letters it showed.
            (self.home / "answer.new").write_text(word + "\n")
            (self.home / "answer.new").rename(self.home / "answer")
            self.until(lambda: not (self.home / "answer").exists())
        self.rest(.3)
        self.assertEqual((self.status(), self.kept(), self.desktop.shown), ("accepted " + self.letters, [], []))
        android.answer(self.home, "no")
        self.assertEqual(self.helper.wait(5), 0)
        self.assertEqual((self.status(), self.kept()), ("different", []))
        self.until(lambda: self.app.got("kdeconnect.pair")[-1] == {"pair": False})   # So it doesn't think it's paired either.
        self.nobody_is_asked()

    def test_turned_off_in_the_middle(self):
        self.asked()
        self.app.say("kdeconnect.pair", pair=True)
        self.until(lambda: self.status() == "accepted " + self.letters)
        self.helper.terminate()
        self.assertEqual(self.helper.wait(5), 0)
        self.until(lambda: self.app.got("kdeconnect.pair")[-1] == {"pair": False})
        self.assertEqual(self.kept(), [])
        self.nobody_is_asked()

    def test_nothing_counts_after_the_phones_no(self):
        self.asked()
        android.answer(self.home, self.letters)
        self.until(lambda: self.status() == "matched " + self.letters)
        self.app.line.sendall(b"".join(json.dumps({"id": 1, "type": "kdeconnect.pair", "body": {"pair": yes}}).encode() + b"\n" for yes in (False, True)))
        self.assertEqual(self.helper.wait(5), 0)
        self.assertEqual((self.status(), self.kept()), ("refused", []))

    def test_a_no_stays_a_no(self):
        self.app = App(self.box)
        self.start(click=True)
        self.until(lambda: self.app.got("kdeconnect.pair"))
        self.app.note("1", "Early", "Before a yes")
        self.app.say("kdeconnect.pair", pair=False)
        self.assertEqual(self.helper.wait(5), 0)
        self.assertEqual(self.status(), "refused")
        self.assertFalse((self.home / "print").exists())
        self.assertEqual(self.desktop.shown, [])
        self.nobody_is_asked()

    def nobody_is_asked(self):
        """Not at the next sign-in either: another try takes another click."""
        self.assertFalse((self.home / "on").exists())
        self.app.heard.clear()
        self.start()
        self.assertEqual(self.helper.wait(5), 0)
        self.assertEqual(self.app.heard, [])

    def test_a_click_is_good_for_one_try(self):
        self.app = App(self.box)
        self.start(click=True)
        self.until(lambda: self.app.got("kdeconnect.pair"))
        self.helper.kill(), self.helper.wait()       # A crash, or the PC restarts, before anybody said yes.
        self.nobody_is_asked()

    def test_a_lost_key_is_no_click(self):
        self.pair()
        self.assertEqual((self.home / "on").read_text(), "")
        self.helper.kill(), self.helper.wait()
        (self.home / "print").unlink()               # As if the disk was full when it was written.
        self.app.heard.clear()
        self.start()
        self.assertEqual(self.helper.wait(5), 0)
        self.assertEqual(self.app.heard, [])
        self.nobody_is_asked()

    def test_only_the_phone_itself_can_unpair(self):
        """Found by the review of December 25: a "no" counted before the key was looked at."""
        self.pair()
        known = (self.home / "print").read_text()
        self.app.close()
        self.until(lambda: self.status() == "waiting")
        self.helper.kill(), self.helper.wait()
        self.app = App(self.box, name="stranger", no=True)
        self.start()
        self.until(lambda: self.app.pc)
        self.rest(1)
        self.assertIsNone(self.helper.poll())
        self.assertEqual((self.status(), (self.home / "print").read_text(), (self.home / "on").exists()), ("waiting", known, True))
        self.app.close()
        self.helper.kill(), self.helper.wait()
        # The phone's own no counts, whenever it comes.
        self.app = App(self.box, no=True)
        self.start()
        self.assertEqual(self.helper.wait(6), 0)
        self.assertEqual((self.status(), (self.home / "print").exists()), ("refused", False))
        self.nobody_is_asked()

    def test_forgotten_while_it_waits(self):
        self.pair()
        self.app.close()
        self.until(lambda: self.status() == "waiting")
        self.helper.kill(), self.helper.wait()
        self.start()
        self.until(lambda: self.status() == "waiting")
        self.rest(.5)
        (self.home / "print").unlink()
        self.app = App(self.box, name="stranger")
        self.hello()
        self.assertEqual(self.helper.wait(6), 0)
        self.assertEqual(self.app.got("kdeconnect.pair"), [])

    def test_another_phone_at_its_address_gets_nowhere(self):
        self.pair()
        self.app.close()
        self.until(lambda: self.status() == "waiting")
        self.helper.kill(), self.helper.wait()
        # It's hung up on so fast that it has to talk the moment it's in.
        self.app = App(self.box, name="stranger", blurt=("1", "Your bank", "Call us"))
        self.start()
        self.until(lambda: self.app.pc)
        self.rest(1)
        self.assertEqual((self.status(), self.desktop.shown), ("waiting", []))

    def test_it_comes_back_when_the_phone_says_hello(self):
        self.pair()
        self.app.close()
        self.until(lambda: self.status() == "waiting")
        self.helper.kill(), self.helper.wait()
        self.start()                      # Its first knock finds nobody. The next would be minutes away.
        self.until(lambda: self.status() == "waiting")
        self.rest(.5)
        self.app = App(self.box)
        self.hello()
        self.until(lambda: self.status() == "on", 4)
        # A line that never ends costs us the connection, not the PC's memory.
        self.app.line.sendall(b"x" * 400000)
        self.until(lambda: self.status() == "waiting")
        self.assertIsNone(self.helper.poll())

    def hello(self):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as hello:
            hello.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton("127.0.0.1"))
            hello.sendto(b"\0\0\x84\0\0\0\0\1\0\0\0\0\x0b_kdeconnect\x04_udp\x05local\0\0\x0c\0\1\0\0\0\x3c\0\2\xc0\x0c", ("224.0.0.251", 5353))

    def test_it_sleeps_while_nothing_happens(self):
        self.pair()
        self.app.note("1", "Oz", "Hi")
        self.until(lambda: self.desktop.shown)
        self.rest(.5)
        roll = Path(f"/proc/{self.helper.pid}/smaps_rollup").read_text()
        private = sum(int(n) for n in re.findall(r"Private_Dirty:\s+(\d+)", roll))
        wakes = []
        for _ in range(2):
            wakes.append(int(re.search(r"^voluntary_ctxt_switches:\s+(\d+)", Path(f"/proc/{self.helper.pid}/status").read_text(), re.M)[1]))
            self.rest(2)
        print(f"its own memory {private} KB, wakeups in two idle seconds {wakes[1] - wakes[0]}")
        self.assertLess(private, 4000)
        self.assertEqual(wakes[0], wakes[1])


if __name__ == "__main__":
    faulthandler.dump_traceback_later(55, exit=True)
    if "NOTICES" not in os.environ:
        built = tempfile.mkdtemp()
        subprocess.run(["make", "-s", "-C", str(HERE), "BUILD=" + built], check=True)
        os.environ["NOTICES"] = built + "/bros-phone-android"
    unittest.main()
