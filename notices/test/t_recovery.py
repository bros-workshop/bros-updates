#!/usr/bin/env python3
"""Live options only, with deterministic compositor replies."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import asyncio
import json
from pathlib import Path
import sys
import tempfile
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "core/lib/notices"))
from recovery import Settings

async def test(root):
    fixture = {"general.border_size": 4, "decoration.rounding": 10}
    calm = '[\n\t""\n]\n'  # what hyprctl answers when all is well
    errors = calm
    writes = []
    async def cmd(*args, **kwargs):
        if args[-1] == "descriptions":
            return '\n'.join(f'    "name": "{name.replace(".", ":")}",' for name in fixture)
        if args[-1] == "configerrors":
            return errors
        if args[1] == "eval":
            writes.append(args[-1])
            if len(writes) == 1:
                fixture["general.border_size"] = 4
            return "ok"
        assert args[1:3] == ("-j", "--batch")
        return "\n\n\n".join(json.dumps({"option": k, "int": fixture[k]}) for k in sorted(fixture))
    s = Settings(root, cmd)
    assert not await s.update(errors)
    saved = s.path.read_bytes()
    errors = '["bad setting"]'
    fixture["general.border_size"] = 7
    assert not await s.update(calm) and not writes  # racing reload
    assert await s.update(errors)
    assert writes == ['hl.config({["general.border_size"]=4})']
    fixture["general.border_size"] = 11
    assert not await s.update(errors)  # no success claim without readback
    assert s.path.read_bytes() == saved
    s.path.write_text("broken")
    assert not await s.update(errors)
    print("settings checkpoint, reload race, rollback, readback and corrupt cache passed")

with tempfile.TemporaryDirectory() as root:
    asyncio.run(test(Path(root)))
