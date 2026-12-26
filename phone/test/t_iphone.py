"""A pretend BlueZ with a pretend iPhone behind it, and a pretend desktop that shows notices. Two private buses."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import faulthandler
import os
from pathlib import Path
import re
import socket
import struct
import subprocess
import sys
import tempfile
import time
import unittest

import dbus
import dbus.mainloop.glib
import dbus.service
from gi.repository import GLib

HERE = Path(__file__).resolve().parents[1]
PROPERTIES, MANAGER = "org.freedesktop.DBus.Properties", "org.freedesktop.DBus.ObjectManager"
GATT, DEVICE, ADAPTER = "org.bluez.GattCharacteristic1", "org.bluez.Device1", "org.bluez.Adapter1"
REGULAR, LOW = "org.bluez.Bearer.BREDR1", "org.bluez.Bearer.LE1"      # A phone can be here either way, or both.
HCI, PHONE = "/org/bluez/hci0", "/org/bluez/hci0/dev_AA_BB"
SOURCE, CONTROL, DATA = (f"{PHONE}/service0010/char{n}" for n in ("0011", "0014", "0016"))
UUID = {SOURCE: "9FBF120D-6301-42D9-8C58-25E699A21DBD", CONTROL: "69D1D8F3-45E1-49A8-9821-9BBDFDAAD9D9",
        DATA: "22EAC6E9-24D6-4BB5-BE44-B36ACE7C7BFB"}
APPS = {"com.apple.MobileSMS": "Messages", "com.apple.mobilephone": "Phone", "com.reddit.Reddit": "Reddit", "com.apple.mobilemail": "Mail"}


class Thing(dbus.service.Object):
    def __init__(self, bus, path, **faces):
        super().__init__(bus, path)
        self.path, self.faces = path, faces.get("faces", {})

    @dbus.service.method(PROPERTIES, in_signature="ss", out_signature="v")
    def Get(self, face, name):
        return self.faces[face][name]

    @dbus.service.signal(PROPERTIES, signature="sa{sv}as")
    def PropertiesChanged(self, face, values, gone):
        pass

    def put(self, face, **values):
        self.faces[face].update(values)
        self.PropertiesChanged(face, values, [])


class Radio(Thing):
    def __init__(self, bus):
        super().__init__(bus, HCI, faces={ADAPTER: {"Powered": True, "Discoverable": False}, "org.bluez.LEAdvertisingManager1": {}})
        self.bus, self.beacon, self.solicited, self.twice = bus, None, None, False

    @dbus.service.method(PROPERTIES, in_signature="ssv")
    def Set(self, face, name, value):
        self.put(face, **{str(name): value})
        self.twice |= bool(value and self.beacon)

    @dbus.service.method("org.bluez.LEAdvertisingManager1", in_signature="oa{sv}", sender_keyword="sender")
    def RegisterAdvertisement(self, path, options, sender=None):
        assert self.beacon is None, "org.bluez.Error.AlreadyExists"
        self.beacon = path
        self.twice |= bool(self.faces[ADAPTER]["Discoverable"])      # An iPhone would list this PC two times.
        self.bus.get_object(sender, path, introspect=False).GetAll("org.bluez.LEAdvertisement1", dbus_interface=PROPERTIES,
                                                                   reply_handler=lambda v: setattr(self, "solicited", list(v["SolicitUUIDs"])),
                                                                   error_handler=print)

    @dbus.service.method("org.bluez.LEAdvertisingManager1", in_signature="o")
    def UnregisterAdvertisement(self, path):
        self.beacon = None


class End(Thing):
    """Bluetooth says yes to a subscription at once, holds it while the phone's away, and makes it again when the phone's back."""

    def __init__(self, bus, path, phone):
        super().__init__(bus, path, faces={GATT: {"UUID": UUID[path], "Service": dbus.ObjectPath(f"{PHONE}/service0010"), "Notifying": False}})
        self.phone, self.wanted, self.on, self.times = phone, False, False, 0

    def open(self):
        """The subscription reaches the phone. It says yes even before anybody has tapped Allow, and then never sends a thing."""
        if self.wanted and self.phone.attached:
            self.on, self.times = self.phone.allowed, self.times + 1
            if not self.faces[GATT]["Notifying"]:
                self.put(GATT, Notifying=True)
            if self.path == SOURCE and self.on:
                self.phone.tell_all()

    @dbus.service.method(GATT)
    def StartNotify(self):
        assert not self.wanted
        self.wanted = True
        self.open()

    @dbus.service.method(GATT)
    def StopNotify(self):
        if not self.wanted:
            raise dbus.DBusException("none", name="org.bluez.Error.Failed")
        self.wanted = self.on = False
        self.put(GATT, Notifying=False)

    @dbus.service.method(GATT, in_signature="aya{sv}")
    def WriteValue(self, value, options):
        self.phone.asked(bytes(value))


class Bluez(dbus.service.Object):
    def __init__(self, bus):
        super().__init__(bus, "/")
        self.things = []

    @dbus.service.method(MANAGER, out_signature="a{oa{sa{sv}}}")
    def GetManagedObjects(self):
        return {t.path: {f: dbus.Dictionary(v, signature="sv") for f, v in t.faces.items()} for t in self.things}

    @dbus.service.signal(MANAGER, signature="oa{sa{sv}}")
    def InterfacesAdded(self, path, faces):
        pass

    @dbus.service.signal(MANAGER, signature="oas")
    def InterfacesRemoved(self, path, faces):
        pass


class Phone(Thing):
    calls, picks_up = (), 0

    @dbus.service.method(DEVICE)
    def Disconnect(self):
        self.calls += ("hang up",)
        self.owner.go()

    @dbus.service.method(LOW)
    def Connect(self):
        self.calls += ("call",)
        if self.calls.count("call") != self.picks_up:
            raise dbus.DBusException("", name=("org.bluez.Error.InProgress", "org.bluez.Error.Failed", "org.freedesktop.DBus.Error.UnknownMethod")[len(self.calls) % 3])
        self.owner.come(LOW)


class IPhone:
    """Apple's service as its documentation describes it: 8-byte news, one question at a time, answers in small pieces."""

    def __init__(self, bus, bluez, piece=20):
        self.allowed, self.piece, self.notes, self.acts, self.deaf = True, piece, {}, [], False
        self.attached, self.offers, self.refuses, self.unmarked, self.held = False, True, False, (), None
        self.device = Phone(bus, PHONE, faces={DEVICE: {"Paired": True, "Connected": False, "Name": "Mike’s iPhone", "Icon": "phone",
                                                        "Modalias": "bluetooth:v004Cp7B05d1A00"},
                                               REGULAR: {"Paired": True, "Connected": False}, LOW: {"Paired": True, "Connected": False}})
        self.device.owner = self
        self.ends = {path: End(bus, path, self) for path in UUID}
        self.bluez = bluez
        bluez.things.append(self.device)

    def come(self, how=LOW, bare=False):
        """Over low energy or the regular way. The real one does both, and changes between them. Seen on an iPhone with iOS 27.2: over
        the regular way it opens the line for its notices right after pairing, and never again. Bluetooth keeps its old list of them."""
        self.device.put(how, Connected=True)
        if not self.device.faces[DEVICE]["Connected"]:
            self.device.put(DEVICE, Connected=True)
        if not bare:
            self.attach()

    def attach(self):
        if not self.offers or self.attached:
            return
        self.attached = True
        for end in self.ends.values():
            if end not in self.bluez.things:
                self.bluez.things.append(end)
                self.bluez.InterfacesAdded(end.path, {f: dbus.Dictionary(v, signature="sv") for f, v in end.faces.items()})
        self.device.put(DEVICE, ServicesResolved=True)
        for path in (DATA, SOURCE):
            self.ends[path].open()

    def leave(self, how):
        """One of its two links drops. Bluetooth's list of its lines stays as it was, and so does Notifying."""
        self.attached = False
        for end in self.ends.values():
            end.on = False
        self.device.put(how, Connected=False)

    def go(self):
        for end in self.ends.values():
            if end.faces[GATT]["Notifying"]:
                end.put(GATT, Notifying=False)
        for how in (LOW, REGULAR):
            if self.device.faces[how]["Connected"]:
                self.leave(how)
        self.device.put(DEVICE, Connected=False)

    def tell_all(self):
        """Each new subscription gets everything the phone still shows. Some apps' notices are never marked as old."""
        for uid, note in self.notes.items():
            self.news(0, uid, flags=16 if uid == max(self.notes) or note[0] in self.unmarked else 4 | 16)

    def forgotten(self):
        for end in self.ends.values():
            end.wanted = False
            self.bluez.things.remove(end)
            self.bluez.InterfacesRemoved(end.path, [GATT])

    def say(self, end, data):
        if self.ends[end].on:
            self.ends[end].PropertiesChanged(GATT, {"Value": dbus.ByteArray(data)}, [])

    def news(self, what, uid, flags=16, category=4):
        self.say(SOURCE, struct.pack("<BBBBI", what, flags, category, 1, uid))

    def note(self, uid, app, title, subtitle, message, ago=0, **more):
        """From AGO seconds ago by the phone's own clock, or without a time when that's None."""
        when = "" if ago is None else time.strftime("%Y%m%dT%H%M%S", time.localtime(time.time() - ago))
        self.notes[uid] = [app, title, subtitle, message, "", when]
        self.news(more.pop("what", 0), uid, **more)

    def asked(self, data):
        if self.refuses and not self.allowed:
            raise dbus.DBusException("Operation failed with ATT error: 0xa3", name="org.bluez.Error.Failed")
        if self.deaf or not self.allowed:
            return
        if data[0] == 2:
            self.acts.append((struct.unpack_from("<I", data, 1)[0], data[5]))
            return
        if data[0] == 1:
            app = data[1:data.index(0, 1)]
            name = APPS.get(app.decode(), "").encode()
            reply = b"\1" + app + b"\0\0" + struct.pack("<H", len(name)) + name
            if self.held is not None and app != b"com.apple.MobileSMS":
                self.held.append(reply)
                return
        else:
            uid, at = struct.unpack_from("<I", data, 1)[0], 5
            if uid not in self.notes:
                raise dbus.DBusException("0xa2", name="org.bluez.Error.Failed")
            reply = data[:5]
            while at < len(data):
                which, at = data[at], at + 1
                body = self.notes[uid][which].encode()
                if which in (1, 2, 3):
                    body, at = body[:struct.unpack_from("<H", data, at)[0]], at + 2
                reply += bytes([which]) + struct.pack("<H", len(body)) + body
        self.reply(reply)

    def reply(self, reply):
        for at in range(0, len(reply), self.piece):
            self.say(DATA, reply[at:at + self.piece])


