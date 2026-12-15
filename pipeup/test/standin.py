"""A disposable session for Pipe Up's caller-side tests: a private HOME and runtime dir, a dummy Wayland socket, and a
stub directory first on PATH whose `qs` is the stand-in dialog (standin_qs.py) and whose `secret-tool` records how it
was called. Nothing here opens a window or touches the real session."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import contextlib
import hashlib
import json
import os
from pathlib import Path
import socket
import stat
import subprocess
import sys
import tempfile
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
STANDIN = HERE / "standin_qs.py"


class Session:
    def __init__(self):
        self._temp = tempfile.TemporaryDirectory(prefix="pipeup-test-")
        self.root = Path(self._temp.name)
        self._outside = tempfile.TemporaryDirectory(prefix="pipeup-test-input-")
        self.outside = Path(self._outside.name)     # what the "person" types lives here, outside the session
        self.home = self.root / "home"
        self.runtime = self.root / "run"
        self.stubs = self.root / "stubs"
        for path in (self.home, self.stubs):
            path.mkdir(parents=True)
        self.runtime.mkdir(mode=0o700)
        self.display = socket.socket(socket.AF_UNIX)
        self.display.bind(str(self.runtime / "wayland-test"))
        self.record = self.outside / "record.json"
        self.plan_file = self.outside / "plan.json"
        self.secret_tool_record = self.outside / "secret-tool.json"
        self._stub("qs", f'exec {sys.executable} -I {STANDIN} "$@"\n')
        self._stub("secret-tool", f'exec {sys.executable} -I {HERE / "standin_secret_tool.py"} "$@"\n')
        self._stub("systemctl", "exit 0\n")
        self.env = {
            "HOME": str(self.home), "PATH": f"{self.stubs}:/usr/bin:/bin", "LANG": "C.UTF-8",
            "XDG_CONFIG_HOME": str(self.home / ".config"), "XDG_DATA_HOME": str(self.home / ".local/share"),
            "XDG_STATE_HOME": str(self.home / ".local/state"), "XDG_CACHE_HOME": str(self.home / ".cache"),
            "XDG_RUNTIME_DIR": str(self.runtime), "WAYLAND_DISPLAY": "wayland-test",
            "STANDIN_PLAN": str(self.plan_file), "STANDIN_SECRET_TOOL_RECORD": str(self.secret_tool_record),
            "HYPRBRO_NO_LIVE": "1",
        }
        self.children = []

    def _stub(self, name, body):
        path = self.stubs / name
        path.write_text("#!/bin/sh\n" + body)
        path.chmod(stat.S_IRWXU)

    def plan(self, mode, answer=None):
        plan = {"mode": mode, "record": str(self.record)}
        if answer is not None:
            answer_file = self.outside / "answer.txt"
            answer_file.write_text(answer)
            plan["answer_file"] = str(answer_file)
        self.plan_file.write_text(json.dumps(plan))
        with contextlib.suppress(FileNotFoundError):
            self.record.unlink()

    def recorded(self):
        return json.loads(self.record.read_text()) if self.record.exists() else None

    @contextlib.contextmanager
    def active(self):
        """Patch the process environment to the session and record every child process this process starts."""
        real_init = subprocess.Popen.__init__
        children = self.children

        def spy(popen, args, *rest, **kwargs):
            argv = [args] if isinstance(args, (str, bytes)) else list(args)
            children.append({"argv": [os.fsdecode(a) for a in argv],
                             "env": dict(kwargs.get("env") if kwargs.get("env") is not None else os.environ)})
            return real_init(popen, args, *rest, **kwargs)

        with patch.dict(os.environ, self.env, clear=True), patch.object(subprocess.Popen, "__init__", spy):
            yield self

    def leftovers(self):
        return sorted(p.name for p in self.runtime.iterdir() if p.name.startswith("pipeup-"))

    def files_containing(self, needle):
        needle = needle.encode()
        hits = []
        for path in self.root.rglob("*"):
            if path.is_file() and not path.is_symlink():
                try:
                    if needle in path.read_bytes():
                        hits.append(str(path))
                except OSError:
                    pass
        return hits

    def close(self):
        self.display.close()
        self._temp.cleanup()
        self._outside.cleanup()


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()
