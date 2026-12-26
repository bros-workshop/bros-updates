"""The firewall helper against a real kernel and ufw's real rules, in a network of the test's own. DOOR names a built helper."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import asyncio
import os
from pathlib import Path
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE / "lib"))
import network
ME, PC, PHONE, PORT = os.getuid(), "192.168.1.23", "192.168.1.50", 2767
UNIT = (HERE / "door/bros-phone-door.service").read_text().splitlines()
ONE_RIGHT = ["setpriv", "--inh-caps=-all,+net_admin", "--ambient-caps=-all,+net_admin", "--bounding-set=-all,+net_admin", "--no-new-privs"]


def run(*words, check=True):
    done = subprocess.run(words, capture_output=True, text=True)
    if check and done.returncode:
        raise AssertionError(f"{words}: {done.stderr}")
    return done.stdout


def unit(key):
    return [line.split("=-", 1)[1].split() for line in UNIT if line.startswith(f"{key}=-") and "iptables" in line]


class Door(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.box = box = Path(tempfile.mkdtemp())
        # logind's own files say who's at the screen, the kernel's say what a card is. Both are ours to write in here.
        for name, where in (("logind", "/run/systemd"), ("cards", "/sys/class/net"), ("ufw", "/etc/ufw")):
            (box / name).mkdir()
            if name == "ufw":
                for rules in Path("/etc/ufw").glob("*.rules"):
                    shutil.copy(rules, box / name)
                (box / "ufw/ufw.conf").write_text("ENABLED=yes\nLOGLEVEL=off\n")
            os.makedirs(where, exist_ok=True)
            run("mount", "--bind", str(box / name), where)
        for folder in ("seats", "sessions", "users", "machines"):
            (box / "logind" / folder).mkdir()
        run("ip", "link", "set", "lo", "up")
        cls.home = os.open("/proc/self/ns/net", os.O_RDONLY)
        cls.other = subprocess.Popen(["unshare", "-n", "sleep", "600"])
        while os.readlink(f"/proc/{cls.other.pid}/ns/net") == os.readlink("/proc/self/ns/net"):
            time.sleep(.02)
        cls.there = os.open(f"/proc/{cls.other.pid}/ns/net", os.O_RDONLY)
        cls.wire("wlan0", "eth0")
        cls.over("ip", "addr", "add", f"{PHONE}/24", "dev", "eth0")
        # Somebody from the router's other network, sent on by the router.
        cls.over("ip", "addr", "add", "10.9.9.9/32", "dev", "lo")
        cls.over("ip", "link", "set", "lo", "up")
        run("/usr/lib/ufw/ufw-init", "start")

    @classmethod
    def tearDownClass(cls):
        cls.other.kill()
        cls.other.wait()

    @classmethod
    def wire(cls, ours, theirs):
        run("ip", "link", "add", ours, "type", "veth", "peer", "name", theirs, "netns", str(cls.other.pid))
        run("ip", "link", "set", ours, "up")
        cls.over("ip", "link", "set", theirs, "up")

    @classmethod
    def over(cls, *words):
        return run("nsenter", "-t", str(cls.other.pid), "-n", *words)

    def setUp(self):
        for card in (self.box / "cards").iterdir():
            shutil.rmtree(card)
        self.card("wlan0", "iwlwifi", "pci", radio=True)
        self.person(ME)
        run("ip", "link", "set", "wlan0", "up")
        run("ip", "addr", "replace", f"{PC}/24", "dev", "wlan0")
        self.addCleanup(run, "ip", "addr", "flush", "dev", "wlan0")
        run("ip", "route", "replace", "default", "via", PHONE)
        self.settle()
        self.server, held = network.claim(PC, PORT)          # the way Phone takes it
        for one in (self.server, *held):
            self.addCleanup(one.close)
        self.knock = socket.socket(socket.AF_UNIX)
        self.knock.bind(f"\0{self.id()}")
        self.knock.listen(4)
        self.addCleanup(self.knock.close)
        for line in unit("ExecStartPre"):
            run(*ONE_RIGHT, *line, check="-A" in line)       # nothing to take away the first time
            self.addCleanup(run, *ONE_RIGHT, *unit("ExecStopPost")[0], check=False)

    def settle(self, card="wlan0"):
        """The kernel says a cable is connected a moment after it is."""
        end = time.monotonic() + 20
        while "state UP" not in run("ip", "link", "show", card):
            self.assertLess(time.monotonic(), end)
            time.sleep(.05)

    def card(self, name, driver, bus, radio=False, changes=2):
        folder = self.box / "cards" / name
        shutil.rmtree(folder, ignore_errors=True)
        (folder / "device").mkdir(parents=True)
        (folder / "device/driver").symlink_to(f"../../bus/{bus}/drivers/{driver}")
        (folder / "device/subsystem").symlink_to(f"../../bus/{bus}")
        (folder / "carrier_changes").write_text(f"{changes}\n")
        if radio:
            (folder / "phy80211").symlink_to("../../ieee80211/phy0")

    def person(self, uid, kind="user"):
        for name, text in (("sessions/7", f"UID={uid}\nACTIVE=1\nSTATE=active\nCLASS={kind}\nSEAT=seat0\n"),
                           ("seats/seat0", f"IS_SEAT0=1\nACTIVE=7\nACTIVE_UID={uid}\nSESSIONS=7\nUIDS={uid}\n")):
            new = self.box / "logind" / "new"
            new.write_text(text)
            new.rename(self.box / "logind" / name)

    def helper(self):
        """What systemd does with a knock: hand the listening socket over as number 3."""
        env = {"LISTEN_FDS": "1", "PATH": "/usr/bin"}
        words = ["sh", "-c", 'LISTEN_PID=$$ exec "$@"', "sh", *ONE_RIGHT, os.environ["DOOR"]]
        job = subprocess.Popen(words, env=env, stderr=subprocess.PIPE, text=True, pass_fds=(3,),
                               preexec_fn=lambda: os.dup2(self.knock.fileno(), 3))
        self.addCleanup(job.stderr.close)
        self.addCleanup(job.wait)
        self.addCleanup(job.kill)
        return job

    def ask(self):
        line = socket.socket(socket.AF_UNIX)
        self.addCleanup(line.close)
        line.settimeout(20)
        line.connect(self.knock.getsockname())
        return line

    def open(self):
        line, job = self.ask(), self.helper()
        said = line.recv(9)
        self.assertEqual(said, b"open\n", said or job.stderr.read())
        return line, job

    def refused(self):
        line, job = self.ask(), self.helper()
        self.assertEqual(line.recv(9), b"")
        self.gone(job)

    def gone(self, job):
        """The helper went by itself, and its table with it."""
        self.assertEqual(job.wait(20), 0)
        self.shut()

    def reach(self, address=PC, port=PORT, wait=20, source=None):
        os.setns(self.there, os.CLONE_NEWNET)
        try:
            phone = socket.socket()
        finally:
            os.setns(self.home, os.CLONE_NEWNET)
        with phone:
            phone.settimeout(wait)
            if source:
                phone.bind((source, 0))
            try:
                phone.connect((address, port))
            except (TimeoutError, OSError):
                return False
            return True

    def shut(self):
        self.assertNotIn("bros_phone", run("nft", "list", "tables"))
        self.assertFalse(self.reach(wait=1.3))

    def test_the_unit_leaves_room_for_its_own_steps(self):
        """Found on a real PC: with TasksMax=1 every start failed after its first step, and left a line in ufw's chain."""
        said = dict(line.split("=", 1) for line in UNIT if "=" in line and not line.startswith(("#", "Exec")))
        self.assertGreater(sum(line.startswith("Exec") for line in UNIT), 1)
        self.assertGreaterEqual(int(said["TasksMax"]), 2)
        self.assertFalse({"@process", "@system-service", "clone", "clone3", "fork", "vfork"} & set(said["SystemCallFilter"].split()))

    def test_lines_of_failed_starts_never_pile_up(self):
        count = lambda: run("iptables", "-S", "ufw-user-input").count("2767")
        for _ in range(3):              # three starts whose last step never ran
            for line in unit("ExecStartPre"):
                run(*ONE_RIGHT, *line, check="-A" in line)
            self.assertEqual(count(), 1)
        self.assertIn(" ".join(unit("ExecStopPost")[0][1:]), (HERE / "door/switch").read_text())      # and the switch takes the same line out

    def test_open_for_the_line_and_not_a_moment_longer(self):
        self.shut()                                                        # with ufw's half in place, and only that
        line, job = self.open()
        self.assertTrue(self.reach())
        self.assertFalse(self.reach(port=PORT + 1, wait=1.3))
        self.assertFalse(self.reach(source="10.9.9.9", wait=1.3))          # the guest network
        self.assertEqual([part for part in Path(f"/proc/{job.pid}/status").read_text().splitlines()
                          if part.startswith("Cap") and "Bnd" not in part and int(part.split()[1], 16)], [])
        line.close()
        self.gone(job)

    def test_the_line_says_when_the_door_is_shut(self):
        """Phone keeps the port until then."""
        for _ in range(3):
            line, job = self.open()
            began = time.monotonic()
            asyncio.run(network.goodbye(line, 15))
            self.assertLess(time.monotonic() - began, 10)
            self.assertNotIn("bros_phone", run("nft", "list", "tables"))
            self.gone(job)

    def test_the_pcs_other_networks_reach_nobody(self):
        """Found by the review of December 25: the rule is for every home network, and Phone listens on one."""
        self.wire("eth9", "eth1")
        self.over("ip", "addr", "add", "10.20.30.50/24", "dev", "eth1")
        self.over("ip", "addr", "add", "172.16.5.50/24", "dev", "eth1")
        self.card("eth9", "r8152", "usb")
        run("ip", "addr", "add", "10.20.30.23/24", "dev", "eth9")
        self.settle("eth9")
        line, job = self.open()
        self.assertIn("ip daddr 10.20.30.23", run("nft", "list", "ruleset"))
        self.assertTrue(self.reach())
        self.nobody_else("10.20.30.23")
        run("ip", "addr", "add", "172.16.5.23/24", "dev", "eth9")          # one more while it's open: shut, and ours already
        self.nobody_else("172.16.5.23")
        self.gone(job)
        self.settle("eth9")
        line, job = self.open()
        self.assertIn("ip daddr 172.16.5.23", run("nft", "list", "ruleset"))
        self.nobody_else("172.16.5.23")
        self.assertTrue(self.reach())
        run("ip", "link", "del", "eth9")

    def nobody_else(self, address):
        for ways in ((), (socket.SO_REUSEADDR,), (socket.SO_REUSEPORT,), (socket.SO_REUSEADDR, socket.SO_REUSEPORT)):
            with socket.socket() as other, self.assertRaises(OSError):
                for way in ways:
                    other.setsockopt(socket.SOL_SOCKET, way, 1)
                other.bind((address, PORT))
                other.listen()
        self.assertFalse(self.reach(address, wait=1.3))

    def test_killed(self):
        for how in (signal.SIGKILL, signal.SIGSEGV, signal.SIGTERM):
            line, job = self.open()
            job.send_signal(how)
            job.wait(20)
            self.shut()
            self.assertEqual(line.recv(9), b"")

    def test_nothing_reads_what_is_sent(self):
        line = self.ask()
        try:
            line.sendall(b"0.0.0.0/0 22; flush ruleset\n" * 4000)          # before it has even started
        except (TimeoutError, BrokenPipeError):
            pass
        line.close()
        line = self.ask()
        line.sendall(b"\0" * 1000)
        job = self.helper()                                                # gets the first one, which hung up
        self.assertEqual(job.wait(20), 0)
        job = self.helper()
        self.assertEqual(line.recv(9), b"open\n")
        with self.assertRaises(BrokenPipeError):
            line.sendall(b"x")
        self.assertTrue(self.reach())
        self.assertIn(f"ip saddr 192.168.1.0/24 ip daddr {PC} tcp dport {PORT}", run("nft", "list", "ruleset"))

    def test_ufw_reload(self):
        line, job = self.open()
        run("/usr/lib/ufw/ufw-init", "force-reload")
        self.assertFalse(self.reach(wait=1.3))

    def test_another_network(self):
        line, job = self.open()
        run("ip", "addr", "add", "192.168.7.7/24", "dev", "wlan0")
        self.gone(job)
        run("ip", "addr", "del", "192.168.7.7/24", "dev", "wlan0")
        self.settle()
        line, job = self.open()
        self.card("wlan0", "iwlwifi", "pci", radio=True, changes=4)        # the same numbers from another Wi-Fi
        run("ip", "link", "set", "wlan0", "down")
        self.assertEqual(job.wait(20), 0)
        self.assertNotIn("bros_phone", run("nft", "list", "tables"))

    def test_only_the_person_at_the_screen(self):
        self.person(ME + 1)
        self.refused()
        self.person(ME, "greeter")
        self.refused()
        self.person(ME)
        line, job = self.open()
        self.person(ME + 1)                                                # somebody else signs in
        self.gone(job)

    def test_not_while_the_pc_falls_asleep(self):
        note = Path("/run/bros-phone-door-asleep")                         # the sleep unit's
        note.mkdir()
        try:
            line, job = self.ask(), self.helper()
            self.gone(job)                                                 # It doesn't even pick up. systemd hangs up on the caller.
        finally:
            note.rmdir()
        job = self.helper()
        self.assertEqual(line.recv(9), b"open\n")
        self.assertNotIn("sleep.target", "\n".join(l for l in UNIT if not l.startswith("#")))     # a conflict with it would cancel the sleep

    def test_only_a_real_card_on_a_home_network(self):
        cards = self.box / "cards"
        for driver, bus, radio in (("ipheth", "usb", False), ("rndis_host", "usb", False), ("cdc_ncm", "usb", False)):
            self.card("wlan0", driver, bus, radio)                         # a phone's hotspot over the cable
            self.refused()
        shutil.rmtree(cards / "wlan0")                                     # a tunnel, a bridge, a container
        self.refused()
        self.card("wlan0", "r8152", "usb")
        line, job = self.open()
        line.close()
        self.gone(job)
        for address in ("100.64.3.4/24", "8.8.4.4/24", "172.32.0.4/24", "192.168.1.23/32", "10.0.0.4/8"):
            run("ip", "addr", "flush", "dev", "wlan0")
            run("ip", "addr", "add", address, "dev", "wlan0")
            self.settle()
            self.refused()


if __name__ == "__main__":
    if os.environ.get("DOOR_ROOM") != "1":
        os.environ["DOOR_ROOM"] = "1"
        os.execvp("unshare", ["unshare", "--map-current-user", "--keep-caps", "--net", "--mount", "--fork", "--kill-child",
                              sys.executable, "-IB", *sys.argv])
    if "DOOR" not in os.environ:
        os.environ["DOOR"] = tempfile.mkdtemp() + "/phone-door"
        subprocess.run(["make", "-s", "-C", str(HERE / "door"), "OUT=" + os.environ["DOOR"]], check=True)
    os.dup2(os.open("/dev/null", os.O_RDONLY), 3)
    unittest.main()
