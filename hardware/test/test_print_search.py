import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "core/pin"))
import print_search as service
from hardware.lib import print_search as client


class FakeDiscovery:
    def __init__(self):
        self.running, self.events = False, []

    def start(self):
        self.events.append("start")
        self.running = True
        return True

    def stop(self):
        if self.running:
            self.events.append("stop")
        self.running = False


class Service(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "search.sock"
        self.server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.server.bind(str(self.path))
        self.server.listen(4)
        self.addCleanup(self.server.close)
        self.discovery = FakeDiscovery()

    def run_service(self, **limits):
        thread = threading.Thread(target=service.serve, args=(self.server, self.discovery), kwargs=limits)
        thread.start()
        return thread

    def test_discovery_runs_only_while_a_search_is_connected(self):
        thread = self.run_service(idle=0.4, limit=30)
        with client.session(self.path):
            self.assertTrue(self.discovery.running)
            with client.session(self.path):  # nested search shares the connection
                self.assertEqual(self.discovery.events, ["start"])
            self.assertTrue(self.discovery.running)
        deadline = time.monotonic() + 2
        while self.discovery.running and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertFalse(self.discovery.running)
        thread.join(3)
        self.assertFalse(thread.is_alive())
        self.assertEqual(self.discovery.events, ["start", "stop"])

    def test_no_search_never_starts_discovery(self):
        thread = self.run_service(idle=0.1)
        thread.join(2)
        self.assertFalse(thread.is_alive())
        self.assertEqual(self.discovery.events, [])

    def test_a_search_that_never_ends_is_cut_off(self):
        thread = self.run_service(idle=0.1, limit=0.3)
        conn = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        conn.connect(str(self.path))
        self.assertEqual(conn.recv(16), b"ready\n")
        thread.join(3)
        conn.close()
        self.assertFalse(thread.is_alive())
        self.assertEqual(self.discovery.events, ["start", "stop"])

    def test_missing_socket_is_a_plain_search(self):
        with client.session(self.path.with_name("absent.sock")):
            pass
        self.assertEqual(self.discovery.events, [])


class Units(unittest.TestCase):
    def calls(self, active):
        seen = []

        def run(argv, **_):
            seen.append(argv[1:])
            code = 0 if argv[1] != "is-active" or active else 3
            return subprocess.CompletedProcess(argv, code)
        return seen, run

    def test_stops_only_what_it_started(self):
        seen, run = self.calls(active=False)
        found = service.Discovery(run)
        self.assertTrue(found.start())
        found.stop()
        self.assertEqual(seen, [["is-active", "--quiet", "avahi-daemon.service"],
                                ["start", "avahi-daemon.service"],
                                ["stop", "avahi-daemon.service", "avahi-daemon.socket"]])

    def test_leaves_an_administrator_choice_alone(self):
        seen, run = self.calls(active=True)
        found = service.Discovery(run)
        self.assertTrue(found.start())
        found.stop()
        self.assertEqual(seen, [["is-active", "--quiet", "avahi-daemon.service"]])


if __name__ == "__main__":
    unittest.main()
