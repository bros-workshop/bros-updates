"""Keep the undo record readable by the immutable registration hooks."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import update


with tempfile.TemporaryDirectory() as temporary:
    home = Path(temporary)
    state = home / ".local/state/hyprbro"
    release = home / ".local/lib/hyprbro"
    destination = "a" * 40
    tree = release / "release" / destination
    tree.mkdir(parents=True)
    items = [f"/home/qa/.local/share/{'asset' * 23}-{index}" for index in range(1050)]
    historical = {"commit": "c" * 40, "managed": items}
    candidate = {"commit": destination, "id": destination, "managed": items, "restore_previous": historical}
    pending = {"fixed_undo": {"commit": "b" * 40, "tag": "v2026.12.2"}}
    record = state / "updates/releases.json"
    old_shape = {"current": candidate, "previous": historical, "pending": pending | {"old": candidate}}
    update.save(record, old_shape)
    assert record.stat().st_size > update.CHECKPOINT_FILE_LIMIT
    compatible = update.fixed_undo_record(candidate, pending, {})
    assert compatible["pending"]["old"]["managed"] == items
    assert "previous" not in compatible  # BrOS keeps one release to go back to; undo leaves none
    update.save(record, compatible)
    assert record.stat().st_size < update.CHECKPOINT_FILE_LIMIT
    assert json.loads(record.read_text()) == compatible
    for hook in map(Path, sys.argv[1:]):
        action, staged = "record-registrations", tree
        if hook.parent.name == "v2026.12.0":
            # This version has no registration action. Its actual checkpoint
            # reader runs under capture and has the same byte limit.
            action, staged = "capture", tree.with_name("b" * 40)
            staged.mkdir()
            (tree.parent / "current").symlink_to(tree.name)
            compatible["pending"].update(components=[], snapshot="42")
            old_shape["pending"].update(components=[], snapshot="42")
        args = [sys.executable, "-IB", hook, action, staged, home, state, release, home / ".local/share"]
        env = os.environ | {"HOME": str(home)}
        update.save(record, old_shape)
        failed = subprocess.run(args, env=env, text=True, capture_output=True)
        assert failed.returncode and "Unsupported desktop checkpoint file" in failed.stderr, failed.stderr
        update.save(record, compatible)
        subprocess.run(args, env=env, check=True)
        assert json.loads(record.read_text()) == compatible
        print(f"Published checkpoint hook passed: {hook.parent.name} {action}")
