#!/usr/bin/env python3
"""A stand-in for `secret-tool` in tests: records its argv and environment, and only a digest of what arrived on
stdin (the keyring path is the one place the token is meant to go)."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import hashlib
import json
import os
from pathlib import Path
import sys

data = sys.stdin.read() if sys.argv[1:2] == ["store"] else ""
Path(os.environ["STANDIN_SECRET_TOOL_RECORD"]).write_text(json.dumps({
    "argv": sys.argv, "env": dict(os.environ), "stdin_sha256": hashlib.sha256(data.encode()).hexdigest(),
}))
