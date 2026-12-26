#!/usr/bin/env python3
"""Verify that report routes, names, help, sentences, and labels follow one catalog entry."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "lingo/lib"))
from lingo import catalog, complete


def main():
    cat = catalog.load()
    item = cat.handlers["misses"]
    canonical = item["path"].split()
    public = [name.split() for name in item["aliases"]]
    legacy = [name.split() for name in item["legacy_aliases"]]
    for path in [canonical, *public, *legacy]:
        assert cat.command(" ".join(path)) is item
    for n, word in enumerate(canonical):
        assert word in {value for value, _, _ in complete.candidates(cat, canonical[:n], word[:1])}
    for alias in public:
        assert alias[0] in {value for value, _, _ in complete.candidates(cat, [], alias[0])}
    for alias in legacy:
        assert alias[-1] not in {value for value, _, _ in complete.candidates(cat, alias[:-1], alias[-1])}

    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp)
        state = home / "state" / "hyprbro" / "lingo"
        state.mkdir(parents=True)
        env = {"HOME": tmp, "PATH": os.environ.get("PATH", "/usr/bin"), "NO_COLOR": "1",
               "LANG": "C.UTF-8", "HYPRBRO_ROOT": str(ROOT), "HYPRBRO_NO_LIVE": "1"}
        for field in ("DATA", "CONFIG", "CACHE", "STATE", "RUNTIME"):
            directory = home / field.lower()
            directory.mkdir(exist_ok=True)
            suffix = "DIR" if field == "RUNTIME" else "HOME"
            env[f"XDG_{field}_{suffix}"] = str(directory)

        def bro(words):
            return subprocess.run([str(ROOT / "bin/bro"), *words], env=env, text=True,
                                  capture_output=True, check=True, timeout=120)

        def said(result):
            """The report without readers that ran out of time: a busy computer logs those (rescue_providers.py tests it)."""
            lines = [line for line in result.stdout.splitlines() if not line.endswith("· TimeoutError")]
            return lines[:-1] if lines[-1:] == ["Recovery errors"] else lines

        for words in (canonical, *public, *legacy):
            result = bro(words)
            assert said(result) == [item["empty"]], (words, result.stdout)
            assert item["headline"] in bro(["help", *words]).stdout
        for sentence in item["say"]:
            result = bro(sentence.split())
            assert said(result) == [item["empty"]], result.stdout
            assert f"= bro {item['path']}" in result.stderr
        menu = bro(["help"]).stdout
        assert f"  {item['path']}" in menu
        assert all("\n  " + " ".join(words) not in menu for words in public + legacy)
        log = state / "misses.jsonl"
        log.write_text(json.dumps({
            "kind": "command", "typed": "lock scene prisim", "suggested": "set lock prism",
            "time": "2000-01-01T00:00:00+00:00",
        }) + "\n")
        log.chmod(0o600)
        result = bro(canonical)
        assert result.stdout.splitlines()[0] == item["headline"]
        assert "lock scene prisim" in result.stdout and "set lock prism" in result.stdout
    print("Report names, help, completions, and sentences follow the catalog entry.")


if __name__ == "__main__":
    main()
