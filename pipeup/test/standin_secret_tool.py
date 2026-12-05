#!/usr/bin/env python3
"""A stand-in for `secret-tool` in tests: records its argv and environment, and only a digest of what arrived on
stdin (the keyring path is the one place the token is meant to go)."""
import hashlib
import json
import os
from pathlib import Path
import sys

data = sys.stdin.read() if sys.argv[1:2] == ["store"] else ""
Path(os.environ["STANDIN_SECRET_TOOL_RECORD"]).write_text(json.dumps({
    "argv": sys.argv, "env": dict(os.environ), "stdin_sha256": hashlib.sha256(data.encode()).hexdigest(),
}))