class Desktop(dbus.service.Object):
    def __init__(self, bus):
        super().__init__(bus, "/org/freedesktop/Notifications")
        self.shown, self.up, self.count, self.late = [], {}, 0, None

    def answer(self, error=None):
        """What it kept waiting gets its answers."""
        late, self.late = self.late, None
        for number, good, bad in late:
            bad(dbus.DBusException("", name="org.freedesktop.DBus.Error.Failed")) if error else good(number)

    @dbus.service.method("org.freedesktop.Notifications", in_signature="susssasa{sv}i", out_signature="u", async_callbacks=("good", "bad"))
    def Notify(self, app, replaces, icon, title, body, actions, hints, time_, good, bad):
        if not replaces:
            self.count += 1
        number = replaces or self.count
        self.shown.append((str(app), str(title), str(body), int(replaces), dict(hints)))
        self.up[int(number)] = str(title)
        good(dbus.UInt32(number)) if self.late is None else self.late.append((dbus.UInt32(number), good, bad))

    @dbus.service.method("org.freedesktop.Notifications", in_signature="u")
    def CloseNotification(self, number):
        self.up.pop(int(number), None)
        self.NotificationClosed(number, 3)

    @dbus.service.signal("org.freedesktop.Notifications", signature="uu")
    def NotificationClosed(self, number, reason):
        pass


