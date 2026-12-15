#!/usr/bin/python3 -I
# testguard: not-an-entry-point (a probe that t_testguard.py runs through the jail)
"""Prove the private home, neighboring scratch and one explicit output grant."""
import errno
import os
from pathlib import Path
import pwd
import sys

sandbox = Path(os.environ["HYPRBRO_TEST_SANDBOX"])
home = Path(pwd.getpwuid(os.getuid()).pw_dir)
neighbor, output = map(Path, sys.argv[1:])
# Never attempt the planted write unless the private home actually covers the passwd path.
if not home.samefile(sandbox / "home"):
    sys.exit("the passwd home was not replaced")
escape = sandbox / "escape-link"
escape.symlink_to(neighbor)
for path in (home, neighbor, escape):
    try:
        with (path / ("planted-" + sandbox.name)).open("x"):
            pass
    except OSError as error:
        if error.errno != errno.EROFS:
            raise
    else:
        sys.exit("expected a read-only directory at " + str(path))
(Path(os.environ["HOME"]) / "writable").touch()
# A build in the checkout should succeed and disappear with this jail.
(Path(__file__).parent / sandbox.name).touch()
(output / "result").write_text(sandbox.name)
