"""Exercise reports without actual GitHub, NetworkManager or Secret Service."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

import importlib.machinery
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import MagicMock, Mock, patch
from urllib.error import HTTPError

COMPONENT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(COMPONENT / "lib"), str(COMPONENT / "bin")]

from transport import CRASH_INTERVAL, DAY, HOUR, MAX_ATTEMPTS, GitHubSender, Reports
from transport import DeliveryDeferred, coredump_since, network_is_safe, repository_for


def build(machine, *, include_name):
    return {"machine": machine, "name": "example" if include_name else None}


def render(report):
    return json.dumps(report)


class ReportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.now = 100 * DAY
        self.sender = Mock(is_private=Mock(return_value=True))
        self.trusted = True
        self.reports = Reports(
            self.temp.name, sender=self.sender, clock=lambda: self.now,
            safe_network=lambda: self.trusted,
        )

    def deliver(self, reason="manual"):
        return self.reports.deliver(reason, build, render)

    def test_schedule_permission_and_revoked_queue(self):
        with patch("transport.schedule", return_value=False):
            with self.assertRaises(ValueError):
                self.reports.configure(enabled=True, sync=True)
            self.assertFalse(self.reports.consent.exists())
            self.assertFalse(self.reports.identity.exists())
        with patch("transport.schedule", return_value=True):
            self.reports.configure(enabled=True, sync=True)
        self.reports.configure(include_name=True)
        with patch("transport.schedule", return_value=False):
            with self.assertRaises(ValueError):
                self.reports.configure(enabled=False, sync=True)
        self.assertFalse(self.reports.preferences()["enabled"])
        # Simulate an interrupted revocation before deletion of the queued report.
        self.reports.queue.write_text("{}")
        with patch("transport.schedule", return_value=True):
            self.reports.configure(enabled=True, sync=True)
        self.assertFalse(self.reports.queue.exists())
        self.assertFalse(self.reports.preferences()["include_name"])
        self.reports.consent.write_text('{"enabled": "false"}')
        with self.assertRaises(ValueError):
            self.reports.status()
        self.reports.configure(enabled=False)
        self.assertFalse(self.reports.status()["enabled"])

    def test_consent_defaults_and_id(self):
        self.assertEqual(self.deliver(), "disabled")
        self.assertEqual(self.sender.mock_calls, [])
        self.assertFalse(self.reports.consent.exists())
        report = self.reports.preview(build, render)
        self.assertEqual(report, self.reports.preview(build, render))
        self.assertIsNone(json.loads(report)["name"])
        self.assertEqual(self.reports.identity.stat().st_mode & 0o777, 0o600)

    def test_queue_preview_retry_and_exact_destination(self):
        self.reports.configure(enabled=True, include_name=None)
        self.trusted = False
        self.assertEqual(self.deliver(), "queued")
        self.assertEqual(self.sender.mock_calls, [])
        with patch(f"{__name__}.build", side_effect=AssertionError("queue already built")):
            body = self.reports.preview(build, render)
        self.assertEqual(self.reports.queue.stat().st_mode & 0o777, 0o600)
        self.now += HOUR
        self.trusted = True
        self.assertEqual(self.deliver("retry"), "sent")
        repo = repository_for(json.loads(body)["machine"])
        self.sender.is_private.assert_called_once_with(repo)
        self.sender.create_issue.assert_called_once_with(repo, body)
        self.assertFalse(self.reports.queue.exists())

    def test_non_private_no_post_and_bounded_retry(self):
        self.reports.configure(enabled=True)
        self.sender.is_private.return_value = False
        for attempt in range(MAX_ATTEMPTS - 1):
            self.assertEqual(self.deliver(), "queued")
            self.now += HOUR * 2 ** attempt
        self.assertEqual(self.deliver("retry"), "expired")
        self.assertEqual(self.deliver("retry"), "empty")
        self.sender.create_issue.assert_not_called()

    def test_queue_clears_on_name_change_and_revocation(self):
        self.reports.configure(enabled=True)
        self.reports.configure(include_name=True)
        self.trusted = False
        self.deliver()
        self.assertEqual(json.loads(self.reports.preview(build, render))["name"], "example")
        self.reports.configure(include_name=False)
        self.assertFalse(self.reports.queue.exists())
        self.assertIsNone(json.loads(self.reports.preview(build, render))["name"])
        self.deliver()
        self.reports.configure(enabled=False)
        self.assertFalse(self.reports.queue.exists())
        self.assertEqual(self.deliver("weekly"), "disabled")

    def test_off_waits_for_in_flight_send(self):
        self.reports.configure(enabled=True)
        posting = threading.Event()
        release = threading.Event()
        revoked = threading.Event()

        def post(*_):
            posting.set()
            release.wait(3)

        def revoke():
            self.reports.configure(enabled=False)
            revoked.set()

        self.sender.create_issue.side_effect = post
        delivery = threading.Thread(target=self.deliver)
        off = threading.Thread(target=revoke)
        delivery.start()
        try:
            self.assertTrue(posting.wait(2))
            off.start()
            self.assertFalse(revoked.wait(0.05))
        finally:
            release.set()
            delivery.join()
            if off.ident is not None:
                off.join()
        self.assertTrue(revoked.is_set())
        self.assertEqual(self.deliver(), "disabled")
        self.assertEqual(self.sender.create_issue.call_count, 1)

    def test_detect_crashes_and_throttle(self):
        self.reports.configure(enabled=True)
        path = Path(self.temp.name) / "hyprland"
        path.mkdir()
        marker = path / "hyprlandCrashReport12.txt"
        marker.write_text("synthetic")
        with patch.dict(os.environ, {"XDG_CACHE_HOME": self.temp.name}):
            os.utime(marker, (self.now - 10, self.now - 10))
            self.assertFalse(self.reports.detect_crash())
            self.now += 60
            os.utime(marker, (self.now, self.now))
            self.assertTrue(self.reports.detect_crash())
            self.assertFalse(self.reports.detect_crash())
            self.assertEqual(self.deliver("crash"), "sent")
            self.now += 60
            os.utime(marker, (self.now, self.now))
            self.assertTrue(self.reports.detect_crash())
            self.assertEqual(self.deliver("crash"), "rate-limited")
            self.now += CRASH_INTERVAL
            self.assertEqual(self.deliver("crash"), "sent")

    def test_ambiguous_post_is_not_retried(self):
        self.reports.configure(enabled=True)
        self.sender.create_issue.side_effect = TimeoutError
        self.assertEqual(self.deliver(), "uncertain")
        self.assertEqual(self.deliver("retry"), "empty")
        self.sender.create_issue.assert_called_once()

    def test_connect_only_stores_in_keyring(self):
        token = "synthetic test string passed only to the patched keyring"
        with patch("transport.save_token") as store:
            self.reports.connect(token)
            repo = self.reports.status()["repository"]
            store.assert_called_once_with(repo, token)
        self.assertNotIn(token, self.reports.connection.read_text())
        self.assertEqual(json.loads(self.reports.connection.read_text()), {"repository": repo})

    def test_rest_rejects_redirects_and_exactly_validates_private_repository(self):
        token = "github_pat_" + "synthetic_" * 3
        repo = repository_for(self.reports.machine_id())
        sender = GitHubSender(token)
        sender.opener = MagicMock()
        response = sender.opener.open.return_value.__enter__.return_value
        response.status = 200
        fake = {"full_name": repo, "private": True, "visibility": "private", "has_issues": True}
        response.read.return_value = json.dumps(fake).encode()
        self.assertTrue(sender.is_private(repo))
        request = sender.opener.open.call_args.args[0]
        self.assertEqual(request.full_url, f"https://api.github.com/repos/{repo}")
        self.assertEqual(request.get_method(), "GET")
        for key, value in (("visibility", "public"), ("full_name", "elsewhere/repo"), ("private", False)):
            response.read.return_value = json.dumps({**fake, key: value}).encode()
            self.assertFalse(sender.is_private(repo))
        handler = next(h for h in GitHubSender(token).opener.handlers if h.__class__.__name__ == "NoRedirects")
        self.assertIsNone(handler.redirect_request(request, None, 302, "", {}, "https://elsewhere/"))
        sender.opener.open.side_effect = HTTPError(request.full_url, 302, "", {}, None)
        with self.assertRaises(DeliveryDeferred):
            sender.create_issue(repo, "test")


class NetworkTests(unittest.TestCase):
    def test_coredump_watcher_limits_uid_process_fields_and_freshness(self):
        since, now = 1_795_800_000, 1_795_800_060
        uid = str(os.geteuid())

        def row(epoch, user, process):
            return json.dumps({
                "__REALTIME_TIMESTAMP": str(epoch * 1_000_000),
                "COREDUMP_UID": user,
                "COREDUMP_COMM": process,
            })

        output = "\n".join([
            row(since - 1, uid, "noctalia"),
            row(since + 4, uid, "noctalia"),
            row(since + 6, "987654321", "noctalia"),
            row(since + 8, uid, "unrelated"),
            row(now + 4, uid, "noctalia"),
        ])
        with patch("transport.command_output", return_value=output) as command:
            self.assertEqual(coredump_since(since, now), since + 4)
        self.assertIn("--output-fields=__REALTIME_TIMESTAMP,COREDUMP_UID,COREDUMP_COMM",
                      command.call_args.args)

    def test_explicit_unmetered_and_hotspot_fail_closed(self):
        route = '[{"dst":"default","dev":"wlan0"}]'
        answers = {
            "CONNECTIVITY,METERED": "full:no",
            "GENERAL.TYPE,GENERAL.METERED,GENERAL.CON-UUID": "wifi\nno\nprofile",
            "802-11-wireless.mode": "infrastructure",
            "connection.metered": "no",
            "ipv4.method": "auto",
            "ipv6.method": "auto",
        }

        def network(*args):
            return answers[args[args.index("-g") + 1]]

        with (patch("transport.subprocess.check_output", return_value=route),
              patch("transport.command_output", side_effect=network)):
            self.assertTrue(network_is_safe())
            for key, invalid in (
                ("connection.metered", "unknown"),
                ("GENERAL.TYPE,GENERAL.METERED,GENERAL.CON-UUID", "wifi\nguess-no\nprofile"),
                ("802-11-wireless.mode", "ap"),
                ("ipv4.method", "shared"),
                ("CONNECTIVITY,METERED", "limited:no"),
            ):
                with patch.dict(answers, {key: invalid}):
                    self.assertFalse(network_is_safe())
        with patch("transport.subprocess.check_output", side_effect=FileNotFoundError):
            self.assertFalse(network_is_safe())


class MaintainerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        loader = importlib.machinery.SourceFileLoader("transport_cli", str(COMPONENT / "bin/bro-report"))
        spec = importlib.util.spec_from_loader(loader.name, loader)
        cls.cli = importlib.util.module_from_spec(spec)
        loader.exec_module(cls.cli)

    def test_what_its_page_says(self):
        def said(enabled, connected, last="none"):
            return self.cli.page({"enabled": enabled, "connected": connected, "last_result": last})
        self.assertEqual((said(False, False)["title"], said(False, False)["lamps"]), ("Weekly reports are off", [1, 0, 0]))
        self.assertEqual(said(True, False)["off"], {"now": "Connect delivery first."})
        ready = said(True, True, "sent")
        self.assertEqual((ready["detail"], ready["lamps"]), ("Report sent.", [1, 1, 1]))
        self.assertNotIn("off", ready)

    def test_overlapping_windows_count_distinct_crash_refs(self):
        machine = "6b0ad439-f61a-4e8d-8e2d-5d8902e4547c"
        template = (
            f"Bro Signal report\n\nMachine ID: {machine}\n\nRelease and desktop\n"
            "- Version: 1.2.3\n- Revision: abc123\n- Activated_Utc: 2026-11-15\n\n"
            "Left on read\n- 5 × miss: bro example\n\nRecent crashes (past 7 days)\n"
        )
        one = "- 2026-11-21 UTC · Hyprland crash report · ref 0123456789abcdef\n"
        two = "- 2026-11-21 UTC · Hyprland crash report · ref 0123456789abc000\n"
        old = "- 2026-11-14 UTC · Hyprland crash report · ref 0123456789abc111\n"
        output = self.cli.summarize(machine, [
            {"createdAt": "2026-11-21T00:00:00Z", "body": template + one + old},
            {"createdAt": "2026-11-22T00:00:00Z", "body": template + one + two},
        ])
        self.assertIn("1.2.3", output)
        self.assertIn("since release activation (2026-11-15 UTC): 2", output)
        self.assertIn("bro example", output)


if __name__ == "__main__":
    unittest.main()
