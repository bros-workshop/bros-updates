"""Check Stable apply with real signed Git objects and an inert sudo boundary."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
from contextlib import ExitStack, redirect_stdout
from io import StringIO
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import fixed_release
from fixed_release_apply import desktop_snapshot
import update


def run(*args, cwd=None, ok=True):
    return subprocess.run(args, cwd=cwd, check=ok, capture_output=True, text=True).stdout.strip()


with tempfile.TemporaryDirectory(prefix="fixed-desktop-test-") as temporary:
    scratch = Path(temporary)
    repo = scratch / "repo"
    repo.mkdir()
    state = scratch / "state"
    state.mkdir()
    helper = scratch / "installed-verifier"
    protected = scratch / "protected-frozen-state"
    helper.touch()
    record = state / "releases.json"
    signer = scratch / "fixture-key"
    rogue = scratch / "other-key"
    for key in (signer, rogue):
        run("ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", key)
    anchor = 'bros namespaces="git" ' + signer.with_suffix(".pub").read_text()

    def git(*args):
        return run("git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                   *args, cwd=repo)

    def put(name, contents):
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(contents)

    def tag(version, key=signer):
        put("VERSION", f"{version} Fixture\n")
        git("add", "-A")
        git("commit", "-qm", version)
        commit = git("rev-parse", "HEAD")
        ref = f"v{version}"
        git("-c", "gpg.format=ssh", "-c", f"user.signingkey={key}", "tag", "-s", ref, "-m", ref)
        return {"commit": commit, "tag": ref, "tag_object": git("rev-parse", ref), "packages": None}

    git("init", "-q")
    put("core/update/protocol", "1\n")
    put("core/update/fixed-release.json", "{}\n")
    put("core/update/fixed-release-data/lock.json", "{}\n")
    put("core/hooks/install-root", "# fixture, never executed\n")
    put("pacer/hooks/install-root", "# fixture, never executed\n")
    (repo / "core/hooks/install-root").chmod(0o755)
    (repo / "pacer/hooks/install-root").chmod(0o755)
    put("pacer/root/template", "# protected helper input\n")
    put("studio/customize/wording.json", '{"label":"Old wording"}\n')
    put("core/base/noctalia/config.toml", 'theme = "dark"\n')
    baseline = tag("2026.12.1")
    root_journal = {"phase": "active", "authorization": baseline | {"channel": "stable"},
                    "desktop_projection": fixed_release.desktop_projection(repo, baseline["commit"])}
    # Change real desktop configuration paths and drop the first-freeze-only data.
    put("studio/customize/wording.json", '{"label":"Choose a look"}\n')
    put("core/base/noctalia/config.toml", 'theme = "light"\n')
    (repo / "core/update/fixed-release.json").unlink()
    (repo / "core/update/fixed-release-data/lock.json").unlink()
    desktop = tag("2026.12.2")
    put("pacer/hooks/install-root", "# different inert root hook\n")
    changed_hook = tag("2026.12.3")
    git("reset", "--hard", desktop["commit"])
    put("pacer/root/template", "# different inert root input\n")
    changed_helper = tag("2026.12.4")
    git("reset", "--hard", desktop["commit"])
    put("welcome/hooks/install-root", "# added inert root hook\n")
    (repo / "welcome/hooks/install-root").chmod(0o755)
    new_hook = tag("2026.12.5")
    git("reset", "--hard", desktop["commit"])
    put("core/update/system-packages.json", "{}\n")
    bound_package = tag("2026.12.6")
    git("reset", "--hard", desktop["commit"])
    unsigned = tag("2026.12.7", rogue)
    changed_recovery = []
    for version, module in (("2026.12.8", "fixed_desktop_outputs.py"), ("2026.12.9", "update_snapshots.py")):
        git("reset", "--hard", desktop["commit"])
        put(f"core/lib/{module}", "# changed recovery input\n")
        changed_recovery.append(tag(version))
    git("update-ref", update.REF, baseline["tag_object"])

    events = []
    current = baseline["commit"]
    selected = desktop
    fixture_user_only = True
    blocked = {"stage": False, "snapper": False, "checkpoint": False}
    real_run = update.run

    def runner(*args, **kwargs):
        if args[0] != "/usr/bin/sudo":
            return real_run(*args, **kwargs)
        if args == ("/usr/bin/sudo", "-k"):
            events.append("clear-ticket")
            return subprocess.CompletedProcess(args, 0, "", "")
        assert args[:2] == ("/usr/bin/sudo", "-k") and helper in args
        index = args.index(helper)
        assert args[index + 1] == "--authorize-desktop"
        stage, version, commit, previous = args[index + 2:]
        events.append("installed-verifier")
        try:
            with (tempfile.TemporaryDirectory(dir=scratch) as private,
                  fixed_release.directory(Path(stage)) as fd):
                fixed_release.check_desktop_candidate(Path(private), fd, {"tag": version, "commit": commit},
                                                      root_journal, anchor)
        except ValueError as error:
            return subprocess.CompletedProcess(args, 1, "", str(error))
        assert previous == ("55" if version == baseline["tag"] else "-")
        events.append("protected-snapshot")
        if blocked["checkpoint"]:
            return subprocess.CompletedProcess(args, 1, "", "Snapper checkpoint failed.")
        return subprocess.CompletedProcess(args, 0, "55\n", "")

    def available(config, target, *, import_commit):
        assert import_commit
        if selected.get("tag"):
            git("update-ref", update.REF, selected["tag_object"])
        return selected

    def stage(commit, old):
        assert not blocked["stage"]
        events.append("stage")
        return commit

    def install(ident, components, *, user_only):
        assert ident and components == ["core"] and user_only == fixture_user_only
        events.append("user-install" if user_only else "legacy-install")

    def snapshot():
        assert not blocked["snapper"]
        events.append("snapshot")
        return "42"

    with ExitStack() as stack:
        for key, value in {
            "REPO": repo, "STATE": state, "RELEASE": scratch / "release", "RECORD": record,
            "STATUS": state / "status", "FIXED_VERIFIER": helper, "FIXED_STATE": protected,
            "FIXED_RECOVERY": scratch / "recover",
            "ready": lambda: (current, current), "available": available, "run": runner,
            "desktop_verdict": lambda command, extra: runner(*command, extra=extra),
            "installed_components": lambda: ["core"], "pending_packages": lambda _: [],
            "component_defaults": lambda _: {"core": "BrOS Core"},
            "managed_paths": lambda _: [], "check_tree": lambda *a, **k: None,
            "stage": stage, "checkout": lambda *_: None, "install": install,
            "snapshot": snapshot, "flip": lambda *_: None, "refresh": lambda **_: events.append("refresh"),
            "remove_additions": lambda *_: None,
        }.items():
            stack.enter_context(patch.object(update, key, value))
        ticket = stack.enter_context(patch.object(update, "sudo_ticket"))
        stack.enter_context(patch.object(update.snapshots, "prune"))
        stack.enter_context(patch.object(update.snapshots, "finish"))

        def apply(target=None, **kwargs):
            with redirect_stdout(StringIO()):
                update.apply({"channel": "stable"}, target, **kwargs)

        # The legacy transition record lacks tag_object. Its unprivileged
        # candidate ref still names the protected migration tag.
        update.save(record, {"current": {key: value for key, value in baseline.items()
                                         if key != "tag_object"}})
        blocked.update(snapper=True, stage=True)
        for selected, diagnostic in (
            (changed_hook, "new system generation"), (changed_helper, "new system generation"),
            (new_hook, "new system generation"), (bound_package, "system package update"),
            (unsigned, "verify-tag"),
            *((candidate, "new system generation") for candidate in changed_recovery),
        ):
            try:
                apply(selected["tag"])
            except update.UpdateError as error:
                assert diagnostic in str(error), (selected["tag"], diagnostic, str(error))
            else:
                raise AssertionError("Frozen updater accepted an unsupported candidate")
            assert events == ["clear-ticket", "installed-verifier"]
            events.clear()
        selected = desktop
        blocked["checkpoint"] = True
        try:
            apply(desktop["tag"])
        except update.UpdateError as error:
            assert "Snapper checkpoint failed" in str(error)
        else:
            raise AssertionError("Frozen desktop applied without a checkpoint")
        assert events == ["clear-ticket", "installed-verifier", "protected-snapshot"]
        assert update.read(record, {})["current"]["commit"] == baseline["commit"]
        events.clear()
        blocked.update(stage=False, checkpoint=False)
        apply(desktop["tag"])
        assert events == ["clear-ticket", "installed-verifier", "protected-snapshot", "stage", "user-install", "refresh"]
        assert not ticket.called
        saved = update.read(record, {})
        assert saved["current"]["fixed_desktop"]
        assert saved["previous"]["tag_object"] == baseline["tag_object"]
        assert saved["snapshots"]["successful"] == "55"
        current = desktop["commit"]
        events.clear()
        apply(desktop["tag"])
        assert not events
        apply("undo")
        assert events == ["clear-ticket", "installed-verifier", "protected-snapshot", "stage", "user-install", "refresh"]
        assert update.read(record, {})["current"]["commit"] == baseline["commit"]

        # A missing helper must not restore the legacy privileged route.
        helper.unlink()
        protected.mkdir()
        current = baseline["commit"]
        events.clear()
        try:
            apply(desktop["tag"])
        except update.UpdateError as error:
            assert "installed fixed-release verifier is unavailable" in str(error)
        else:
            raise AssertionError("Frozen state with a missing verifier was treated as unfrozen")
        assert not events
        protected.rmdir()

        # An unfrozen controller still uses its previous root/snapshot path.
        events.clear()
        fixture_user_only = False
        blocked["snapper"] = False
        current = baseline["commit"]
        apply(desktop["tag"])
        assert events == ["stage", "snapshot", "legacy-install", "refresh"]

        # Owner workbench stays a separate user-only flow.
        helper.touch()
        events.clear()
        fixture_user_only = True
        blocked["snapper"] = True
        apply(verified_local=desktop["commit"], user_only=True)
        assert events == ["stage", "user-install", "refresh"]

    # The installer subprocess receives both --no-root and no_new_privs.
    with (patch.object(update, "RELEASE", scratch), patch.object(update, "FIXED_VERIFIER", helper),
          patch.object(update, "FIXED_STATE", protected), patch.object(update, "run") as desktop_run):
        update.install("current", ["core"], user_only=True)
        argv, settings = desktop_run.call_args
        assert argv[:3] == ("/usr/bin/setpriv", "--no-new-privs", "--")
        assert "--no-root" in argv and "--no-packages" in argv
        assert settings["extra"]["HYPRBRO_UPDATE_SUDO"] is None


def snapshot_fixture(number, marker, **attributes):
    return {"number": number, "default": False, "active": False, "user": "root", "type": "single",
            "cleanup": "", "userdata": {"bros-update": marker}, "read-only": True} | attributes


def snapper_fixture(command, **kwargs):
    import json
    assert command[:4] == ["/usr/bin/snapper", "--no-dbus", "-c", "root"]
    assert kwargs["check"] and kwargs["env"] == {"PATH": "/usr/bin", "LC_ALL": "C"}
    if command[4] == "create":
        assert command[5:9] == ["--print-number", "--read-only", "--userdata", "bros-update=fixed-desktop"]
        output = "55"
    elif command[4] == "--jsonout":
        output = json.dumps({"root": [
            snapshot_fixture(1, "fixed-release"), snapshot_fixture(2, "managed"),
            snapshot_fixture(13, "fixed-desktop", active=True),
            *(snapshot_fixture(number, "fixed-desktop") for number in (15, 35, 45, 50, 55)),
        ]})
    else:
        assert command[4:] == ["delete", "35", "45"]
        output = ""
    return subprocess.CompletedProcess(command, 0, output, "")


assert desktop_snapshot("v2026.12.2", "15", runner=snapper_fixture) == "55"
print("fixed desktop: signed user config, privileged input refusal, checkpoint order/retention, undo and legacy paths passed")
