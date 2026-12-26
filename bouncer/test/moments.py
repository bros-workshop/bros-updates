# SPDX-License-Identifier: MIT
"""The moments Studio shows on the lock screen belong to its preview. moments.c holds the real locker to that."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import os
import subprocess
import sys
import tempfile
from pathlib import Path


def main():
    program, bouncer = (os.path.abspath(p) for p in sys.argv[1:])
    with tempfile.TemporaryDirectory(prefix="moments-", dir=os.environ["HYPRBRO_TEST_RUNTIME"]) as tmp:
        root = Path(tmp)
        (root / ".config/hyprbro").mkdir(parents=True)
        (root / "tally").touch()
        env = {"PATH": os.environ["PATH"], "HOME": tmp, "HYPRBRO_STATE": str(root / "state"), "BOUNCER_RUNTIME_DIR": str(root / "run"),
               "BOUNCER_CONFIG": "/dev/null", "HYPRBRO_DECK": "/nonexistent"}
        done = subprocess.run([program], env=env | {"BOUNCER_TEST_ALLOW": "1", "BOUNCER_TEST_TALLY": str(root / "tally")},
                              capture_output=True, text=True, timeout=120)
        print(done.stdout, end="")
        assert done.returncode == 0 and done.stdout.count("PASS") == 3, done.stderr[-2000:]

        # From a terminal a moment is a picture and nothing else.
        def preview(*args):
            return subprocess.run([bouncer, "preview", *args], env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)
        for args in (("--moment", "password.lock=off"), ("--moment", "password.lock=off", "--follow"),
                     ("--moment", "background=monolith", "--shot", str(root / "no.png")), ("--moment", "password.lock", "--shot", str(root / "no.png"))):
            run = preview(*args)
            assert run.returncode == 64 and "--moment" in run.stderr, (args, run)
        assert not (root / "no.png").exists()
        shots = []
        for moment in ("password.lock=on", "password.lock=off", "home-base.connected=a-network"):
            shot = root / "shot.png"
            run = preview("--size", "480x270", "--moment", moment, "--shot", str(shot))
            assert run.returncode == 0, run
            shots.append(shot.read_bytes())
            shot.unlink()
        assert shots[0] != shots[1] == shots[2], "the slider and the password field have to look different"
        print("PASS a moment on the command line is only a picture")


main()