class Notices(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        dbus.mainloop.glib.DBusGMainLoop(set_as_default=True)
        cls.box = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.box.cleanup)
        cls.at, cls.daemons = {}, []
        for name in ("system", "session"):
            cls.at[name] = f"unix:path={cls.box.name}/{name}"
            job = subprocess.Popen(["dbus-daemon", "--session", "--nofork", "--address=" + cls.at[name], "--print-address"],
                                   stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            job.stdout.readline()
            cls.addClassCleanup(lambda job=job: (job.kill(), job.wait(), job.stdout.close()))

    def setUp(self):
        system, session = (dbus.bus.BusConnection(self.at[n]) for n in ("system", "session"))
        self.names = [dbus.service.BusName("org.bluez", system), dbus.service.BusName("org.freedesktop.Notifications", session)]
        self.bluez, self.radio, self.desktop = Bluez(system), Radio(system), Desktop(session)
        self.bluez.things.append(self.radio)
        self.phone = IPhone(system, self.bluez)
        env = {"DBUS_SYSTEM_BUS_ADDRESS": self.at["system"], "DBUS_SESSION_BUS_ADDRESS": self.at["session"],
               "XDG_RUNTIME_DIR": self.box.name}
        self.env = env
        self.helper = subprocess.Popen([os.environ["NOTICES"]], env=env)

        def end():
            self.helper.kill()
            self.helper.wait()
            self.assertFalse(self.radio.twice, "found and announced at once")
            for thing in [*self.phone.ends.values(), self.phone.device, self.radio, self.bluez, self.desktop]:
                thing.remove_from_connection()
            del self.names
            system.close()
            session.close()
        self.addCleanup(end)
        self.until(lambda: self.radio.solicited)

    def until(self, test, seconds=5):
        end, turn = time.monotonic() + seconds, GLib.MainContext.default()
        while not test():
            self.assertLess(time.monotonic(), end, "never happened")
            turn.iteration(False) or time.sleep(.002)

    def rest(self, seconds=.25):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            GLib.MainContext.default().iteration(False) or time.sleep(.002)

    def come(self, how=LOW):
        self.phone.come(how)
        self.until(lambda: self.phone.ends[SOURCE].on and self.phone.ends[DATA].on and self.radio.beacon is None)

    def unpaired(self):
        self.phone.device.faces[DEVICE]["Paired"] = False
        self.bluez.InterfacesRemoved(PHONE, [DEVICE])
        self.until(lambda: self.radio.beacon is None)        # No iPhone to call back.

    def look(self):
        line = socket.socket(socket.AF_UNIX)
        self.addCleanup(line.close)
        line.connect(self.box.name + "/bros-phone-notices.sock")
        return line

    def state(self):
        return Path(self.box.name, "bros-phone-notices").read_text()

    def visible(self):
        return bool(self.radio.faces[ADAPTER]["Discoverable"])

    def test_it_asks_again_after_allow_while_the_page_is_open_and_then_rests(self):
        source = self.phone.ends[SOURCE]
        for refuses in (False, True):      # Whichever way an iPhone turns down a question before the yes.
            with self.subTest(refuses=refuses):
                self.phone.allowed, self.phone.refuses, self.phone.notes = False, refuses, {}
                self.assertFalse(self.visible())
                self.unpaired()
                line = self.look()
                self.until(self.visible)
                self.radio.put(ADAPTER, Discoverable=False)      # Bluetooth closes it again after three minutes.
                self.until(self.visible)
                self.phone.device.put(DEVICE, Paired=True)
                self.phone.come(REGULAR)
                self.until(lambda: self.state() == "allow" and source.times)
                asked = source.times
                self.until(lambda: source.times > asked, 6)
                self.assertEqual(self.state(), "allow")
                self.phone.allowed = True
                self.until(lambda: self.state() == "ready", 6)   # Nothing waits on the phone, but it answers.
                self.phone.note(1 + refuses, "com.apple.MobileSMS", "Oz", "", "Rail?")
                self.until(lambda: self.state() == "on" and self.desktop.shown)
                self.until(lambda: not self.visible())
                asked = source.times
                self.rest(1.2)
                self.assertEqual(source.times, asked)
                self.assertEqual(self.phone.device.calls, ())
                line.close()
                self.phone.go()
                self.until(lambda: self.state() == "waiting")

    def test_an_iphone_finds_this_pc_once_and_nobody_does_without_a_reason(self):
        self.unpaired()
        line = self.look()
        self.until(self.visible)
        self.radio.put(ADAPTER, Discoverable=False)          # Bluetooth's three minutes are up.
        self.until(self.visible)
        self.assertIsNone(self.radio.beacon)
        self.phone.device.put(DEVICE, Paired=True)
        self.phone.note(1, "com.apple.MobileSMS", "Nevan", "", "It works")
        self.phone.come(REGULAR)
        self.until(lambda: self.desktop.shown and not self.visible())
        self.phone.go()
        self.until(lambda: self.radio.beacon and not self.visible())     # Its own turn first, with the page still open.
        line.close()
        self.until(lambda: self.radio.beacon and not self.visible())
        self.phone.come(LOW)
        self.until(lambda: self.state() == "on" and self.radio.beacon is None)

    def test_a_page_shut_before_allow_is_put_right_by_the_next_connection(self):
        source, self.phone.allowed = self.phone.ends[SOURCE], False
        line = self.look()
        self.phone.come(REGULAR)
        self.until(lambda: self.state() == "allow")
        line.close()
        self.until(lambda: not self.visible())
        self.phone.allowed, asked = True, source.times
        self.rest(1.2)
        self.assertEqual((source.times, self.state()), (asked, "allow"))
        self.phone.go()
        self.phone.come()
        self.until(lambda: self.state() == "ready")
        self.phone.note(1, "com.apple.MobileSMS", "Oz", "", "Rail?")
        self.until(lambda: self.state() == "on" and self.desktop.shown)

    def test_one_that_is_back_without_its_notices_is_called_until_they_come(self):
        self.come()
        self.phone.note(1, "com.apple.MobileSMS", "Oz", "", "Rail?")
        self.until(lambda: self.state() == "on")
        self.phone.go()
        self.until(lambda: self.radio.beacon)
        self.phone.device.picks_up = 2
        self.phone.come(REGULAR, bare=True)              # Back from a walk. Its music plays here, and it never looks at our beacon.
        self.until(lambda: self.state() == "sound")
        self.until(lambda: self.state() == "on" and self.radio.beacon is None, 8)
        self.assertEqual((self.visible(), self.phone.device.calls), (False, ("call", "call")))
        self.phone.note(2, "com.apple.MobileSMS", "Nevan", "", "It works")
        self.until(lambda: [s[1] for s in self.desktop.shown] == ["Oz", "Nevan"])
        self.rest(4)
        self.assertEqual(self.phone.device.calls, ("call", "call"))
        self.phone.device.picks_up = 3
        self.phone.leave(LOW)                            # Only its music stays.
        self.until(lambda: self.state() == "sound")
        self.until(lambda: self.state() == "on" and self.radio.beacon is None)
        self.assertEqual((self.visible(), self.phone.device.calls), (False, ("call",) * 3))

    def test_one_that_never_answers_is_called_five_times_and_left_its_music(self):
        self.helper.terminate()
        self.helper.wait()
        self.radio.beacon = None
        self.helper = subprocess.Popen([os.environ["NOTICES"] + "-quick"], env=self.env)
        self.until(lambda: self.radio.beacon)
        self.rest(.5)
        self.assertEqual(self.phone.device.calls, ())    # Not while it's away.
        self.phone.come(REGULAR, bare=True)
        times = [time.monotonic()]
        while len(times) < 6:
            self.until(lambda: len(self.phone.device.calls) == len(times), 4)
            times.append(time.monotonic())
        waits = [b - a for a, b in zip(times, times[1:])]
        self.assertEqual(waits, sorted(waits))
        self.rest(3)
        self.assertEqual((bool(self.radio.beacon), self.visible(), self.state(), self.phone.device.calls), (True, False, "sound", ("call",) * 5))
        self.phone.go()
        self.rest(.5)
        self.assertEqual(len(self.phone.device.calls), 5)
        self.phone.come(REGULAR, bare=True)
        self.until(lambda: len(self.phone.device.calls) == 6)

    def test_one_that_was_here_first_is_called_too(self):
        self.helper.terminate()
        self.helper.wait()
        self.radio.beacon = None
        self.phone.come(REGULAR, bare=True)
        self.helper = subprocess.Popen([os.environ["NOTICES"]], env=self.env)
        self.until(lambda: self.radio.beacon, 7)
        self.assertEqual((self.state(), self.visible()), ("sound", False))
        self.phone.come(LOW)
        self.until(lambda: self.state() == "ready" and self.radio.beacon is None)

    def test_with_the_page_open_it_hangs_up_once_on_a_phone_without_notices(self):
        self.phone.come(REGULAR, bare=True)
        self.until(lambda: self.state() == "sound" and self.radio.beacon, 7)
        line = self.look()
        self.until(lambda: self.state() == "again")
        self.until(lambda: "hang up" in self.phone.device.calls, 18)
        self.assertEqual(self.phone.device.calls[-3:], ("call", "call", "hang up"))
        self.until(lambda: self.state() == "waiting" and self.radio.beacon)
        self.phone.come(REGULAR, bare=True)
        self.until(lambda: self.state() == "sound", 7)
        self.rest(3)
        self.assertEqual((bool(self.radio.beacon), self.visible(), self.phone.device.calls.count("hang up")), (True, False, 1))
        self.phone.go()
        self.until(self.visible, 13)                     # It isn't coming. Somebody may have another phone in hand.
        self.assertIsNone(self.radio.beacon)
        line.close()
        self.until(lambda: self.radio.beacon and not self.visible())

    def test_it_follows_the_phone_from_one_link_to_the_other_and_shows_a_notice_once(self):
        self.phone.note(5, "com.apple.MobileSMS", "Old", "", "Seen already")
        self.phone.note(6, "com.apple.MobileSMS", "Nevan", "", "Look at this")
        self.come(REGULAR)
        self.until(lambda: self.desktop.shown)
        self.phone.come(LOW)
        self.phone.leave(REGULAR)
        self.until(lambda: self.state() != "on")
        self.phone.attach()
        self.until(lambda: self.state() == "on")
        for how in (REGULAR, LOW):
            self.phone.go()
            self.until(lambda: self.state() == "waiting" and self.radio.beacon)
            self.phone.notes = {uid + 10: note for uid, note in self.phone.notes.items()}     # Numbered anew.
            self.come(how)
            self.until(lambda: self.state() == "on")
        self.rest()
        self.assertEqual([s[1] for s in self.desktop.shown], ["Nevan"])
        self.phone.news(2, 26)
        self.until(lambda: not self.desktop.up)

    def renumber(self):
        """It leaves and is back, with its list numbered anew."""
        self.phone.go()
        self.until(lambda: self.state() == "waiting" and self.radio.beacon)
        self.phone.notes = {uid + 10: note for uid, note in self.phone.notes.items()}
        self.come()
        self.until(lambda: self.state() == "on")
        self.rest(.4)

    def titles(self):
        return [s[1] for s in self.desktop.shown]

    def test_an_old_one_the_phone_never_marks_as_old_shows_once(self):
        self.phone.unmarked = ("com.reddit.Reddit",)
        self.phone.note(1, "com.reddit.Reddit", "Old", "", "Hours ago", ago=5284)
        self.phone.note(2, "com.reddit.Reddit", "Undated", "", "Who knows", ago=None)
        self.come()
        self.phone.note(3, "com.reddit.Reddit", "Live", "", "Just now")
        self.until(lambda: self.titles() == ["Undated", "Live"])
        self.renumber()
        self.renumber()
        self.assertEqual(self.titles(), ["Undated", "Live"])
        self.phone.note(23, "com.reddit.Reddit", "Live", "", "Edited", what=1)
        self.until(lambda: len(self.desktop.shown) == 3)
        self.assertEqual(self.desktop.shown[2][2:4], ("Edited", 2))
        self.phone.go()
        self.until(lambda: self.state() == "waiting" and self.radio.beacon)
        self.phone.note(24, "com.reddit.Reddit", "While away", "", "New here")
        self.come()
        self.until(lambda: self.titles()[3:] == ["While away"])
        for note in self.phone.notes.values():                 # Five minutes later you sign in again.
            note[5] = note[5] and time.strftime("%Y%m%dT%H%M%S", time.localtime(time.time() - 300))
        self.phone.go()
        self.until(lambda: self.state() == "waiting" and self.radio.beacon)
        self.helper.terminate()
        self.helper.wait()
        self.radio.beacon = None
        self.helper = subprocess.Popen([os.environ["NOTICES"]], env=self.env)
        self.until(lambda: self.radio.beacon)
        self.come()
        self.until(lambda: self.state() == "on")
        self.rest(.4)
        self.assertEqual(self.titles()[4:], ["Undated"])       # Better once too often than never.

    def test_a_change_waits_for_the_desktops_answer(self):
        self.come()
        for error in (False, True):
            with self.subTest(error=error):
                self.desktop.shown, self.desktop.up, self.desktop.late = [], {}, []
                self.phone.note(1 + error, "com.apple.MobileSMS", "Oz", "", "On my")
                self.until(lambda: self.desktop.shown)
                for body in ("On my way", "On my way, really"):
                    self.phone.note(1 + error, "com.apple.MobileSMS", "Oz", "", body, what=1)
                self.rest(.4)
                self.assertEqual(len(self.desktop.shown), 1)
                first = self.desktop.count
                self.desktop.answer(error)
                self.until(lambda: len(self.desktop.shown) == 2)
                self.rest()
                self.assertEqual([s[2:4] for s in self.desktop.shown], [("On my", 0), ("On my way, really", 0 if error else first)])

    def test_one_that_goes_before_the_desktops_answer_is_cleared(self):
        self.come()
        self.desktop.late = []
        self.phone.note(1, "com.apple.MobileSMS", "Oz", "", "Never mind")
        self.phone.note(2, "com.apple.MobileSMS", "Nevan", "", "Stays")
        self.until(lambda: len(self.desktop.shown) == 2)
        self.phone.note(1, "com.apple.MobileSMS", "Oz", "", "Never mind me", what=1)
        self.phone.news(2, 1)
        self.rest(.4)
        self.desktop.answer()
        self.until(lambda: list(self.desktop.up.values()) == ["Nevan"])
        self.rest()
        self.assertEqual(self.titles(), ["Oz", "Nevan"])
        self.desktop.late = []
        self.phone.note(2, "com.apple.MobileSMS", "Nevan", "", "Stays, edited", what=1)
        self.until(lambda: len(self.desktop.shown) == 3)
        self.desktop.NotificationClosed(2, 2)                        # You clear it at that very moment.
        self.until(lambda: self.phone.acts == [(2, 1)])
        self.desktop.answer()
        self.until(lambda: not self.desktop.up)

    def test_a_phone_that_leaves_before_the_desktops_answer_takes_nothing_with_it(self):
        self.phone.unmarked = ("com.apple.MobileSMS",)
        self.come()
        for back_first in (False, True):
            with self.subTest(back_first=back_first):
                self.desktop.shown, self.desktop.late, self.phone.notes = [], [], {}
                self.phone.note(1, "com.apple.MobileSMS", "Oz", "", f"See you {back_first}")
                self.until(lambda: self.desktop.shown)
                number = self.desktop.count
                if back_first:
                    self.renumber()
                    self.desktop.answer()
                else:
                    self.phone.go()
                    self.until(lambda: self.state() == "waiting")
                    self.desktop.answer()
                    self.renumber()
                self.rest()
                self.assertIn(number, self.desktop.up)
                self.phone.note(11, "com.apple.MobileSMS", "Oz", "", "See you there", what=1)
                self.until(lambda: len(self.desktop.shown) == 2)
                self.assertEqual(self.desktop.shown[1][2:4], ("See you there", number))

    def test_a_change_or_an_end_while_we_still_ask_counts(self):
        self.phone.unmarked = ("com.reddit.Reddit",)
        self.phone.held = []
        self.phone.note(1, "com.reddit.Reddit", "Old", "", "Hours ago", ago=5284)
        self.come()
        self.until(lambda: len(self.phone.held) == 1)                # It has told us the notice, and not yet the app's name.
        self.phone.note(1, "com.reddit.Reddit", "Old", "", "Hours ago, edited", ago=5284, what=1)
        self.rest(.2)
        self.phone.reply(self.phone.held.pop())
        self.rest(.4)
        self.assertEqual(self.titles(), [])                          # From before, so its change is too.
        self.phone.note(2, "com.apple.mobilephone", "Mom", "", "Missed", category=2)
        self.until(lambda: len(self.phone.held) == 1)
        self.phone.news(2, 2)
        self.rest(.2)
        self.phone.reply(self.phone.held.pop())
        self.rest(.4)
        self.assertEqual(self.titles(), [])
        self.phone.note(3, "com.apple.mobilemail", "Oz", "", "Ramp at six")
        self.until(lambda: len(self.phone.held) == 1)
        self.phone.note(3, "com.apple.mobilemail", "Oz", "", "Ramp at seven", what=1)
        self.rest(.2)
        self.phone.reply(self.phone.held.pop())
        self.until(lambda: len(self.desktop.shown) == 2)
        self.assertEqual([s[2:4] for s in self.desktop.shown], [("Ramp at six", 0), ("Ramp at seven", 1)])

    def test_the_same_words_again_are_a_second_message(self):
        self.phone.unmarked = ("com.apple.MobileSMS",)
        self.come()
        for uid, ago in ((1, 10), (2, 0), (3, None), (4, None)):
            self.phone.note(uid, "com.apple.MobileSMS", "Oz", "", "ok", ago=ago)
            self.rest(1.1)
        self.assertEqual(self.titles(), ["Oz"] * 4)
        self.renumber()
        self.assertEqual(self.titles(), ["Oz"] * 4)

    def test_a_message_shows_with_its_app_and_text_and_clears_on_both_sides(self):
        self.assertEqual([u.lower() for u in self.radio.solicited], ["7905f431-b5ce-4e99-a40f-4b1e122d00d0"])
        self.come()
        self.phone.note(7, "com.apple.MobileSMS", "Oz", "", "Rail at <5>? 🛹 " + "yes " * 90)
        self.phone.note(8, "com.apple.MobileSMS", "Nevan", "Crew", "In.")
        self.until(lambda: len(self.desktop.shown) == 2)
        app, title, body, _, hints = self.desktop.shown[0]
        self.assertEqual((app, title), ("Messages", "Oz"))
        self.assertTrue(body.startswith("Rail at &lt;5&gt;? 🛹 yes yes"))
        self.assertEqual(hints["urgency"], 1)
        self.assertEqual(self.desktop.shown[1][:3], ("Messages", "Nevan", "Crew\nIn."))
        self.phone.news(2, 7)
        self.until(lambda: 1 not in self.desktop.up)
        self.assertEqual(self.phone.acts, [])
        self.desktop.NotificationClosed(2, 2)
        self.until(lambda: self.phone.acts == [(8, 1)])

    def test_old_ones_stay_quiet_and_one_that_times_out_stays_on_the_phone(self):
        self.come()
        self.phone.note(1, "com.apple.MobileSMS", "Old", "", "", flags=4 | 16)
        self.phone.note(2, "com.apple.MobileSMS", "New", "", "", flags=1 | 16)
        self.until(lambda: self.desktop.shown)
        self.desktop.NotificationClosed(1, 1)
        self.rest()
        self.assertEqual([s[1] for s in self.desktop.shown], ["New"])
        self.assertEqual(self.desktop.shown[0][4]["urgency"], 0)
        self.assertEqual(self.phone.acts, [])
        self.phone.note(2, "com.apple.MobileSMS", "New", "", "And more", what=1)
        self.until(lambda: len(self.desktop.shown) == 2)
        self.assertEqual(self.desktop.shown[1][3], 1)

    def test_clearing_a_call_never_declines_it(self):
        self.come()
        self.phone.note(3, "com.apple.mobilephone", "Mom", "", "Incoming Call", flags=8 | 16, category=1)
        self.until(lambda: self.desktop.up)
        self.desktop.NotificationClosed(1, 2)
        self.rest()
        self.assertEqual(self.phone.acts, [])

    def test_it_comes_back_after_the_phone_leaves_and_never_hears_a_stranger(self):
        self.come()
        self.phone.go()
        self.until(lambda: self.radio.beacon)
        self.phone.come()
        self.until(lambda: self.phone.ends[SOURCE].on and self.radio.beacon is None)
        self.phone.note(1, "com.apple.MobileSMS", "Back", "", "")
        self.until(lambda: self.desktop.shown)
        self.phone.go()
        self.until(lambda: self.radio.beacon)
        self.phone.forgotten()
        self.phone.device.faces[DEVICE]["Paired"] = False
        self.phone.come()
        self.rest()
        self.assertFalse(self.phone.ends[SOURCE].on)
        self.phone.device.put(DEVICE, Paired=True)
        self.until(lambda: self.phone.ends[SOURCE].on)

    def test_a_hundred_at_once_and_garbage_do_not_stop_it(self):
        self.come()
        for data in (b"", b"\0", bytes(200), b"\xff" * 64):
            self.phone.say(SOURCE, data)
            self.phone.say(DATA, data)
        self.phone.note(500, "com.apple.MobileSMS", "Gone", "", "")
        del self.phone.notes[500]
        for uid in range(1000, 1050):
            self.phone.note(uid, "com.apple.MobileSMS", f"N{uid}", "", "x")
        self.until(lambda: sum(s[1].startswith("N1") for s in self.desktop.shown) == 50, 12)
        self.assertIsNone(self.helper.poll())

    def test_with_notices_off_the_page_only_lets_a_phone_find_this_pc(self):
        self.unpaired()
        line = self.look()
        self.until(self.visible)
        self.helper.terminate()              # Turned off with the page open: this PC hides again at once.
        self.until(lambda: not self.visible())
        self.assertEqual(self.helper.wait(5), 0)
        line.close()
        self.phone.note(1, "com.apple.MobileSMS", "Oz", "", "Private")
        for how in ("hangs up", "is stopped"):
            with self.subTest(how=how), subprocess.Popen([os.environ["NOTICES"], "found"], env=self.env, stdin=subprocess.PIPE) as finder:
                self.until(self.visible)
                self.radio.put(ADAPTER, Discoverable=False)      # Bluetooth's three minutes are up.
                self.until(self.visible)
                self.phone.come(REGULAR)
                self.rest(.5)
                self.assertEqual((self.phone.ends[SOURCE].times, self.phone.device.calls, self.desktop.shown), (0, (), []))
                finder.stdin.close() if how == "hangs up" else finder.terminate()
                self.until(lambda: not self.visible())
                self.assertEqual(finder.wait(5), 0)
                self.phone.go()

    def test_it_says_when_bluetooth_is_off(self):
        self.radio.put(ADAPTER, Powered=False)
        self.until(lambda: self.state() == "dark")
        self.radio.put(ADAPTER, Powered=True)
        self.until(lambda: self.state() == "waiting")

    def test_it_ends_with_bluetooth_and_costs_next_to_nothing(self):
        self.come()
        self.phone.note(1, "com.apple.MobileSMS", "Hi", "", "")
        self.until(lambda: self.desktop.shown)
        self.rest(.5)
        roll = Path(f"/proc/{self.helper.pid}/smaps_rollup").read_text()
        private = sum(int(n) for n in re.findall(r"Private_Dirty:\s+(\d+)", roll))
        before = Path(f"/proc/{self.helper.pid}/status").read_text()
        self.rest(2)
        after = Path(f"/proc/{self.helper.pid}/status").read_text()
        wakes = [int(re.search(r"^voluntary_ctxt_switches:\s+(\d+)", s, re.M)[1]) for s in (before, after)]
        print(f"its own memory {private} KB, wakeups in two idle seconds {wakes[1] - wakes[0]}")
        self.assertLess(private, 1500)
        self.assertEqual(wakes[0], wakes[1])
        self.bluez.InterfacesRemoved(HCI, [ADAPTER])
        self.assertEqual(self.helper.wait(5), 0)


if __name__ == "__main__":
    faulthandler.dump_traceback_later(100, exit=True)
    with tempfile.TemporaryDirectory() as built:      # The same helper, with seconds a fifth as long, and with minutes about one.
        os.environ["NOTICES"] = built + "/bros-phone-notices"
        for second, name in ((20000, "-quick"), (200000, "")):
            subprocess.run(["make", "-s", "-C", str(HERE), "BUILD=" + built, f"CFLAGS=-O2 -DSECOND={second}ull", os.environ["NOTICES"]], check=True)
            os.replace(os.environ["NOTICES"], os.environ["NOTICES"] + name)
        unittest.main()
