"""Check saved mouse preferences and the renderer after interruptions and competing edits."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import copy
import io
import os
import subprocess
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

LIB = Path(__file__).resolve().parents[1] / "lib"
sys.path.insert(0, str(LIB))
import effect_store as store
import mouse
import plasma


class MouseStoreTest(unittest.TestCase):
    def setUp(self):
        home = Path(self.enterContext(TemporaryDirectory(dir=Path.home())))
        self.enterContext(patch.dict(os.environ, {
            "HOME": str(home), "XDG_CONFIG_HOME": str(home / ".config"),
            "XDG_STATE_HOME": str(home / ".local/state"), "HYPRBRO_STATE": str(home / "state"),
            "HYPRBRO_DECK": str(home / "deck.json"), "HYPRBRO_NO_LIVE": "1",
        }))
        self.deck = home / "deck.json"
        self.deck.write_text('{"name":"golden-era"}')
        self.activated = self.enterContext(patch.object(plasma, "_apply_live", return_value="offline"))
        self.enterContext(patch.object(mouse, "build_has_effects", return_value=True))
        self.enterContext(redirect_stdout(io.StringIO()))
        self.catalog = mouse.catalog()
        self.state, self.config = mouse.state_file(), mouse.conf_path()
        self.pending = self.state.with_name("mouse.pending")
        self.epochs = self.state.with_name("mouse.epochs")

    def edit(self):
        return store.writer(mouse, self.catalog)

    def save(self, key, value):
        with self.edit() as tx:
            result = mouse.dispatch(["set", key, value], self.catalog, copy.deepcopy(tx.before), tx.deck)
            self.assertEqual(result, 0)
            return tx.receipt

    def snapshot(self):
        return tuple(store._read(path) for path in (self.state, self.config, self.pending, self.epochs))

    def assert_consistent(self):
        expected = mouse.render(self.catalog, mouse.load_state(), mouse.deck())
        self.assertEqual(store._read(self.config), None if expected is None else expected.encode())
        self.assertFalse(self.pending.exists())

    def assert_blocked(self, message):
        before = self.snapshot()
        with redirect_stderr(io.StringIO()) as errors:
            self.assertEqual(mouse.main(["set", "adhd.shift", "7"]), 2)
        self.assertIn(message, errors.getvalue())
        self.assertNotIn("Traceback", errors.getvalue())
        self.assertEqual(before, self.snapshot())

    def test_damaged_history_or_pending_never_becomes_an_edit(self):
        self.state.parent.mkdir(parents=True)
        for path, label, extra in (
            (self.pending, "recovery record", ['{}', '{"config":23}', '{"config":[null]}',
                                               '{"config":[null,[]]}', '{"config":[null,"0"]}']),
            (self.epochs, "change history", ['{"adhd":false}', '{"glass":"abc"}']),
            (self.state, "mouse", ['{"params":[]}', '{"params":{"adhd":false}}',
                                      '{"glass":[]}', '{"effect":1}', '{"params":{"petals":{"amount":"oops"}}}',
                                      '{"params":{"adhd":{"shift":[]}}}',
                                      '{"params":{"adhd":{"style":"glow\\nduplicate = true"}}}']),
        ):
            for raw in ["", "[]", "{", "true", "null", *extra]:
                with self.subTest(path=path.name, raw=raw):
                    path.write_text(raw)
                    self.assert_blocked(label)
            path.unlink()
        self.activated.assert_not_called()

    def test_one_group_only_and_no_metadata_side_effects(self):
        with self.edit() as tx:
            for mutation in ({"params": {"unknown": {}}}, {"params": {"adhd": 3}},
                             {"glass": "held", "effect": "adhd"}, {"glass": "held", "other": 1},
                             {"effect": "unavailable"}, {"glass": "unavailable"},
                             {"params": {"adhd": {"shift": True}}}):
                with self.subTest(mutation=mutation), self.assertRaises(store.Conflict):
                    tx.commit({**tx.before, **mutation})
            self.assertIsNone(tx.receipt)
        self.assertEqual(self.snapshot(), (None,) * 4)
        self.activated.assert_not_called()

    def test_fresh_save_cannot_recreate_a_profile_deleted_after_read(self):
        self.save("effect", "adhd")
        stale = mouse.load_state()
        self.state.unlink()
        stale["effect"] = "hellfire"
        before = self.snapshot()
        with self.assertRaises(store.Conflict):
            mouse.save_state(stale)
        self.assertEqual(before, self.snapshot())
        fresh = mouse.load_state()
        fresh["effect"] = "adhd"
        self.save("glass", "held")
        with self.assertRaises(store.Conflict):
            mouse.save_state(fresh)
        self.assertEqual(mouse.load_state()["glass"], "held")

    def test_undo_restores_missing_group_and_retains_other_edits(self):
        self.save("effect", "adhd")
        receipt = self.save("adhd.preset", "poolside")
        self.save("sakura.amount", "0.5")
        other = mouse.load_state()["params"]["sakura"]
        with self.edit() as tx:
            tx.undo(receipt)
        after = mouse.load_state()
        self.assertEqual(after["params"], {"sakura": other})
        self.assertEqual(after["effect"], "adhd")
        self.assert_consistent()
        with self.edit() as tx, self.assertRaises(store.Conflict):
            tx.undo(receipt)

    def test_same_value_after_intervening_change_does_not_revive_undo(self):
        receipt = self.save("adhd.shift", "7")
        self.assertIsNone(self.save("adhd.shift", "7"))
        with self.edit() as tx:
            tx.check("adhd", receipt[1])
        self.save("adhd.shift", "9")
        self.save("adhd.shift", "7")
        before = self.snapshot()
        with self.edit() as tx, self.assertRaises(store.Conflict):
            tx.undo(receipt)
        self.assertEqual(before, self.snapshot())

    def test_changed_deck_invalidates_pending_edit(self):
        receipt = self.save("glass", "held")
        before = self.snapshot()
        with self.edit() as tx, self.assertRaises(store.Conflict):
            self.deck.write_text('{"name":"hellfire"}')
            tx.commit({**tx.before, "glass": "every"})
        with self.edit() as tx, self.assertRaises(store.Conflict):
            tx.undo(receipt)
        self.assertEqual(before, self.snapshot())

    def test_reload_failure_restores_profile_and_derived_file(self):
        self.save("effect", "adhd")
        before = self.snapshot()[:3]
        self.activated.side_effect = [OSError("reload failed"), "offline"]
        with self.assertRaisesRegex(OSError, "reload failed"):
            self.save("adhd.preset", "poolside")
        self.assertEqual(before, self.snapshot()[:3])
        self.assert_consistent()

    def interrupted(self):
        self.save("effect", "adhd")
        before = self.snapshot()
        child = """
