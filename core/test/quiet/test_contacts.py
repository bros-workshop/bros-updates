"""Exercise user-requested contact boundaries with local, recording transports."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / "report/test"), str(ROOT / "apps/lib")]
import manager
import test_tickets
import test_transport


class ContactTests(unittest.TestCase):
    def test_approved_ticket_matches_delivered_files(self):
        fixture = test_tickets.Tickets()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        images = [test_tickets.png()]
        fixture.store.save(fixture.ticket, images)
        reviewed = test_tickets.unpack(fixture.store.read(fixture.ticket_id))
        test_tickets.queue(fixture.store, fixture.ticket_id, *reviewed)
        self.assertEqual(fixture.send(metered=True), "Received")
        folder = f"tickets/{fixture.ticket_id}"
        self.assertEqual(fixture.remote.files, {
            f"{folder}/ticket.json": test_tickets.json_bytes(reviewed[0]),
            f"{folder}/screenshot-1.png": reviewed[1][0],
        })
        self.assertEqual(fixture.remote.issues[0]["body"], f"Reviewed ticket files: `{folder}/`")

    def test_apps_names_flathub_before_first_contact_and_reuses_fresh_catalog(self):
        events = []

        def emit(message, **_):
            events.append(message)

        def read(argv, message, *, network=False, timeout=None):
            if network:
                events.append(argv)
                return ""
            self.assertEqual(argv[1], "remotes")
            return "flathub\thttps://dl.flathub.org/repo/\t" if events else ""

        with (tempfile.TemporaryDirectory() as root,
              patch.object(manager, "flatpak_tool", return_value="flatpak"),
              patch.object(manager, "read", side_effect=read),
              patch.object(manager, "appstream_path", return_value=Path(root) / "catalog.xml") as catalog,
              patch.object(manager, "cache_dir", return_value=Path(root))):
            name = manager.flathub(emit)
            manager.catalog(name, emit)
            catalog.return_value.touch()
            manager.catalog(name, emit)
        self.assertEqual(len(events), 4)
        self.assertIn("dl.flathub.org", events[0])
        self.assertEqual(events[1], ["flatpak", "remote-add", "--user", "--if-not-exists", "--", "flathub",
                                     "https://dl.flathub.org/repo/flathub.flatpakrepo"])
        self.assertIn("Flathub", events[2])
        self.assertEqual(events[3], ["flatpak", "update", "--user", "--appstream", "--noninteractive", "--", "flathub"])


def load_tests(loader, suite, pattern):
    # Reuse the components' fixture assertions for pending previews and changed approvals.
    suite.addTest(test_transport.ReportTests("test_queue_preview_retry_and_exact_destination"))
    suite.addTest(test_tickets.Tickets("test_queued_content_mutation_never_reaches_transport"))
    return suite


if __name__ == "__main__":
    unittest.main()
