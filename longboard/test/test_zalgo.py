"""longboard.zalgo: font-safe, legible, deterministic, monotone Zalgo text, and `bro zalgo`.
Run: python3 -I longboard/test/test_zalgo.py   (longboard/test/run.sh runs it with the unit tests)"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import subprocess
import sys
import unittest
from pathlib import Path

LB = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(LB / "lib"))

from longboard import zalgo as Z  # noqa: E402

SAFE = set(Z.SAFE_ABOVE + Z.SAFE_BELOW + Z.SAFE_OVERLAY + Z.SAFE_SIDE)
SAMPLES = ["slide to unlock", "Peace out, bro.", "café — 12:34", "Zalgo", "x", "", "   ", "BrOS ★ 2026",
           "ÅNGSTRÖM", "naïve résumé", "日本語 text", "tab\tand\nnewline"]


def marks_per_letter(s):
    out, cur = [], None
    for c in s:
        if c in Z.ALL_MARKS:
            cur[1].append(c)
        else:
            cur = (c, [])
            out.append(cur)
    return out


class Text(unittest.TestCase):
    def test_round_trip(self):
        for s in SAMPLES:
            for lv in (0, 0.1, "whisper", "light", "medium", "heavy", "max"):
                for st in ("mix", "strike", "stack"):
                    z = Z.zalgo(s, lv, seed=3, style=st)
                    self.assertEqual(Z.strip(z), Z.strip(s), (s, lv, st))

    def test_deterministic_and_seeded(self):
        a = Z.zalgo("slide to unlock", "heavy", seed=7)
        self.assertEqual(a, Z.zalgo("slide to unlock", "heavy", seed=7))
        self.assertNotEqual(a, Z.zalgo("slide to unlock", "heavy", seed=8))
        # stable across processes (no hash randomization, no global RNG)
        out = subprocess.run([sys.executable, "-I", "-c", "import sys; sys.path.insert(0, sys.argv[1]); "
                              "from longboard import zalgo; print(zalgo.zalgo('slide to unlock', 'heavy', seed=7))",
                              str(LB / "lib")], capture_output=True, text=True, env={"PYTHONHASHSEED": "123"}).stdout.strip()
        self.assertEqual(out, a)

    def test_safe_marks_only_by_default(self):
        for s in SAMPLES:
            z = Z.zalgo(s, "max", seed=1)
            self.assertTrue({c for c in z if c in Z.ALL_MARKS} <= SAFE, s)

    def test_only_letters_and_digits_get_marks(self):
        for s in SAMPLES:
            for base, ms in marks_per_letter(Z.zalgo(s, "max", seed=2)):
                if ms:
                    self.assertTrue(Z.markable(base), repr(base))

    def test_legibility_caps(self):
        for s in SAMPLES + ["the quick brown fox jumps over the lazy dog " * 3]:
            for lv in (0.2, 0.5, 0.8, 1.0):
                for st in ("mix", "strike", "stack"):
                    z = Z.zalgo(s, lv, seed=5, style=st)
                    cap = Z.default_cap(lv)
                    letters = [b for b, _m in marks_per_letter(z) if Z.markable(b)]
                    for base, ms in marks_per_letter(z):
                        self.assertLessEqual(len(ms), min(cap, Z.HARD_CAP))
                        self.assertLessEqual(sum(m in Z.WIDE_OVERLAY for m in ms), 1)
                        self.assertLessEqual(sum(m in Z.WIDE_ABOVE for m in ms), Z.MAX_ABOVE)
                    struck = sum(any(m in Z.WIDE_OVERLAY for m in ms) for _b, ms in marks_per_letter(z))
                    self.assertLessEqual(struck, int(Z.OVERLAY_CAP * len(letters) + 1e-9))
        self.assertEqual(Z.zalgo("abc", "max", cap=0), "abc")

    def test_monotone_in_intensity(self):
        """Raising the intensity only adds marks: animating 0 -> 1 never makes marks jump around."""
        for s in ("slide to unlock", "Peace out, bro."):
            for st in ("mix", "strike", "stack"):
                prev = None
                for k in [i / 20 for i in range(21)]:
                    cur = [set(ms) for _b, ms in marks_per_letter(Z.zalgo(s, k, seed=9, style=st, cap=Z.HARD_CAP))]
                    if prev is not None:
                        for a, b in zip(prev, cur):
                            self.assertTrue(a <= b, (s, st, k))
                    prev = cur

    def test_idempotent_on_its_own_output(self):
        z = Z.zalgo("slide to unlock", "heavy", seed=4)
        self.assertEqual(Z.zalgo(z, "heavy", seed=4), z)       # strips first: marks never pile up

    def test_the_house_fonts_draw_every_safe_mark(self):
        try:
            from fontTools.ttLib import TTCollection, TTFont
        except ImportError:
            self.skipTest("fontTools not installed")
        fonts = {"Inter": "/usr/share/fonts/inter/Inter.ttc",
                 "JetBrains Mono": "/usr/share/fonts/TTF/JetBrainsMono-Regular.ttf",
                 "Noto Sans": "/usr/share/fonts/noto/NotoSans-Regular.ttf"}
        checked = 0
        for name, path in fonts.items():
            if not Path(path).is_file():
                continue
            f = TTCollection(path).fonts[0] if path.endswith(".ttc") else TTFont(path, lazy=True)
            cmap = f.getBestCmap()
            missing = [f"U+{ord(c):04X}" for c in sorted(SAFE) if ord(c) not in cmap]
            self.assertEqual(missing, [], f"{name} lacks {missing}: that would draw a tofu box")
            checked += 1
        if not checked:
            self.skipTest("no house fonts installed here")
        # and the wide set really is wide: Noto Sans Mono (the wallpaper captions) covers it
        mono = Path("/usr/share/fonts/noto/NotoSansMono-Regular.ttf")
        if mono.is_file():
            cmap = TTFont(str(mono), lazy=True).getBestCmap()
            self.assertEqual([c for c in Z.ALL_MARKS if ord(c) not in cmap], [])

    def test_wreck_is_opt_in_and_still_strippable(self):
        self.assertLessEqual(Z.stats(Z.zalgo("slide", 1.0, seed=1, marks="wide"))["max_marks"], Z.HARD_CAP)
        w = Z.zalgo("slide", 1.0, seed=1, marks="inter", legible=False)
        self.assertGreater(Z.stats(w)["max_marks"], Z.HARD_CAP)
        self.assertLessEqual(Z.stats(w)["max_marks"], Z.WRECK_CAP)
        self.assertEqual(Z.strip(w), "slide")

    def test_glitch_frames(self):
        fr = Z.glitch_frames("slide", 12, "slide")
        self.assertEqual(fr, Z.glitch_frames("slide", 12, "slide"))
        self.assertEqual(len(set(fr)), 12)
        self.assertEqual(Z.strip(fr[0]), "slide")                # the still frame is the real word
        bases = [Z.strip(f) for f in fr]
        self.assertTrue(any(b != "slide" and len(b) == 5 for b in bases))     # a lookalike frame ("5lide")
        self.assertTrue(any(len(b) == 6 for b in bases))                     # a stutter frame ("sliide")
        ok = {"slide"} | {"slide"[:j] + Z.LOOKALIKE[c] + "slide"[j + 1:] for j, c in enumerate("slide") if c in Z.LOOKALIKE} \
            | {"slide"[:j] + "slide"[j] + "slide"[j:] for j in range(5)}
        self.assertTrue(set(bases) <= ok, set(bases) - ok)      # at most one letter off: still that word, glitching
        inter = set(Z.INTER_ABOVE + Z.INTER_BELOW + Z.SAFE_OVERLAY + Z.SAFE_SIDE)
        self.assertTrue(all({c for c in f if c in Z.ALL_MARKS} <= inter for f in fr))

    def test_inter_draws_its_set(self):
        try:
            from fontTools.ttLib import TTCollection
        except ImportError:
            self.skipTest("fontTools not installed")
        p = Path("/usr/share/fonts/inter/Inter.ttc")
        if not p.is_file():
            self.skipTest("Inter not installed")
        cmap = TTCollection(str(p)).fonts[0].getBestCmap()
        self.assertEqual([f"U+{ord(c):04X}" for c in Z.INTER_ABOVE + Z.INTER_BELOW if ord(c) not in cmap], [])

    def test_cli(self):
        bro = LB / "bin" / "bro-zalgo"
        r = subprocess.run([str(bro), "--level", "medium", "--style", "strike", "slide to unlock"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(Z.strip(r.stdout.strip()), "slide to unlock")
        self.assertNotEqual(r.stdout.strip(), "slide to unlock")
        r = subprocess.run([str(bro), "--strip"], input=r.stdout, capture_output=True, text=True)
        self.assertEqual(r.stdout.strip(), "slide to unlock")
        r = subprocess.run([str(bro), "--level", "nope", "x"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)


if __name__ == "__main__":
    unittest.main(verbosity=1)
