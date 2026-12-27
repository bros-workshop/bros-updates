"""Check saved TV calibration against synthetic monitor replies."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from hardware.lib.display_layout import Layout
from hardware.lib.tv_profiles import TVProfiles, observe, check_fit

PORT = "HDMI-A-1"
BOX = dict(x=80, y=40, width=1720, height=900)
DEST = dict(x=140, y=40, width=1600, height=900)


def panel(port=PORT, serial="unit-PRIVATE", generation="plug_1", scale=1, transform=0,
          width=1920, height=1080, active=None, **extra):
    w, h = (height, width) if transform % 2 else (width, height)
    capability = dict(version=1, generation=generation, available=True,
                      logical=dict(width=round(w/scale), height=round(h/scale)),
                      physical=dict(width=w, height=h), rect=active, destination=None)
    if active is not None:
        capability["destination"] = check_fit(active, capability)
    row = dict(name=port, id=1, make="Example", model="TV", serial=serial,
               width=width, height=height, x=-1920, y=0, scale=scale, transform=transform,
               refreshRate=60, disabled=False, mirrorOf="none", dpmsStatus=True,
               tvFit=capability, hardwareDetails=dict(backend="drm"))
    return dict(row, **extra)


def sample(**kwargs):
    row = panel(**kwargs)
    return observe([row], row["name"])


class Profiles(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=Path.home())
        self.addCleanup(self.temp.cleanup)
        self.store = TVProfiles(self.temp.name)

    def save(self, box=BOX, **kwargs):
        before = sample(**kwargs)
        live = sample(active=box, **kwargs)
        self.assertIsNotNone(before)
        self.assertTrue(self.store.keep(before, live, dict(before.descriptor, rect=box), confirmed=True))
        return before

    def recall(self, current, **kwargs):
        return self.store.restore(self.store.offer(current), current, **kwargs)

    def test_manual_start_scales_inward_without_changing_exact_recall(self):
        original = self.save()
        other = sample(port="HDMI-A-2", width=1280, height=720)
        self.assertEqual(self.store.starting_edges(other), dict(x=54, y=27, width=1146, height=599))
        self.assertEqual(self.store.starting_edges(sample(refreshRate=59.94)), BOX)
        self.assertIsNone(self.store.offer(other))
        self.assertIsNone(self.store.starting_edges(original))
        self.assertIsNone(self.store.starting_edges(sample(refreshRate=50, active=BOX)))
        for change in (dict(width=1280), dict(transform=2), dict(serial="another")):
            self.assertIsNone(self.store.starting_edges(sample(**change)))
        self.save(serial="")
        self.assertIsNone(self.store.starting_edges(sample(serial="", refreshRate=50)))
        rows = [panel(refreshRate=50), panel("DP-1", id=2)]
        self.assertIsNone(self.store.starting_edges(observe(rows, PORT)))

    def test_manual_start_requires_consensus_and_safe_rounding(self):
        self.save()
        self.save(refreshRate=50)
        target = sample(refreshRate=75)
        self.assertEqual(self.store.starting_edges(target), BOX)
        self.save(dict(BOX, x=81), refreshRate=50)
        self.assertIsNone(self.store.starting_edges(target))
        self.assertEqual(self.recall(sample())["rect"], BOX)
        self.save(dict(x=300, y=30, width=960, height=540), transform=2)
        self.assertIsNone(self.store.starting_edges(sample(transform=2, scale=1.4, refreshRate=50)))

    def test_manual_start_rotated_and_bounded(self):
        portrait = dict(x=40, y=80, width=900, height=1720)
        for rate in range(50, 66):
            self.save(portrait, transform=1, refreshRate=rate)
        target = sample(transform=1, width=1280, height=720)
        self.assertEqual(self.store.starting_edges(target), dict(x=27, y=54, width=599, height=1146))
        self.save(portrait, transform=1, refreshRate=66)
        self.assertIsNone(self.store.starting_edges(target))

    def test_manual_start_corrupt_exact_source_or_excess_files(self):
        self.save()
        target = sample(refreshRate=75)
        path, = self.store.folder.iterdir()
        data = json.loads(path.read_bytes())
        exact = self.store._path(target.descriptor)
        exact.write_bytes(b"{")
        exact.chmod(0o600)
        self.assertIsNone(self.store.starting_edges(target))
        exact.unlink()
        for change in (dict(version=True), dict(key="wrong"), dict(mode=dict(data["mode"], rate=55.0)),
                       dict(logical=dict(width=1920, height=2000)), dict(rect=dict(BOX, x=-1))):
            path.write_text(json.dumps(data | change))
            self.assertIsNone(self.store.starting_edges(target))
        path.write_text(json.dumps(data))
        path.chmod(0o644)
        self.assertIsNone(self.store.starting_edges(target))
        path.chmod(0o600)
        self.assertEqual(self.store.starting_edges(target), BOX)
        for i in range(128):
            (path.parent / str(i)).touch()
        self.assertIsNone(self.store.starting_edges(target))
        self.assertEqual(self.recall(sample())["rect"], BOX)

    def test_only_explicit_live_keep(self):
        preview = sample()
        live = sample(active=BOX)
        msg = dict(preview.descriptor, rect=BOX)
        self.assertEqual(check_fit(BOX, msg), DEST)
        for flag in (False, None, 1, "Keep"):
            self.assertFalse(self.store.keep(preview, live, msg, confirmed=flag))
        for stale in (preview, None, sample(active=BOX, generation="plug_2"),
                      sample(active=BOX, x=1), sample(active=dict(BOX, x=81))):
            self.assertFalse(self.store.keep(preview, stale, msg, confirmed=True))
        for change in (dict(token="old"), dict(version=True), dict(port="DP-3"),
                       dict(rect=dict(BOX, x=80.0)), dict(mode=dict(msg["mode"], transform=False)),
                       dict(extra="serial"), dict(logical=msg["physical"] | {"height":900})):
            self.assertFalse(self.store.keep(preview, live, msg | change, confirmed=True))
        self.assertFalse(self.store.folder.exists())

    def test_follows_tv_and_rechecks_generation(self):
        original = self.save()
        old = self.store.offer(original)
        tv = panel(port="HDMI-A-2", generation="new-2", id=7, x=0)
        others = [panel("DP-1", serial="", id=2), panel("DP-2", serial="", id=3)]
        rows = others + [tv]
        self.assertFalse(Layout(rows).key)  # Whole-desk recall cannot resolve this desk.
        current = observe(rows, tv["name"])
        self.assertIsNone(self.store.restore(old, current))
        self.assertIsNone(self.store.restore(old, None))
        again = sample(generation="new-1")
        self.assertEqual(again.descriptor["token"], original.descriptor["token"])
        self.assertIsNone(self.store.restore(old, again))
        self.assertEqual(self.recall(current), dict(current.descriptor, generation="new-2", rect=BOX))
        self.assertEqual(current.descriptor["token"], Layout(rows).token)
        self.assertIsNone(self.recall(sample(serial="replacement")))
        self.assertIsNone(self.recall(sample(model="another TV")))

    def test_intervening_preview_or_saved_change_cancels_offer(self):
        before = self.save()
        pending = self.store.offer(before)
        self.assertIsNone(self.store.restore(pending, sample(active=dict(BOX,x=81))))
        self.save(dict(BOX,x=82))
        self.assertIsNone(self.store.restore(pending, before))
        self.assertEqual(self.recall(before)["rect"]["x"], 82)

    def test_half_extent_boundary(self):
        half = dict(x=300,y=30,width=960,height=540)
        before = self.save(half)
        self.assertEqual(self.recall(before)["rect"], half)
        # Inward rounding onto an odd logical grid cannot preserve half the width.
        self.assertIsNone(self.recall(sample(scale=1.4)))

    def test_weak_needs_confirmation_each_time(self):
        for serial in ("", "unknown", "00000000", "12345678"):
            weak = self.save(serial=serial)
            self.assertTrue(self.store.offer(weak).requires_confirmation)
            self.assertIsNone(self.recall(weak))
            self.assertIsNone(self.recall(weak, confirmed=1))
            self.assertEqual(self.recall(weak, confirmed=True)["rect"], BOX)
            self.assertIsNone(self.recall(weak))
            for change in (dict(port="HDMI-A-3"), dict(model="TV2"), dict(make="New")):
                self.assertIsNone(self.recall(sample(serial=serial, **change), confirmed=True))

    def test_ambiguous_hidden_mirrored_missing(self):
        self.save()
        other = panel("DP-2", serial="other", id=2)
        for rows in ([], None, [{}], [other], [panel(), panel("DP-2", id=2)],
                     [panel(serial=""), panel("DP-2", serial="", id=2)],
                     [panel(), dict(other, mirrorOf="1")], [panel(mirrorOf="2"), other],
                     [panel(), dict(other, id=1)], [panel(), panel()]):
            self.assertIsNone(observe(rows, PORT))
        for change in (dict(hidden=True), dict(disabled=True), dict(dpmsStatus=False),
                       dict(serial="", model=""), dict(transform=8), dict(tvFit=None),
                       dict(hardwareDetails=dict(backend="wayland")), dict(port="eDP-1")):
            self.assertIsNone(sample(**change))

    def test_bad_capability_or_readback(self):
        for bad in (dict(version=2), dict(version=True), dict(available=1), dict(available=False),
                    dict(generation=3), dict(generation=""), dict(generation="bad'"),
                    dict(generation="X"*65), dict(physical=dict(width=1080,height=1920)),
                    dict(logical=dict(width=100,height=900)), dict(destination=BOX),
                    dict(rect=dict(BOX,width=959)), dict(rect=dict(BOX,height=539)),
                    dict(rect=dict(BOX,x=-1)), dict(rect=dict(BOX,y=300)),
                    dict(rect=dict(BOX,y=True))):
            row = panel(active=BOX)
            row["tvFit"].update(bad)
            self.assertIsNone(observe([row], PORT), bad)

    def test_fractional_zoom_inward_and_no_drift(self):
        box = dict(x=37, y=19, width=793, height=448)
        settings = dict(width=1366, height=768)
        original = self.save(box, scale=1.5, **settings)
        for zoom in (1, 1.25, 1.75, 2, 1.5):
            out = self.recall(sample(scale=zoom, **settings))
            for pos, size in (("x","width"), ("y","height")):
                old = original.descriptor["logical"][size]
                new = out["logical"][size]
                near = out["rect"][pos]
                far = near + out["rect"][size]
                self.assertLessEqual(0, near*old-box[pos]*new)
                self.assertLess(near*old-box[pos]*new, old)
                self.assertLessEqual(0, (box[pos]+box[size])*new-far*old)
                self.assertLess((box[pos]+box[size])*new-far*old, old)
        self.assertEqual(out["rect"], box)

    def test_signal_orientation_and_reset(self):
        a = self.save()
        for change in (dict(refreshRate=59.94), dict(width=1280), dict(transform=2), dict(transform=1)):
            self.assertIsNone(self.recall(sample(**change)))
        b = self.save(dict(x=40,y=80,width=900,height=1720), transform=1)
        c = self.save(serial="second")
        old = self.store.offer(a)
        self.assertIsNone(self.store.reset(a, c))
        self.assertEqual(self.store.reset(a,a), dict(a.descriptor, generation=a.generation, rect=None))
        self.assertIsNone(self.store.restore(old,a))
        self.assertIsNotNone(self.recall(b))
        self.save()
        self.assertTrue(self.store.forget(a,a,all_modes=True))
        self.assertIsNone(self.recall(a))
        self.assertIsNone(self.recall(b))
        self.assertIsNotNone(self.recall(c))

    def test_private_atomic_no_raw_identity(self):
        current = self.save()
        directory = self.store.folder
        path, = directory.iterdir()
        self.assertEqual(directory.stat().st_mode & 0o777, 0o700)
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        data = path.read_text()
        for value in ("unit-PRIVATE", PORT, "plug_1", current.descriptor["token"], "Example"):
            self.assertNotIn(value, data + path.name)
        with patch("hardware.lib.tv_profiles.os.replace", side_effect=OSError("storage unavailable")):
            with self.assertRaises(OSError):
                self.save(dict(BOX,x=81))
        self.assertEqual(list(directory.iterdir()), [path])
        self.assertEqual(path.read_text(), data)
        self.assertEqual(self.recall(current)["rect"], BOX)

    def test_bad_state_is_ignored(self):
        current = self.save()
        path, = self.store.folder.iterdir()
        good = json.loads(path.read_bytes())
        for bad in (dict(version=True), dict(key="other"), dict(rect=dict(BOX,x=False)),
                    dict(rect=dict(BOX,width=959)), dict(logical={}), dict(extra=1)):
            path.write_text(json.dumps(good | bad))
            self.assertIsNone(self.recall(current))
        for raw in (b"{", b" "*4097, b"\xff", b"[]", b'{"key":1,"key":2}'):
            path.write_bytes(raw)
            self.assertIsNone(self.recall(current))
        path.write_text(json.dumps(good))
        path.chmod(0o644)
        self.assertIsNone(self.recall(current))
        backup = path.rename(path.with_suffix(".bak"))
        backup.chmod(0o600)
        path.symlink_to(backup)
        self.assertIsNone(self.recall(current))


if __name__ == "__main__":
    assert "HYPRBRO_TEST_SANDBOX" in os.environ
    unittest.main()
