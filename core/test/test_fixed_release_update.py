"""Exercise manual undo and desktop retry with a simulated installed root helper."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
from contextlib import ExitStack, nullcontext, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import update
import fixed_release_recovery as recovery


with tempfile.TemporaryDirectory(prefix="fixed-update-") as temporary:
    scratch = Path(temporary)
    home = scratch / "home"
    release = home / ".local/lib/hyprbro/release"
    state = home / "state" / "updates"
    managed = home / "managed"
    unrelated = home / "save"
    introduced = home / "introduced"
    helper = scratch / "independently-installed-helper"
    record = state / "releases.json"
    status = state / "status.json"
    for path in (release, state, state.parent / "manifest", state.parent / "installed"):
        path.mkdir(parents=True)
    helper.touch()
    (state.parent / "installed/core").touch()
    managed.write_bytes(b"new desktop")
    unrelated.write_bytes(b"new save")
    introduced.write_bytes(b"new managed file")
    checksum = update.hashlib.sha256(introduced.read_bytes()).hexdigest()
    (state.parent / "manifest/core.tsv").write_text(f"{checksum}\tfile\t{introduced}\n")
    predecessor = "9dcf7121cc856a8026316c720321422d7c28119a"
    transition = "b" * 40
    tag = "v2026.12.1"
    (release / "previous").write_text(predecessor + "\n")
    old = {"id": predecessor, "commit": predecessor, "managed": [str(managed)], "tag": None}
    new = {"id": transition, "commit": transition, "managed": [str(managed)], "tag": tag,
           "notes": "First freeze", "summary": "First freeze", "unsigned_edge": False}
    completed = {"current": new, "previous": old}
    events = []
    root_state = scratch / "root-state"
    root_state.mkdir()
    journal_path = root_state / "journal.json"
    journal = {"phase": "active", "authorization": {"channel": "stable", "recovery": "fixture",
                                                      "commit": transition, "tag": tag}}
    checkpoint = {"recovery": "fixture", "snapshot": "42", "uid": 1000, "predecessor": predecessor}
    (root_state / "recovery.json").write_text(json.dumps(checkpoint))

    def discover(previous=predecessor, commit=transition, version=tag, uid=1000):
        # Exercise journal selection without elevated privileges. The installed
        # script checks ownership before it ever reads these files.
        with (patch.object(recovery, "owned_tree", side_effect=lambda path: path),
              patch.object(recovery, "owned", side_effect=lambda path, **kwargs: path),
              patch.object(recovery, "exclusive", nullcontext)):
            return recovery.recover(None, uid, state=root_state, check_only=True,
                                    predecessor=previous, transition=(commit, version))

    assert not discover()
    journal_path.write_text(json.dumps(journal))
    assert discover() == "42"
    assert not discover(previous="a" * 40)
    assert not discover(commit="a" * 40)
    assert not discover(version="v2026.12.2")
    try:
        discover(uid=1001)
    except ValueError as error:
        assert "another administrator" in str(error)
    else:
        raise AssertionError("Discovery accepted a different UID")
    journal_path.write_text(json.dumps(journal | {"phase": "restoring"}))
    assert not discover()
    journal_path.write_text(json.dumps(journal))

    refusal = ("Can't roll back yet: 2 packages changed after the update, so nothing was rolled back. "
               "See them: sudo cat /var/lib/bros-fixed-release/undo-package-mismatch.txt")
    refuse_restore = False

    def root_command(*args, **kwargs):
        assert args[:3] == ("sudo", "-n", helper)
        action, *identity = args[3:]
        events.append(action)
        if action == "discover":
            number = discover(*identity)
            return update.subprocess.CompletedProcess(args, 0 if number else 3, number or "", "")
        if action == "restore-pending":
            assert identity == ["42", predecessor]
        else:
            assert action == "restore" and identity == ["42", predecessor, transition, tag]
        if refuse_restore:
            return update.subprocess.CompletedProcess(args, 1, "", refusal + "\n")
        return update.subprocess.CompletedProcess(args, 0, "", "")

    def install(ident, components, *, user_only):
        assert ident == ("current" if "discover" in events or "restore" in events else predecessor)
        assert components == ["core"] and user_only
        events.append("desktop")
        managed.write_bytes(b"old desktop")

    with ExitStack() as stack:
        stack.enter_context(patch.dict(update.os.environ, {
            "XDG_CONFIG_HOME": str(home / ".config"), "XDG_DATA_HOME": str(home / ".local/share"),
            "HYPRBRO_CONFIG": str(home / ".config/hyprbro"), "HYPRBRO_HYPR": str(home / ".config/hypr"),
        }))
        for key, value in {
            "HOME": home, "STATE": state, "RELEASE": release, "RECORD": record, "STATUS": status,
            "FIXED_RECOVERY": helper, "sudo_ticket": nullcontext, "run": root_command,
            "ready": lambda: (transition, transition), "install": install,
            "active_version": lambda: "v2026.11.0",
            "check_tree": lambda *args, **kwargs: events.append("prerequisites"),
            "flip": lambda *args: events.append("flip"), "checkout": lambda *args: None,
        }.items():
            stack.enter_context(patch.object(update, key, value))
        stack.enter_context(patch.object(update.snapshots, "finish"))
        refresh = stack.enter_context(patch.object(update, "refresh", side_effect=OSError("desktop retry")))
        update.save(record, completed)
        refuse_restore = True
        try:
            with redirect_stdout(StringIO()) as output:
                update.apply({"channel": "stable"}, "undo")
        except update.UpdateError as error:
            assert str(error) == refusal
        else:
            raise AssertionError("Expected root package recovery refusal")
        assert output.getvalue() == "Rolling back to your previous BrOS release…\n"
        assert events == ["discover", "prerequisites", "restore"]
        assert managed.read_bytes() == b"new desktop"
        events.clear()
        refuse_restore = False
        update.save(record, completed)
        try:
            with redirect_stdout(StringIO()) as output:
                update.apply({"channel": "stable"}, "undo")
        except OSError as error:
            assert str(error) == "desktop retry"
        else:
            raise AssertionError("Expected the desktop refresh to fail")
        assert output.getvalue() == "Rolling back to your previous BrOS release…\n"
        assert update.read(record, {})["pending"]["fixed_undo"]
        assert events == ["discover", "prerequisites", "restore", "prerequisites", "flip", "desktop"]
        refresh.side_effect = None
        def readiness(*, restart):
            assert restart
            assert "pending" not in update.read(record, {})
            assert managed.read_bytes() == b"old desktop"
            assert not introduced.exists()
            return True

        with patch.object(update, "verify_services", side_effect=readiness), redirect_stdout(StringIO()) as output:
            try:
                update.apply({"channel": "stable"}, "undo")
            except update.UpdateError as error:
                assert str(error).startswith("The release is installed.")
            else:
                raise AssertionError("Expected the remaining service failure after undo")
        assert output.getvalue().splitlines() == ["Rolling back to your previous BrOS release…"]
        saved = update.read(record, {})
        assert saved["current"] == old and saved["snapshots"]["fixed_release"] == "42"
        assert "pending" not in saved and "previous" not in saved
        assert events[6:] == ["restore", "prerequisites", "flip", "desktop"]
        assert managed.read_bytes() == b"old desktop"
        assert unrelated.read_bytes() == b"new save"
        assert not introduced.exists()
        assert not (release / "previous").exists()

        # Oz5 also lacks packages_started and user_only in its pending record.
        pending = {"old": old, "branch": None, "components": ["core"], "snapshot": "42",
                   "release_previous": ""}
        update.save(record, {"pending": pending})
        events.clear()
        update.apply({"channel": "stable"}, "undo")
        assert events == ["restore-pending", "prerequisites", "flip", "desktop"]

        # Once discovery returns no match, undo enters the ordinary staging path.
        with patch.object(update, "stage", side_effect=RuntimeError("ordinary undo")):
            for current in (new | {"tag": "v2026.12.2"}, new):
                if current == new:
                    journal_path.unlink()
                update.save(record, completed | {"current": current})
                events.clear()
                try:
                    update.apply({"channel": "stable"}, "undo")
                except RuntimeError as error:
                    assert str(error) == "ordinary undo"
                else:
                    raise AssertionError("Expected ordinary undo")
                assert events == ["discover", "prerequisites"]
                assert update.read(record, {}) == completed | {"current": current}

print("fixed release update: package recovery precedes managed desktop undo and retry")