import os, sys
sys.path.insert(0, sys.argv[1])
import effect_store as store, mouse
mouse.build_has_effects = lambda: True
replace = store._replace
def interrupt(path, value):
    if path == mouse.conf_path():
        os._exit(88)
    replace(path, value)
store._replace = interrupt
sys.exit(mouse.main(["set", "adhd.preset", "poolside"]))
"""
        process = subprocess.run([sys.executable, "-IB", "-c", child, str(LIB)],
                                 capture_output=True, timeout=10)
        self.assertEqual(process.returncode, 88, process.stderr)
        self.assertTrue(self.pending.is_file())
        self.assertNotEqual(before[0], self.state.read_bytes())
        self.assertEqual(before[1], self.config.read_bytes())

    def test_crash_between_files_defers_reload_until_recovered(self):
        self.interrupted()
        self.activated.reset_mock()
        self.assertIn("deferred", plasma.apply_live())
        self.activated.assert_not_called()
        durable = self.state.read_bytes()
        with self.edit() as tx:
            self.assertIsNone(tx.receipt)
        self.assertEqual(durable, self.state.read_bytes())
        self.assert_consistent()
        self.activated.assert_called_once_with()

    def test_crash_with_third_party_renderer_edit_refuses_recovery(self):
        self.interrupted()
        self.config.write_bytes(b"# another edit\n")
        self.assert_blocked("changed during recovery")


if __name__ == "__main__":
    unittest.main()
