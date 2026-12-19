"""Settings Studio saves for every deck are saved for every deck by the spoken `bro set`, too (isolated home)."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
STUBS = ("hyprctl", "systemctl", "loginctl", "pkexec", "pacman", "reboot", "poweroff", "shutdown", "notify-send", "sudo")


def main():
    with tempfile.TemporaryDirectory(prefix="bro-scope-") as directory:
        home = Path(directory)
        stubs = home / "stubs"
        stubs.mkdir()
        for name in STUBS:
            (stubs / name).write_text(f'#!/bin/sh\necho "{name} $*" >>"{home}/stub.log"\nexit {1 if name == "sudo" else 0}\n')
            (stubs / name).chmod(0o755)
        env = {"HOME": str(home), "XDG_CONFIG_HOME": str(home / ".config"), "XDG_STATE_HOME": str(home / ".local/state"),
               "XDG_CACHE_HOME": str(home / ".cache"), "XDG_DATA_HOME": str(home / ".local/share"),
               "PATH": f"{stubs}:/usr/bin:/bin", "HYPRBRO_NO_LIVE": "1", "LC_ALL": "C.UTF-8"}
        overrides_path = home / ".config/hyprbro/deck-overrides.json"

        def run(*argv):
            return subprocess.run([ROOT / "bin/bro", *argv], cwd=ROOT, env=env, capture_output=True, text=True, timeout=60)

        def bro(*argv):
            result = run(*argv)
            assert result.returncode == 0, (argv, result.stdout, result.stderr)
            return result

        def overrides():
            return json.loads(overrides_path.read_text()) if overrides_path.exists() else {"all": {}, "decks": {}}

        def write_overrides(data):
            overrides_path.parent.mkdir(parents=True, exist_ok=True)
            overrides_path.write_text(json.dumps(data))

        def anywhere(key):
            """Every layer that holds a dotted key."""
            def has(layer):
                for part in key.split("."):
                    if not isinstance(layer, dict) or part not in layer:
                        return False
                    layer = layer[part]
                return True
            data = overrides()
            return ([name for name, layer in data["decks"].items() if has(layer)] + (["all"] if has(data["all"]) else []))

        def value(layer, key):
            for part in key.split("."):
                layer = layer[part]
            return layer

        def own(deck, key):
            return value(json.loads(bro("deck", "show", deck, "--raw").stdout), key)

        def reset_world():
            overrides_path.unlink(missing_ok=True)
            bro("deck", "ride", "golden-era", "--no-hooks")

        reset_world()
        # T1 a sentence saves for every deck; the value holds on another deck.
        bro("set", "cursor", "lean", "10")
        bro("deck", "ride", "hellfire", "--no-hooks")
        assert bro("get", "cursor", "lean").stdout.strip() == "10"
        assert anywhere("cursor.lean") == ["all"] and value(overrides()["all"], "cursor.lean") == 10, overrides()

        # T2 Studio's own command, then the reset sentence clears it.
        bro("deck", "set", "cursor.lean", "40", "--all")
        assert bro("get", "cursor", "lean").stdout.strip() == "40"
        bro("reset", "cursor", "lean")
        assert anywhere("cursor.lean") == [], overrides()
        assert bro("get", "cursor", "lean").stdout.strip() == str(own("hellfire", "cursor.lean"))

        # T3 the same for a fit key.
        reset_world()
        bro("set", "style", "font", "ui", "Inter 12")
        bro("deck", "ride", "hellfire", "--no-hooks")
        assert bro("get", "style", "font", "ui").stdout.strip() == "Inter 12", run("get", "style", "font", "ui")
        assert anywhere("fit.font_ui") == ["all"], overrides()
        bro("reset", "style", "font", "ui")
        assert anywhere("fit.font_ui") == [], overrides()

        # T4 a per-deck value left by the old behavior is never deleted, and the person is told it wins.
        reset_world()
        write_overrides({"version": 1, "all": {}, "decks": {"golden-era": {"cursor": {"lean": 10}}}})
        before = bro("get", "cursor", "lean")
        assert before.stdout.strip() == "10" and "only" in before.stderr, before
        saved = bro("set", "cursor", "lean", "40")
        assert "note:" in saved.stdout and "keeps its own cursor lean (10)" in saved.stdout, saved.stdout
        assert sorted(anywhere("cursor.lean")) == ["all", "golden-era"], overrides()
        after = bro("get", "cursor", "lean")
        assert after.stdout.strip() == "10" and "hidden" in after.stderr and "40" in after.stderr, after
        bro("deck", "ride", "hellfire", "--no-hooks")
        assert bro("get", "cursor", "lean").stdout.strip() == "40"
        bro("deck", "ride", "golden-era", "--no-hooks")
        cleared = bro("reset", "cursor", "lean")
        assert "note:" in cleared.stdout and anywhere("cursor.lean") == ["golden-era"], overrides()

        # T5 the per-deck route still saves for one deck only.
        reset_world()
        bro("deck", "set", "--deck", "hellfire", "cursor.lean", "5")
        assert anywhere("cursor.lean") == ["hellfire"], overrides()

        # T6 the static check names a key Studio saves for every deck that the schema calls a deck key.
        sys.path.insert(0, str(ROOT / "lingo/lib"))
        from lingo import setting_catalog, verify
        probs = verify.Problems()
        verify.check_scope(probs)
        assert not probs, list(probs)
        page = {"store": {"set": ["bro", "deck", "set", "{key}", "{json}", "--all"]},
                "sections": [{"options": [{"key": "window.opacity_active", "type": "slider"}]}]}
        probs = verify.Problems()
        verify.check_scope(probs, pages=[(ROOT / "x/customize/p.json", page)])
        assert any("does not declare it person-scoped" in line for line in probs), list(probs)
        index = json.loads(json.dumps(setting_catalog.load()))
        index["areas"]["cursor"]["keys"]["lean"]["actions"]["set"] = ["deck", "set", "cursor.lean", "{value}"]
        probs = verify.Problems()
        verify.check_scope(probs, index=index)
        assert any("saves it for one deck" in line for line in probs), list(probs)
        probs = verify.Problems()
        verify.check_scope(probs, phrases=[{"src": "x/lingo.toml", "say": ["use candy icons"],
                                             "run": "deck set fit.icon_style candy"}])
        assert any("add --all" in line for line in probs), list(probs)

        # T8 a deck's own copy of an every-deck setting is cleared by a sentence, which the note teaches.
        reset_world()
        write_overrides({"version": 1, "all": {"cursor": {"lean": 40}}, "decks": {"golden-era": {"cursor": {"lean": 10}}}})
        note = bro("set", "cursor", "lean", "40").stdout
        assert ("  note: Golden Era keeps its own cursor lean (10), which wins while you ride it. "
                "To give it yours: bro let golden era follow my cursor lean") in note, note
        line = next(text for text in note.splitlines() if "note:" in text)
        assert "cursor.lean" not in line and "--deck" not in line and "unset" not in line, line
        assert bro("get", "cursor", "lean").stdout.strip() == "10"
        bro("let", "golden", "era", "follow", "my", "cursor", "lean")
        assert anywhere("cursor.lean") == ["all"] and value(overrides()["all"], "cursor.lean") == 40, overrides()
        assert bro("get", "cursor", "lean").stdout.strip() == "40"
        # run again: a plain message, exit 1 (LongBoard's code for "nothing to unset"), nothing changed
        again = run("let", "golden", "era", "follow", "my", "cursor", "lean")
        assert again.returncode == 1 and "Golden Era already follows your cursor lean" in again.stderr, again
        assert "cursor.lean" not in again.stderr.splitlines()[0] and anywhere("cursor.lean") == ["all"], (again, overrides())
        # alternative wordings, deck spellings, the or to, and the key words alone
        for words in ("let golden era use my cursor lean", "give golden era my cursor lean", "golden era follows my cursor lean",
                      "let golden-era follow the cursor lean", "let goldenera follow to my lean", "give golden era the cursor lean"):
            write_overrides({"version": 1, "all": {"cursor": {"lean": 40}}, "decks": {"golden-era": {"cursor": {"lean": 10}}}})
            bro(*words.split())
            assert anywhere("cursor.lean") == ["all"], (words, overrides())
        # a fit key, by its area and key words, an alias and the key words alone
        for words in ("give golden era my style font ui", "let golden era follow my font ui", "let golden era follow my fit font ui"):
            write_overrides({"version": 1, "all": {"fit": {"font_ui": "Inter 12"}}, "decks": {"golden-era": {"fit": {"font_ui": "Mono 9"}}}})
            bro(*words.split())
            assert anywhere("fit.font_ui") == ["all"], (words, overrides())
        # only the person's own settings: a deck key stays out of this sentence, and nothing is removed
        write_overrides({"version": 1, "all": {}, "decks": {"golden-era": {"window": {"rounding": 12}}}})
        stored = overrides_path.read_bytes()
        refused = run("let", "golden", "era", "follow", "my", "window", "rounding")
        assert refused.returncode != 0 and overrides_path.read_bytes() == stored, refused
        assert "unset" not in refused.stderr and "rounding" not in refused.stdout, refused
        from lingo import grammar, values
        assert grammar.resolve("let golden era follow my window rounding")[1] == "none"
        found, _ = grammar.resolve("let golden era follow my cursor lean")
        assert [" ".join(m.argv) for m in found] == ["deck unset --deck golden-era cursor.lean"], found
        assert {key for key, _ in values.person_settings()} >= {"cursor.lean", "fit.font_ui", "fit.icons"}

        # T9 `deck set --all KEY VALUE` and `deck set KEY VALUE --all` are one move and show as one; without the
        # flag it saves for one deck, so it must not show as the every-deck setting.
        for words in (("set", "fit.icon_style", "glass"), ("set", "cursor.displaylink_cap", "false"), ("unset", "fit.colors")):
            before, after = (setting_catalog.shortest(("deck", words[0], *form))
                             for form in (("--all", *words[1:]), (*words[1:], "--all")))
            assert before and before == after, (words, before, after)
            assert setting_catalog.shortest(("deck", *words)) != after, words

        # T10 with "keep my wallpaper on every deck", the wallpaper and bar color sentences save there too.
        reset_world()
        bro("wallpaper", "follow-deck", "off")
        bro("make", "wallpapers", "infinite")
        bro("make", "the", "bar", "match", "the", "deck")
        assert anywhere("wallpapers.mode") == ["all"] and anywhere("noctalia.palette") == ["all"], overrides()

        # T7 regenerating the catalog and running the check never touch a person's overrides.
        write_overrides({"version": 1, "all": {"cursor": {"lean": 3}}, "decks": {"golden-era": {"cursor": {"lean": 10}}}})
        stored = overrides_path.read_bytes()
        bro("lingo", "check")
        subprocess.run([sys.executable, "-B", ROOT / "lingo/tools/compile-settings.py", "--check"], cwd=ROOT, env=env,
                       capture_output=True, text=True, timeout=120)
        assert overrides_path.read_bytes() == stored
        assert not (home / "stub.log").exists(), (home / "stub.log").read_text()
        print("Studio and spoken settings agree on which keys are yours on every deck.")


if __name__ == "__main__":
    main()
