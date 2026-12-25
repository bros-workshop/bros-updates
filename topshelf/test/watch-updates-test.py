"""The saved update badge follows its two files, and the watcher sleeps between changes."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
import os
from pathlib import Path
import re
import select
import shutil
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parents[1]


def main():
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        state, config, tools = root / "state", root / "config", root / "bin"
        for folder in (state, config, tools):
            folder.mkdir()
        bro = tools / "bro"
        bro.write_text('#!/bin/sh\ncase "$1" in backpack) exit;; esac\nexec cat "$HYPRBRO_STATE/updates/status.json"\n')
        bro.chmod(0o755)
        child = subprocess.Popen([sys.executable, "-I", str(HERE / "plugin/bin/watch-updates.py"), str(state), str(config)],
                                 stdout=subprocess.PIPE, env=dict(os.environ, PATH=f"{tools}:/usr/bin"))

        def line(limit=3.0):
            ready = select.select([child.stdout], [], [], limit)[0]
            return json.loads(child.stdout.readline()) if ready else None

        def save(folder, tag):
            folder.mkdir(exist_ok=True)
            new = folder / "status.json.new"
            new.write_text(json.dumps(dict(available=True, channel="stable", tag=tag, summary="s")))
            new.replace(folder / "status.json")

        def switches():
            return int(re.search(r"\nvoluntary_ctxt_switches:\s+(\d+)",
                                 Path(f"/proc/{child.pid}/status").read_text())[1])

        try:
            assert line() == {}, "no saved check, no badge"
            save(state / "updates", "v1")
            assert line()["tag"] == "v1", "the folder was made after the start"
            save(state / "updates", "v2")
            assert line()["tag"] == "v2"
            (state / "updates").rename(state / "old")
            save(state / "updates", "v3")
            assert line()["tag"] == "v3", "the whole folder was replaced"
            shutil.rmtree(state / "updates")
            assert line() == {}, "the folder is gone"
            save(state / "updates", "v4")
            assert line()["tag"] == "v4"
            time.sleep(.3)
            before = switches()
            for number in range(20):
                (state / "roam.json").write_text(str(number))
                time.sleep(.02)
            time.sleep(1)
            assert switches() == before, "other saved state must not wake the watcher"
        finally:
            child.kill()
            child.wait()
    print("ok   update badge follows its files and sleeps otherwise")


if __name__ == "__main__":
    main()
