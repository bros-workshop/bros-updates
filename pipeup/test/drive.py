"""Test driver for the nested shots: opens one of Bro Signal's real dialogs and records what came back.

usage: python3 -I drive.py line|secret|text|blank RESULT.json"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "report" / "lib"), str(ROOT / "report" / "bin"), str(ROOT / "pipeup" / "lib")]
import pipeup  # noqa: E402
import report_dialog  # noqa: E402

kind, result = sys.argv[1:3]
PROMPT = ("Use a fine-grained GitHub token for only bros-workshop/signal-023bb1e0-033e-4bf6-ab48-b20e85902df6. "
          "Grant Issues read/write and Metadata read. The token is saved in your system keyring.")
try:
    if kind == "line":
        record = {"value": report_dialog.ask_machine_id()}
    elif kind == "secret":
        token = report_dialog.prompt_token(PROMPT)    # a fake test token; only its digest is recorded
        record = {"sha256": token and hashlib.sha256(token.encode()).hexdigest()}
    elif kind == "blank":
        record = {"value": pipeup.ask_line("Pipe Up", "Name this thing", "Any words will do.")}
    else:
        record = {"status": report_dialog.open_dialog("preview")}
except pipeup.Unavailable as exc:
    record = {"unavailable": str(exc)}
Path(result).write_text(json.dumps(record))
