"""Exercise the existing Send listener with private compositor sockets, no live desktop."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import os
from pathlib import Path
import selectors
import socket
import socketserver
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / p) for p in ("send/lib", "hardware/test", "")]
from send import daemon, env
from test_desk_events import Bench, SCREEN, connection


class Listener(unittest.TestCase):
    def setUp(self):
        runtime = Path(self.enterContext(tempfile.TemporaryDirectory(dir=os.environ["HYPRBRO_TEST_RUNTIME"])))
        sig = "desk-test"
        directory = runtime / "hypr" / sig
        directory.mkdir(parents=True)
        self.enterContext(patch.dict(os.environ, XDG_RUNTIME_DIR=str(runtime), HYPRBRO_STATE=str(directory),
                                     HYPRBRO_ROOT=str(ROOT), HYPRBRO_HYPR_SIG=sig))
        b = self.b = Bench(directory)
        b.remember(2)
        b.events.close()
        b.spaces[2] = "eDP-1"

        class IPC(socketserver.BaseRequestHandler):
            def handle(self):
                self.request.sendall(b.request(self.request.recv(2048).decode()).encode())
        server = self.enterContext(socketserver.UnixStreamServer(str(directory / ".socket.sock"), IPC))
        loop = threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        loop.start()
        self.addCleanup(server.shutdown)
        self.source = self.enterContext(socket.socket(socket.AF_UNIX, socket.SOCK_STREAM))
        self.source.bind(str(directory / ".socket2.sock"))
        self.source.listen()
        self.source.settimeout(1)
        # Only the two socket handlers. No power, service, bus or signal hooks.
        d = self.d = daemon.Daemon.__new__(daemon.Daemon)
        d.sel = self.enterContext(selectors.DefaultSelector())
        d.sig, d.ino, d.walls, d.desks, d.s2 = None, None, None, None, None
        d.timers, d.timer_at, d.events, d.dry = [], {}, 0, False
        d.cfg = {"timing": {"game_settle_s": 0.1}}
        self.addCleanup(d.drop_hypr)

    def test_no_editing_with_a_dry_or_disabled_listener(self):
        for dry in (False, True):
            self.d.dry = dry
            with patch.object(env, "live_allowed", return_value=dry):
                self.assertTrue(self.d.connect_hypr())
                self.assertIsNone(connection(self.b.root))
                self.d.drop_hypr()

    def test_real_socket_and_debounce_without_an_open_editor(self):
        self.enterContext(patch.object(env, "live_allowed", return_value=True))
        self.assertTrue(self.d.connect_hypr())
        source = self.enterContext(self.source.accept()[0])
        self.b.events = self.d.desks
        self.assertIsNotNone(connection(self.b.root))
        self.assertEqual(self.d.timer_at, {})

        def emit(line):
            source.sendall(line)
            self.assertTrue(self.d.sel.select(1))
            self.d.on_socket2(self.d.s2)

        emit(b"configreloaded>>\nmonitoraddedv2>>1,DP-1,duplicate\n")
        self.assertNotIn("desks", self.d.timer_at)
        self.assertEqual(self.b.writes, [])
        self.b.monitors.remove(SCREEN)
        emit(b"monitorremovedv2>>2,DP-")
        self.assertNotIn("desks", self.d.timer_at)
        emit(b"1,Wide\n")
        first = self.d.timer_at["desks"]
        self.b.monitors.append(SCREEN)
        emit(b"monitoraddedv2>>3,DP-1,Wide\n")
        self.assertGreater(self.d.timer_at["desks"], first)
        self.d.cancel("games")
        threads, apply = [], self.b.events.settle
        with (patch.object(daemon.time, "monotonic", return_value=first+2),
              patch.object(self.b.events, "settle", side_effect=lambda: threads.append(apply()))):
            self.d._fire_due()
        self.assertEqual(self.d.timer_at, {})
        self.assertIsNone(self.d._timeout())
        self.assertEqual(len(threads), 1)
        threads[0].join(timeout=3)
        self.assertFalse(threads[0].is_alive())
        self.assertEqual(self.b.writes, [(2, "DP-1")])
        self.d.drop_hypr()
        self.assertIsNone(connection(self.b.root))


if __name__ == "__main__":
    unittest.main()
