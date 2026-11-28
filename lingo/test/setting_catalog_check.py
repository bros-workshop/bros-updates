"""Check picker choices and native current-value readback in an isolated home."""
import os
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def main():
    with tempfile.TemporaryDirectory(prefix="bro-setting-catalog-") as directory:
        home = Path(directory)
        env = {"HOME": str(home), "PATH": "/usr/bin:/bin", "HYPRBRO_NO_LIVE": "1",
               "HYPRBRO_NO_STATE_WRITE": "1", "LC_ALL": "C.UTF-8"}

        def bro(*argv):
            return subprocess.run([ROOT / "bin/bro", *argv], cwd=ROOT, env=env,
                                  capture_output=True, text=True, check=True, timeout=12).stdout

        assert "none  ·  current" in bro("set", "lock", "slide")
        assert "off  ·  current" in bro("set", "sound", "pack")
        assert bro("get", "power", "keep").strip() == "[]"
        assert bro("get", "power", "thermal").strip() == "false"
        old = bro("get", "saver", "ac.idle").strip()
        bro("set", "saver", "ac.idle", "300.5")
        assert bro("get", "saver", "ac.idle").strip() == "300.5"
        bro("reset", "saver", "ac.idle")
        assert bro("get", "saver", "ac.idle").strip() == old
        bro("set", "arcade", "volume", "3")
        bro("reset", "arcade", "volume")
        assert bro("get", "arcade", "volume").strip() == "2"
        if os.access(ROOT / "bouncer/build/bouncer", os.X_OK):
            bro("deck", "ride", "golden-era", "--no-hooks")
            bro("set", "lock", "zalgo")
            assert "zalgo  ·  current" in bro("set", "lock", "slide")
            assert bro("lock", "get", "slide_effect").strip() == "zalgo"
        else:
            print("Native Bouncer readback skipped because the checkout has no built binary.")
        print("Settings report current lock, sound, and power values.")


if __name__ == "__main__":
    main()
