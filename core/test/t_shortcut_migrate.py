"""core/lib/shortcut_migrate.py end to end, on fixture profiles in the sandbox (Spec B and Spec C of the shortcuts lane).

A 12.0-shaped profile (public v2026.12.0 binds.lua, a format 1 overrides file as the overlay wrote it, a local file
with one bind and one unbind) is upgraded against a fixture release whose editions file has a sample change list
(never the shipped empty one, except where the test says so). Nothing here starts a compositor or reaches a session.
"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
MODULE = REPO / "core" / "lib" / "shortcut_migrate.py"
FIX = REPO / "hypr" / "test" / "fixtures"
PASS = FAIL = 0


def check(name, cond, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"FAIL: {name}" + (f" -- {extra}" if extra else ""))


def sha(data):
    return hashlib.sha256(data).hexdigest()


SAMPLE_EDITIONS = {
    "format": 1,
    "editions": [
        {"edition": 1, "name": "classic", "changes": []},
        {"edition": 2, "name": "next", "auto": True, "changes": [
            {"slot": "window.close#w", "from": "SUPER + W", "to": None, "family": "windows", "label": "Close window"},
            {"slot": "apps.editor", "from": "SUPER + T", "to": "SUPER + ALT + T", "family": "apps", "label": "Editor"},
        ]},
    ],
}

V1_OVERRIDES = """-- Shortcut changes made in the Shortcuts overlay (SUPER + /).
-- Safe to edit or delete; deleting this file restores every original shortcut.
return {
    binds = {
        ["SUPER + T"] = { keys = "SUPER + U" },
        ["SUPER + P"] = { disabled = true },
    },
    added = {
        { uid = "add-1", kind = "app", keys = "ALT + D", command = "dolphin", name = "Dolphin" },
        { uid = "add-2", kind = "alias", keys = "SUPER + K", target = "SUPER + Q" },
    },
}
"""

LOCAL_FILE = """-- mine
hl.unbind("SUPER + J")
hl.bind("SUPER + ALT + I", hl.dsp.exec_cmd("kitty"))
"""


class World:
    """A sandbox: a release root (fixture data), a profile, a state folder, and a log of notices sent."""

    def __init__(self, editions=SAMPLE_EDITIONS, binds_fixture="binds-v2026.12.0.lua"):
        self.dir = Path(tempfile.mkdtemp(prefix="shortcut-migrate-", dir=os.environ.get("TMPDIR")))
        self.root = self.dir / "root"
        cfg = self.root / "hypr" / "config"
        cfg.mkdir(parents=True)
        for name in ("binds.lua", "shortcut_migrate.lua", "shortcut-classic.json", "shortcut-baselines.json",
                     "shortcut-editions.json"):
            shutil.copyfile(REPO / "hypr" / "config" / name, cfg / name)
        if editions is not None:
            (cfg / "shortcut-editions.json").write_text(json.dumps(editions))
        (self.root / "VERSION").write_text("v2026.12.3 test\n")
        libexec = self.root / "core" / "libexec"
        libexec.mkdir(parents=True)
        self.sent = self.dir / "sent.log"
        sender = libexec / "bros-notice-send"
        sender.write_text(f"#!/bin/sh\nprintf '%s|%s|%s\\n' \"$1\" \"$2\" \"$3\" >>'{self.sent}'\n")
        sender.chmod(0o755)
        self.hypr = self.dir / "home" / ".config" / "hypr"
        self.state = self.dir / "home" / ".local" / "state" / "hyprbro"
        self.binds_fixture = binds_fixture

    # a 12.0-shaped profile, as the 12.0 installer left it
    def profile_12_0(self, overrides=V1_OVERRIDES, binds_text=None, record=True):
        (self.hypr / "config").mkdir(parents=True, exist_ok=True)
        (self.hypr / "local").mkdir(parents=True, exist_ok=True)
        (self.hypr / "hyprbro").mkdir(parents=True, exist_ok=True)
        shipped = (FIX / self.binds_fixture).read_bytes()
        (self.hypr / "config" / "binds.lua").write_bytes(binds_text.encode() if binds_text else shipped)
        if overrides is not None:
            (self.hypr / "config" / "shortcuts-overrides.lua").write_text(overrides)
        (self.hypr / "local" / "my.lua").write_text(LOCAL_FILE)
        (self.hypr / "hyprbro" / "60-bouncer.lua").write_text('hl.bind("SUPER + L", function() end)\n')
        (self.hypr / "hyprbro" / "05-rig.lua").write_text("HyprBro = HyprBro or {}\n")
        man = self.state / "manifest" / "core.tsv"
        man.parent.mkdir(parents=True, exist_ok=True)
        if record:
            man.write_text(f"{sha(shipped)}\tfile\t{self.hypr / 'config' / 'binds.lua'}\n"
                           f"-\tdir\t{self.hypr / 'config'}\n")
        else:
            man.write_text(f"-\tdir\t{self.hypr / 'config'}\n")
        return self

    def run(self, *args, env=None, expect=0):
        e = {"PATH": os.environ["PATH"], "HOME": str(self.dir / "home"), "HYPRBRO_NO_LIVE": "1",
             "HYPRBRO_TEST_SANDBOX": os.environ.get("HYPRBRO_TEST_SANDBOX", ""), "LANG": "C.UTF-8"}
        e.update(env or {})
        common = ["--hypr", str(self.hypr), "--state", str(self.state), "--release-root", str(self.root)]
        cmd, rest = args[0], list(args[1:])
        r = subprocess.run([sys.executable, "-I", str(MODULE), cmd, *common, *rest], capture_output=True, text=True,
                           env=e, timeout=120)
        if expect is not None and r.returncode != expect:
            print(f"   ({cmd} exited {r.returncode}: {r.stderr.strip()[-400:]})")
        return r

    def upgrade(self, components="bouncer", **kw):
        return self.run("upgrade", "--components", components, **kw)

    @property
    def overrides(self):
        return self.hypr / "config" / "shortcuts-overrides.lua"

    def snapshots(self):
        d = self.state / "shortcuts"
        return sorted(p for p in d.iterdir() if p.is_dir() and p.name.startswith("before-edition-")) if d.is_dir() else []

    def dump(self):
        r = subprocess.run(["lua5.4", str(self.root / "hypr/config/shortcut_migrate.lua"), "dump", str(self.overrides),
                            str(self.root / "hypr/config/shortcut-classic.json"), "bouncer"],
                           capture_output=True, text=True)
        doc = json.loads(r.stdout or "{}")
        if isinstance(doc.get("actions"), list):
            doc["actions"] = {}
        return doc

    def install_shipped_binds(self):
        """What the install hook's copy loop does next: bro_put the shipped binds.lua (core/lib/hooks.sh)."""
        script = ('. "$HYPRBRO_ROOT/core/lib/hooks.sh"; export HYPRBRO_COMPONENT=core; '
                  'bro_put "$1/hypr/config/binds.lua" "$2/config/binds.lua"')
        env = {"PATH": os.environ["PATH"], "HOME": str(self.dir / "home"), "HYPRBRO_ROOT": str(REPO),
               "HYPRBRO_STATE": str(self.state), "HYPRBRO_NO_LIVE": "1",
               "HYPRBRO_TEST_SANDBOX": os.environ.get("HYPRBRO_TEST_SANDBOX", "")}
        return subprocess.run(["bash", "-c", script, "_", str(self.root), str(self.hypr)], capture_output=True,
                              text=True, env=env)

    def manifest_sha(self, path):
        found = None
        for line in (self.state / "manifest" / "core.tsv").read_text().splitlines():
            parts = line.split("\t")
            if len(parts) == 3 and parts[2] == str(path):
                found = parts[0]
        return found


def snapshot_is_exact(w, snap, originals):
    man = json.loads((snap / "manifest.json").read_text())
    ok = True
    for rel, data in originals.items():
        kept = (snap / rel).read_bytes() if (snap / rel).exists() else None
        ok = ok and kept == data and man["files"].get(rel) == sha(data)
    return ok, man


# ------------------------------------------------------------------------------------------------ a fresh profile
def test_workbench_undo():
    sys.path.insert(0, str(MODULE.parent))
    import shortcut_migrate as migration
    for original in (V1_OVERRIDES, None):
        w = World(editions=None).profile_12_0(overrides=original)
        w.upgrade()
        new = w.overrides.read_bytes()
        paths = migration.Paths(w.hypr, w.state, w.root)
        migration.restore_legacy(paths)
        migration.restore_legacy(paths)
        check("workbench undo: pre-edition overrides restored exactly",
              w.overrides.read_text() == original if original else not w.overrides.exists())
        check("workbench undo: new map retained",
              any(f.read_bytes() == new for f in w.snapshots()[0].glob("after-edition-2-*.lua")))
        w.upgrade()
        check("reapply: same map, no second baseline",
              w.overrides.read_bytes() == new and len(w.snapshots()) == 1 and not paths.return_map.exists())
        check("reapply: private map permissions", w.overrides.stat().st_mode & 0o077 == 0)
        saved = w.snapshots()[0] / "shortcuts-overrides.lua"
        if original:
            destination = w.dir / "external"
            saved.rename(destination)
            saved.symlink_to(destination)
        else:
            saved.write_bytes(b"return {}")
        try:
            migration.restore_legacy(paths)
        except migration.MigrateError:
            check("unexpected or linked original refused", w.overrides.read_bytes() == new)
        else:
            check("unexpected or linked original refused", False)


def test_later_shortcuts():
    sys.path.insert(0, str(MODULE.parent))
    import shortcut_migrate as migration
    for mode in ("new", "old", "different", "tampered", "link", "interrupted"):
        w = World(editions=None).profile_12_0()
        w.upgrade()
        if mode == "old":
            w.run("switch", "--to", "old")
        edited = w.overrides.read_bytes() + b"-- an edit after the first transition\n"
        w.overrides.write_bytes(edited)
        snap, = w.snapshots()
        paths = migration.Paths(w.hypr, w.state, w.root)
        migration.restore_legacy(paths)
        if mode == "different":
            w.overrides.write_text(V1_OVERRIDES.replace("SUPER + U", "SUPER + Y"))
            w.upgrade()
            check("an edit on the older release wins over saved settings", b"SUPER + Y" in w.overrides.read_bytes())
            check("the newer map is kept separately", any(f.read_bytes() == edited for f in snap.glob("after-edition-2-*")))
        elif mode in ("tampered", "link"):
            backup = snap / json.loads(paths.return_map.read_bytes())["file"]
            if mode == "tampered":
                backup.write_bytes(b"return {}\n")
            else:
                target = w.dir / "copy.lua"
                backup.rename(target)
                backup.symlink_to(target)
            result = w.run("upgrade", "--report-deferred", expect=2)
            check("changed saved map deferred: " + mode, result.returncode == 2 and paths.return_map.exists()
                  and w.overrides.read_text() == V1_OVERRIDES)
        else:
            if mode == "interrupted":
                w.overrides.write_bytes(edited)
            w.upgrade()
            w.upgrade()
            check("reapply preserves the selected map and later edits: " + mode,
                  w.overrides.read_bytes() == edited and not paths.return_map.exists() and w.snapshots() == [snap])


def test_fresh():
    w = World()
    r = w.upgrade()
    check("fresh: exit 0", r.returncode == 0)
    d = w.dump()
    check("fresh: a format 2 file on the newest edition", d.get("format") == 2 and d.get("edition") == 2, d)
    check("fresh: no snapshot", w.snapshots() == [])
    r2 = w.upgrade()
    check("fresh: a second run is a no-op", r2.returncode == 0 and w.snapshots() == [])

    for extra in ("", LOCAL_FILE):
        w = World()
        keyboard = w.hypr / "local/keyboard.lua"
        keyboard.parent.mkdir(parents=True, exist_ok=True)
        seed = 'hl.config({input = {kb_layout = "us", kb_variant = "altgr-intl"}})\n' + extra
        keyboard.write_text(seed)
        check("installer keyboard: upgrade succeeds", w.upgrade().returncode == 0)
        check("installer keyboard: layout preserved", keyboard.read_text() == seed)
        if extra:
            check("edited keyboard: keeps migration and Undo", len(w.snapshots()) == 1)
        else:
            check("installer keyboard: current map without migration notice",
                  w.dump().get("edition") == 2 and w.snapshots() == [])


# ------------------------------------------------------------------------------------------------ 12.0, then back and forward
def test_12_0_profile_round_trip():
    w = World().profile_12_0()
    originals = {
        "shortcuts-overrides.lua": w.overrides.read_bytes(),
        "local/my.lua": (w.hypr / "local/my.lua").read_bytes(),
        "hyprbro/60-bouncer.lua": (w.hypr / "hyprbro/60-bouncer.lua").read_bytes(),
    }
    r = w.upgrade()
    check("12.0: exit 0", r.returncode == 0, r.stderr)
    snaps = w.snapshots()
    check("12.0: one snapshot", len(snaps) == 1, snaps)
    if not snaps:
        return
    snap = snaps[0]
    check("12.0: snapshot named for the edition", snap.name.startswith("before-edition-2-"))
    exact, man = snapshot_is_exact(w, snap, originals)
    check("12.0: the snapshot holds byte-identical copies with matching sha256", exact, man.get("files"))
    check("12.0: fragments without binds are not copied", "hyprbro/05-rig.lua" not in man["files"])
    check("12.0: manifest says editions and reasons", man["edition_from"] == 1 and man["edition_to"] == 2
          and "format 1 -> 2" in man["reason"], man)
    check("12.0: binds.lua (unedited) is not in the snapshot", "config/binds.lua" not in man["files"])
    d = w.dump()
    check("12.0: now format 2 on edition 2", d.get("format") == 2 and d.get("edition") == 2, d)
    acts = d.get("actions", {})
    check("12.0: the remap is kept by slot", acts.get("apps.editor", {}).get("keys") == "SUPER + U", acts)
    check("12.0: the disabled row is kept by slot", acts.get("capture.color_picker", {}).get("disabled") is True, acts)
    added = d.get("added", [])
    check("12.0: the added app is kept", any(a.get("command") == "dolphin" for a in added), added)
    check("12.0: the alias points at an action", any(a.get("action") == "window.close" for a in added), added)
    hist = [h.get("did") for h in d.get("history", [])]
    check("12.0: history records conversion and edition", "format 1 -> 2" in hist and "edition 1 -> 2" in hist, hist)
    kept = [h.get("kept") for h in d.get("history", []) if h.get("did") == "edition 1 -> 2"]
    check("12.0: the history names the snapshot (the registry reads local/ copies there)",
          kept and kept[0].rstrip("/") == str(snap) and (Path(kept[0]) / "local/my.lua").read_bytes() == originals["local/my.lua"])
    check("12.0: converted-edition-1.lua is in the snapshot", (snap / "converted-edition-1.lua").exists())
    pend = json.loads((snap / "pending-notice.json").read_text())
    check("12.0: a pending notice for edition 2", pend.get("edition") == 2 and not pend.get("sent_at")
          and len(pend.get("changes", [])) == 2, pend)
    check("12.0: local files untouched", (w.hypr / "local/my.lua").read_bytes() == originals["local/my.lua"])

    # idempotent
    before = w.overrides.read_bytes()
    w.upgrade()
    check("12.0: upgrade twice is a no-op (file)", w.overrides.read_bytes() == before)
    check("12.0: upgrade twice is a no-op (no new snapshot)", len(w.snapshots()) == 1)

    # a change made after the cutover (as the overlay saves it)
    after_cutover = before.replace(b"    actions = {\n", b'    actions = {\n        ["apps.files"] = {\n            keys = "SUPER + ALT + E",\n        },\n', 1)
    check("12.0: fixture change applied", after_cutover != before)
    w.overrides.write_bytes(after_cutover)

    r = w.run("switch", "--to", "old")
    check("old: exit 0", r.returncode == 0, r.stdout + r.stderr)
    check("old: says how to come back", "bro use the new shortcuts" in r.stdout, r.stdout)
    check("old: the converted edition-1 file is in place",
          w.overrides.read_bytes() == (snap / "converted-edition-1.lua").read_bytes())
    check("old: on edition 1", w.dump().get("edition") == 1)
    afters = list(snap.glob("after-edition-2-*.lua"))
    check("old: the new map is kept in the snapshot", len(afters) == 1 and afters[0].read_bytes() == after_cutover)
    r = w.run("switch", "--to", "old")
    check("old twice: says so, changes nothing", "already" in r.stdout and w.dump().get("edition") == 1, r.stdout)

    # a later update does not undo the person's choice
    w.upgrade()
    check("old: an update keeps the person on edition 1", w.dump().get("edition") == 1)
    check("old: and takes no new snapshot", len(w.snapshots()) == 1, w.snapshots())

    r = w.run("switch", "--to", "new")
    check("new: exit 0", r.returncode == 0, r.stdout + r.stderr)
    check("new: restores the exact file, with the change made after the cutover", w.overrides.read_bytes() == after_cutover)
    r = w.run("switch", "--to", "new")
    check("new twice: says so", "already" in r.stdout, r.stdout)

    # going back, changing something on the old map, then forward: the change is kept and the map moves forward
    w.run("switch", "--to", "old")
    on_old = w.overrides.read_bytes().replace(b"    actions = {\n", b'    actions = {\n        ["apps.calculator"] = {\n            disabled = true,\n        },\n', 1)
    w.overrides.write_bytes(on_old)
    w.run("switch", "--to", "new")
    d = w.dump()
    check("old-edit-new: on edition 2", d.get("edition") == 2, d)
    check("old-edit-new: the change made on the old map is kept", d["actions"].get("apps.calculator", {}).get("disabled") is True)
    check("old-edit-new: the file as it was on the old map is kept", any(snap.glob("while-old-*.lua")))

    # the notice: once, through the notices sender, with the source "shortcuts"
    r = w.run("notice")
    sent = w.sent.read_text().splitlines() if w.sent.exists() else []
    check("notice: sent once", r.returncode == 0 and len(sent) == 1, sent)
    check("notice: source and severity", sent and sent[0].startswith("shortcuts|info|"), sent)
    check("notice: names the way back", sent and "bro use my old shortcuts" in sent[0], sent)
    check("notice: short enough for a plain notice card", sent and len(sent[0].split("|", 2)[2]) <= 160, sent)
    w.run("notice")
    check("notice: never twice", len(w.sent.read_text().splitlines()) == 1)

    data = json.loads(w.run("notice-data").stdout)
    for key in ("moved", "kept_yours", "displaced", "carried", "left_for_you", "snapshot", "convention",
                "where_overlay", "how_back"):
        check(f"notice-data: has {key}", key in data, sorted(data))
    moved = {m["slot"]: m for m in data.get("moved", [])}
    check("notice-data: the editor change is marked as yours (the person had remapped it)",
          moved.get("apps.editor", {}).get("yours") is True, moved)
    check("notice-data: close window moved and not yours", moved.get("window.close#w", {}).get("yours") is False)
    status = w.run("status").stdout
    check("status: names the map and the way back", "edition 2" in status and "bro use my old shortcuts" in status, status)
    check("status: your actual key appears alongside the new default", "SUPER + U" in status and
          "SUPER + ALT + T" in status and data["kept_yours"][0]["key"] == "SUPER + U", status)
    w = World().profile_12_0(overrides=V1_OVERRIDES.replace('keys = "SUPER + U"', 'disabled = true'))
    w.upgrade()
    check("status: a disabled key stays off", "Turned off" in w.run("status").stdout)


# An empty future edition must stay inert, including during upgrades.
EMPTY_EDITION = {"format": 1, "editions": [
    {"edition": 1, "name": "classic", "changes": []},
    {"edition": 2, "name": "next", "auto": True, "changes": []},
]}


def test_empty_edition():
    w = World(editions=EMPTY_EDITION).profile_12_0()
    w.upgrade()
    snaps = w.snapshots()
    check("empty edition: a format 1 file is still converted (one snapshot)", len(snaps) == 1)
    d = w.dump()
    check("empty edition: format 2, still edition 1", d.get("format") == 2 and d.get("edition") == 1, d)
    check("empty edition: no pending notice", snaps and not (snaps[0] / "pending-notice.json").exists())
    w.run("notice")
    check("empty edition: nothing sent", not w.sent.exists())
    w.upgrade()
    check("empty edition: second run no-op", len(w.snapshots()) == 1)
    r = w.run("switch", "--to", "old")
    check("empty edition: nothing to switch", "only one shortcut map" in r.stdout, r.stdout)
    # a format 2 profile on edition 1 with an unedited binds.lua: no work at all
    w2 = World(editions=EMPTY_EDITION).profile_12_0(overrides=w.overrides.read_text())
    w2.upgrade()
    check("empty edition: a format 2 profile gets no snapshot, no advance", w2.snapshots() == [] and w2.dump().get("edition") == 1)
    status = w2.run("status").stdout
    check("empty edition: status says there is one map", "no other map" in status, status)


# ------------------------------------------------------------------------------------------------ broken files
def test_broken_overrides():
    w = World().profile_12_0(overrides="return {\n")
    before = w.overrides.read_bytes()
    r = w.upgrade()
    check("broken: the install still succeeds", r.returncode == 0)
    check("broken: the file is kept byte for byte", w.overrides.read_bytes() == before)
    check("broken: no snapshot", w.snapshots() == [])
    err = json.loads((w.state / "shortcuts" / "last-error.json").read_text())
    check("broken: the error is recorded for bro shortcuts", "could not be read" in err.get("error", ""), err)
    status = w.run("status").stdout
    check("broken: status explains", "could not" in status, status)
    w3 = World().profile_12_0(overrides="return { version = 3, actions = {} }\n")
    b3 = w3.overrides.read_bytes()
    w3.upgrade()
    check("newer format: kept byte for byte", w3.overrides.read_bytes() == b3)


# ------------------------------------------------------------------------------------------------ Spec C: an edited binds.lua
def four_cases_text(fixture="binds-v2026.12.0.lua"):
    t = (FIX / fixture).read_text()
    t = t.replace('hl.bind(mainMod .. " + T",          hl.dsp.exec_cmd(launchPrefix .. EDITOR))',
                  'hl.bind(mainMod .. " + Y",          hl.dsp.exec_cmd(launchPrefix .. EDITOR))', 1)
    t = t.replace('hl.bind(mainMod .. " + W",          hl.dsp.window.close())\n', "", 1)
    t = t.replace('local mainMod = "SUPER"\n', 'local mainMod = "SUPER"\n-- my gaps\nhl.config({ general = { gaps_in = 2 } })\n', 1)
    return t + '\nhl.bind(mainMod .. " + B", hl.dsp.exec_cmd(launchPrefix .. "firefox"))\n'


def test_edited_binds():
    theirs = four_cases_text()
    w = World(editions=EMPTY_EDITION).profile_12_0(overrides=V1_OVERRIDES.replace('["SUPER + T"] = { keys = "SUPER + U" },', ""),
                                          binds_text=theirs)
    (w.hypr / "config/binds.lua.hyprbro-new").write_text("-- an older release's new copy\n")
    r = w.upgrade()
    check("edited: exit 0", r.returncode == 0, r.stderr)
    snaps = w.snapshots()
    check("edited: one snapshot", len(snaps) == 1)
    if not snaps:
        return
    snap = snaps[0]
    check("edited: their file is in the snapshot byte for byte", (snap / "config/binds.lua").read_text() == theirs)
    check("edited: their file moved out of the way", not (w.hypr / "config/binds.lua").exists())
    check("edited: the stale .hyprbro-new moved too", not (w.hypr / "config/binds.lua.hyprbro-new").exists()
          and (snap / "moved/binds.lua.hyprbro-new").exists())
    acts = w.dump().get("actions", {})
    check("edited: the editor moved to SUPER + Y", acts.get("apps.editor", {}).get("keys") == "SUPER + Y", acts)
    check("edited: the deleted SUPER + W line is off", acts.get("window.close#w", {}).get("disabled") is True, acts)
    carried = w.hypr / "local/carried-from-binds.lua"
    check("edited: the launcher line is carried", carried.exists()
          and 'hl.bind(mainMod .. " + B", hl.dsp.exec_cmd(launchPrefix .. "firefox"))' in carried.read_text())
    check("edited: the carried file says where the original is", carried.exists() and snap.name in carried.read_text())
    rep = json.loads((snap / "carry-report.json").read_text())
    check("edited: the hl.config line is left for you", any("hl.config" in x["text"] for x in rep["left"]), rep["left"])
    check("edited: nothing silently dropped (every change accounted for)",
          len(rep["changed"]) == 1 and len(rep["removed"]) == 1 and len(rep["carried"]) == 1 and len(rep["left"]) == 1, rep)
    # the copy loop now installs the shipped file and records it as BrOS's
    b = w.install_shipped_binds()
    check("edited: bro_put installs the shipped binds.lua", b.returncode == 0
          and (w.hypr / "config/binds.lua").read_bytes() == (w.root / "hypr/config/binds.lua").read_bytes(), b.stderr)
    check("edited: and treats it as ours (manifest records it)",
          w.manifest_sha(w.hypr / "config/binds.lua") == sha((w.root / "hypr/config/binds.lua").read_bytes()))
    check("edited: no new .hyprbro-new beside it", not (w.hypr / "config/binds.lua.hyprbro-new").exists())
    w.upgrade()
    check("edited: second upgrade is a no-op", len(w.snapshots()) == 1
          and not (w.hypr / "local/carried-from-binds-2.lua").exists())
    data = json.loads(w.run("notice-data").stdout)
    kinds = sorted(c["kind"] for c in data["carried"])
    check("edited: notice data lists what was carried", kinds == ["line", "moved", "off"], kinds)
    check("edited: notice data lists what was left", len(data["left_for_you"]) == 1)
    status = w.run("status").stdout
    check("edited: status lists the carried and the left", "Carried over" in status and "Check these lines" in status and "Editor: SUPER + T -> SUPER + Y" in status, status)

    # the person's own saved key for the same slot wins over the edited binds.lua, and that is listed
    w2 = World(editions=EMPTY_EDITION).profile_12_0(binds_text=theirs)
    w2.upgrade()
    acts2 = w2.dump().get("actions", {})
    check("edited+saved: the saved key wins", acts2.get("apps.editor", {}).get("keys") == "SUPER + U", acts2)
    rep2 = json.loads((w2.snapshots()[0] / "carry-report.json").read_text())
    check("edited+saved: listed", [k["slot"] for k in rep2["kept_yours"]] == ["apps.editor"], rep2["kept_yours"])


def test_edited_binds_not_carried():
    # a file whose starting version BrOS does not know: kept where it is, reported once
    theirs = four_cases_text()
    w = World(editions=EMPTY_EDITION).profile_12_0(overrides=None, binds_text=theirs)
    man = w.state / "manifest" / "core.tsv"
    man.write_text(f"{'0' * 64}\tfile\t{w.hypr / 'config' / 'binds.lua'}\n")
    w.upgrade()
    check("unknown start: their file stays", (w.hypr / "config/binds.lua").read_text() == theirs)
    snaps = w.snapshots()
    rep = json.loads((snaps[0] / "carry-report.json").read_text()) if snaps else {}
    check("unknown start: reported as left", rep.get("error") and len(rep.get("left", [])) == 1, rep)
    check("unknown start: nothing carried", not (w.hypr / "local/carried-from-binds.lua").exists())
    w.upgrade()
    check("unknown start: reported once (no second snapshot)", len(w.snapshots()) == 1, w.snapshots())
    # a file that does not run under the sandbox: kept, whole file left
    broken = theirs + "\nlocal x = require('config.mine')\n"
    w2 = World(editions=EMPTY_EDITION).profile_12_0(binds_text=broken)
    w2.upgrade()
    check("errors: their file stays", (w2.hypr / "config/binds.lua").read_text() == broken)
    rep2 = json.loads((w2.snapshots()[0] / "carry-report.json").read_text())
    check("errors: the whole file is left with the error", rep2.get("error") and "require" in rep2["error"], rep2.get("error"))
    # untracked (no manifest record): never treated as fresh, never carried, reported
    w3 = World().profile_12_0(overrides=None, binds_text=theirs, record=False)
    w3.upgrade()
    check("untracked: not fresh (an existing profile: snapshotted, not just given a new file)", len(w3.snapshots()) == 1)
    check("untracked: their file stays for bro_put's own backup", (w3.hypr / "config/binds.lua").read_text() == theirs)


# ------------------------------------------------------------------------------------------------ interruptions
def test_interrupted():
    theirs = four_cases_text()
    for point in ("after-carried", "after-overrides", "after-move"):
        w = World().profile_12_0(binds_text=theirs)
        orig_over = w.overrides.read_bytes()
        r = w.upgrade(env={"HYPRBRO_SHORTCUTS_TEST_FAULT": f"{point}:kill"}, expect=None)
        check(f"power cut {point}: the process died there", r.returncode != 0)
        r = w.upgrade()
        check(f"power cut {point}: the next run recovers and finishes", r.returncode == 0 and "undid" in r.stdout, r.stdout)
        snaps = w.snapshots()
        states = [json.loads((s / "journal.json").read_text())["state"] for s in snaps]
        check(f"power cut {point}: one recovered, one done", sorted(states) == ["done", "recovered"], states)
        good = [s for s in snaps if json.loads((s / "journal.json").read_text())["state"] == "done"][0]
        check(f"power cut {point}: the finished snapshot holds the original overrides",
              (good / "shortcuts-overrides.lua").read_bytes() == orig_over)
        check(f"power cut {point}: their binds.lua kept exactly", (good / "config/binds.lua").read_text() == theirs)
        check(f"power cut {point}: one carried file, not two", (w.hypr / "local/carried-from-binds.lua").exists()
              and not (w.hypr / "local/carried-from-binds-2.lua").exists())
        d = w.dump()
        check(f"power cut {point}: edition 2 and the carried key", d.get("edition") == 2
              and d["actions"].get("apps.editor", {}).get("keys") == "SUPER + U", d.get("actions"))
        check(f"power cut {point}: no temporary file left", not list((w.hypr / "config").glob("*.shortcut-migrate-tmp")))
    # an error part way: everything as it was
    w = World().profile_12_0(binds_text=theirs)
    before = {p: p.read_bytes() for p in (w.hypr / "config").iterdir()} | {p: p.read_bytes() for p in (w.hypr / "local").iterdir()}
    r = w.upgrade(env={"HYPRBRO_SHORTCUTS_TEST_FAULT": "after-move:raise"})
    check("error: the install still succeeds", r.returncode == 0)
    after = {p: p.read_bytes() for p in (w.hypr / "config").iterdir()} | {p: p.read_bytes() for p in (w.hypr / "local").iterdir()}
    check("error: every file as it was", before == after, sorted(set(before) ^ set(after)))
    states = [json.loads((s / "journal.json").read_text())["state"] for s in w.snapshots()]
    check("error: the journal says rolled back", states == ["rolled-back"], states)
    check("error: recorded for bro shortcuts", (w.state / "shortcuts/last-error.json").exists())
    r = w.upgrade()
    check("error: the next update succeeds", r.returncode == 0 and not (w.state / "shortcuts/last-error.json").exists())


# ------------------------------------------------------------------------------------------------ a session afterwards
# Use the real release map and dispatchers with both original installation profiles.
COMPONENTS = "bouncer,kickflip,lingo,peaceout,topshelf"


def session(w):
    r = subprocess.run(["lua5.4", str(REPO / "hypr/test/shortcut_after_upgrade.lua"), str(REPO), str(w.hypr), str(w.state),
                        str(w.root / "hypr/config/shortcut-editions.json"), COMPONENTS],
                       capture_output=True, text=True, timeout=120,
                       env={"PATH": os.environ["PATH"], "HOME": str(w.dir / "home"),
                            "HYPRBRO_TEST_SANDBOX": os.environ.get("HYPRBRO_TEST_SANDBOX", "")})
    if r.returncode != 0:
        print("   session helper failed:", r.stderr[-800:])
        return {"live": {}, "rows": {}, "conflicts": [], "errors": ["helper failed"], "notices": []}
    doc = json.loads(r.stdout)
    for k in ("live", "rows"):
        if isinstance(doc.get(k), list):
            doc[k] = {}
    return doc


def test_session_after_upgrade():
    for name, fixture in (("12.0", "binds-v2026.12.0.lua"), ("12.1/12.2", "binds-v2026.12.1.lua")):
        w = World(editions=None, binds_fixture=fixture).profile_12_0(binds_text=four_cases_text(fixture))
        (w.hypr / "local/pad.lua").write_text('hl.bind("SUPER + S", hl.dsp.exec_cmd("my-pad"))\n')
        r = w.upgrade(components=COMPONENTS)
        check(f"{name} session: upgrade ok", r.returncode == 0, r.stderr)
        w.install_shipped_binds()
        s = session(w)
        live = s["live"]
        doubles = {k: v for k, v in live.items() if len(v) != 1}
        check(f"{name} session: one press, one dispatch on every key", not doubles, doubles)
        check(f"{name} session: no load errors", not s["errors"], s["errors"])
        rows = s["rows"]
        snap, = w.snapshots()
        check(f"{name} backup: original overrides", (snap / "shortcuts-overrides.lua").read_text() == V1_OVERRIDES)
        check(f"{name} backup: exact edited base", (snap / "config/binds.lua").read_text() == four_cases_text(fixture))
        check(f"{name} backup: exact local file", (snap / "local/my.lua").read_text() == LOCAL_FILE)
        check(f"{name} session: WordCraft", rows.get("apps.wordcraft") == "ALT + W" and not rows.get("apps.editor"))
        check(f"{name} session: old additions absent", not set(live).intersection(
              {"SUPER + U", "SUPER + B", "SUPER + K", "SUPER + ALT + I", "ALT + D", "SUPER + SHIFT + X"}))
        check(f"{name} session: disabled defaults reset", {"SUPER + P", "SUPER + J"} <= set(live) and "SUPER + W" not in live)
        check(f"{name} session: no old conflicts", not s["conflicts"], s["conflicts"])
        for key, area in (("SUPER + SHIFT + H", "hardware"), ("SUPER + T", "toggles"),
                          ("SUPER + S", "studio")):
            check(f"{name} session: {key} dispatches the real {area} launcher",
                  live.get(key) == [f'exec_cmd "$HOME/.local/bin/bro" {area}'], live.get(key))
        check(f"{name} session: Alt+I starts the browser", live.get("ALT + I") == ["exec_cmd firefox"])
        check(f"{name} session: Files moves to ALT + E", rows.get("apps.files") == "ALT + E", rows.get("apps.files"))
        check(f"{name} session: Calculator moves to ALT + C", rows.get("apps.calculator") == "ALT + C", rows.get("apps.calculator"))
        check(f"{name} session: Super+Z and Super+Shift+S are free", "SUPER + Z" not in live and "SUPER + SHIFT + S" not in live)
        check(f"{name} session: Super+Enter stays the terminal", rows.get("apps.terminal") == "SUPER + Return")
        check(f"{name} session: Super+G stays search", rows.get("search.web") == "SUPER + G")
        check(f"{name} session: Super+X stays quick controls", rows.get("quick_controls.open") == "SUPER + X")
        check(f"{name} session: the notice is queued once", len(s["notices"]) == 1, s["notices"])
        check(f"{name} session: Sys_Req copies a region (a key the old file lacked is not a deletion)",
              rows.get("capture.region_to_clipboard#sysrq") == "Sys_Req", rows.get("capture.region_to_clipboard#sysrq"))
        conflicts = w.state / "shortcuts/conflicts.json"
        conflicts.write_text(json.dumps({"edition": 2, "conflicts": s["conflicts"]}))
        status = w.run("status").stdout
        check(f"{name} status: says what happened and how to undo",
              "Studio" in status and "SUPER + S" in status and "additions are saved" in status
              and "bro use my old shortcuts" in status and "Carried over" not in status, status)
        w.run("notice")
        check(f"{name} notice: map and recovery", all(x in w.sent.read_text() for x in
              ("Super+S Studio", "Super+T Toggles", "Super+Shift+H Hardware", "Alt opens apps",
               "Super+?", "bro use my old shortcuts")))
        check(f"{name} full status: all app launchers and any unconverted lines", all(x in status for x in
              ("ALT + W", "ALT + I", "ALT + E", "ALT + C", "gaps_in", "config/binds.lua")), status)
        # An unrelated edit and a new bind in a mixed file must not revive old additions.
        (w.hypr / "local/my.lua").write_text('-- new monitor arrangement\n' + LOCAL_FILE +
                                             'hl.bind("SUPER + K", hl.dsp.exec_cmd("new-key"))\n')
        w.upgrade()
        later = session(w)["live"]
        check(f"{name} update: only new edits active", later.get("SUPER + K") == ["exec_cmd new-key"] and
              "SUPER + ALT + I" not in later and "SUPER + J" in later and len(w.snapshots()) == 1, later.get("SUPER + K"))
        (w.hypr / "local/my.lua").write_text(LOCAL_FILE)
        # going back: the classic map with everything of the person's, and no notice
        w.run("switch", "--to", "old")
        check(f"{name} status: the old map ignores stale conflicts",
              not json.loads(w.run("status", "--json").stdout)["displaced"])
        b = session(w)
        doubles = {k: v for k, v in b["live"].items() if len(v) != 1}
        check(f"{name} old: one press, one dispatch", not doubles, doubles)
        check(f"{name} old: Studio back on SUPER + SHIFT + X", b["rows"].get("studio.open") == "SUPER + SHIFT + X")
        check(f"{name} old: Super+Z is the shell settings again", b["rows"].get("shell.settings") == "SUPER + Z")
        check(f"{name} old: the person's SUPER + S still wins", b["live"].get("SUPER + S") == ["exec_cmd my-pad"])
        check(f"{name} old: the carried changes stay", b["rows"].get("apps.editor") == "SUPER + U" and "SUPER + W" not in b["live"])
        check(f"{name} old: Hardware has no key on the old map", "SUPER + SHIFT + H" not in b["live"])
        check(f"{name} old: local bind, local unbind, custom launchers and alias restored",
              b["live"].get("SUPER + ALT + I") == ["exec_cmd kitty"] and "SUPER + J" not in b["live"]
              and b["live"].get("ALT + D") == ["exec_cmd dolphin"] and b["live"].get("SUPER + K") == ["window.close"]
              and b["live"].get("SUPER + B") == ["exec_cmd firefox"] and "SUPER + P" not in b["live"])
        check(f"{name} old: no notice", b["notices"] == [], b["notices"])
        w.run("switch", "--to", "new")
        n = session(w)
        check(f"{name} new again: exact active map", n["live"] == live)
        for key, area in (("SUPER + SHIFT + H", "hardware"), ("SUPER + T", "toggles")):
            check(f"{name} new again: {area} back", n["live"].get(key) == [f'exec_cmd "$HOME/.local/bin/bro" {area}'])


def test_baseline_is_once():
    w = World(editions=None).profile_12_0()
    w.upgrade()
    w.install_shipped_binds()
    snap, = w.snapshots()
    # A fresh overlay save with no history still honors the independent
    # profile marker. Edits made on the two maps must not bleed across.
    newer = b'''return {
        version = 2, edition = 2, actions = { ["apps.editor"] = { keys = "SUPER + Y" } },
        added = { { uid="new", kind="app", keys="ALT + N", name="New", command="kitty" } },
    }\n'''
    w.overrides.write_bytes(newer)
    w.upgrade()
    live = session(w)["live"]
    check("repeat update keeps later edits and additions", "SUPER + Y" in live and
          live.get("ALT + N") == ["exec_cmd kitty"] and "ALT + W" in live)
    check("history-free overlay cannot revive archived local shortcuts",
          "SUPER + ALT + I" not in live and "SUPER + J" in live and "ALT + D" not in live)
    w.run("switch", "--to", "old")
    old = w.overrides.read_bytes().replace(b"    actions = {\n",
          b'    actions = {\n        ["apps.calculator"] = { disabled = true },\n', 1)
    w.overrides.write_bytes(old)
    w.upgrade()
    live = session(w)["live"]
    check("repeat install after Undo leaves old choices active", "SUPER + C" not in live
          and "ALT + N" not in live and "ALT + D" in live and "SUPER + ALT + I" in live)
    w.run("switch", "--to", "new")
    check("switch back restores the newer overlay byte for byte", w.overrides.read_bytes() == newer)
    w.run("switch", "--to", "old")
    check("a second Undo restores the amended old map", w.overrides.read_bytes() == old)
    w.run("switch", "--to", "new")
    check("the original recovery copy never changes", w.snapshots() == [snap] and
          (snap / "shortcuts-overrides.lua").read_text() == V1_OVERRIDES)

    # A person may have reinstalled with just their local folder intact.
    w = World(editions=None)
    (w.hypr / "local").mkdir(parents=True)
    (w.hypr / "config").mkdir()
    (w.hypr / "local" / "my.lua").write_text(LOCAL_FILE)
    w.upgrade()
    w.install_shipped_binds()
    check("local-only upgrade sets aside earlier additions", len(w.snapshots()) == 1 and
          "SUPER + ALT + I" not in session(w)["live"])
    w.run("switch", "--to", "old")
    check("local-only Undo restores those additions", "SUPER + ALT + I" in session(w)["live"])


def test_keep_private_files():
    w = World().profile_12_0()
    w.overrides.chmod(0o600)
    temp = w.overrides.with_name(w.overrides.name + ".shortcut-migrate-tmp")
    temp.write_text("someone else's file")
    w.upgrade()
    check("private settings stay private", w.overrides.stat().st_mode & 0o777 == 0o600)
    check("private backups cannot be browsed by another user", w.snapshots()[0].stat().st_mode & 0o077 == 0)
    check("a lookalike temporary file is kept", temp.read_text() == "someone else's file")
    w.run("switch", "--to", "old")
    check("private settings stay private after undo", w.overrides.stat().st_mode & 0o777 == 0o600)

    x = World().profile_12_0()
    external = x.dir / "hand-kept.lua"
    x.overrides.rename(external)
    x.overrides.symlink_to(external)
    check("a linked profile is left alone", x.upgrade().returncode == 0 and x.overrides.is_symlink()
          and external.read_text() == V1_OVERRIDES and not x.snapshots())

    y = World().profile_12_0()
    y.upgrade()
    current = y.overrides.read_bytes()
    old = y.snapshots()[0] / "converted-edition-1.lua"
    old.write_text("return {")
    check("a broken previous map cannot replace a working one",
          y.run("switch", "--to", "old", expect=1).returncode == 1 and y.overrides.read_bytes() == current)

    z = World().profile_12_0()
    z.upgrade()
    current = b"return { -- editing"
    z.overrides.write_bytes(current)
    check("an unfinished edit is not discarded by undo",
          z.run("switch", "--to", "old", expect=1).returncode == 1 and z.overrides.read_bytes() == current)


def test_notice_delivery():
    sys.path.insert(0, str(REPO / "core/lib/notices"))
    sys.path.insert(0, str(REPO / "core/lib"))
    from model import Event, friendly
    from shortcut_migrate import notice_text
    raw = notice_text({"reset_personal": True})
    card = friendly(Event.load(Event("shortcuts", "info", raw).packet()))
    check("the actual baseline notice survives the sender and plain-card limit",
          card.title == "Your shortcuts moved" and all(hint in card.step for hint in (
              "Super+S Studio", "Super+T Toggles", "Super+Shift+H Hardware", "Alt opens apps",
              "Super+?", "bro use my old shortcuts")), card)
    for n in (0, 1, 2, 100):
        raw = notice_text({"kept_yours": [{}] * n})
        event = Event("shortcuts", "info", raw)
        card = friendly(Event.load(event.packet()))
        check("notice has a short title and a way back", card.source == "Shortcuts" and
              card.title == "The default shortcuts changed" and "bro use my old shortcuts" in card.step, card)
        check("notice counts only saved choices", ("Kept" not in raw if not n else
              f"Kept {n} custom shortcut{'s' if n > 1 else ''}." in raw), raw)


def test_intervening_edit():
    for point in ("after-overrides", "after-move"):
        for overrides in (V1_OVERRIDES, None):
            w = World().profile_12_0(overrides=overrides, binds_text=four_cases_text())
            w.upgrade(env={"HYPRBRO_SHORTCUTS_TEST_FAULT": point + ":kill"}, expect=9)
            newer = w.overrides.read_bytes() + b"-- an edit made before the next attempt\n"
            w.overrides.write_bytes(newer)
            r = w.upgrade()
            check("recovery keeps later edits", "kept the changes" in r.stdout and w.overrides.read_bytes() == newer, r)
            snap = w.snapshots()[0]
            check("recovery still keeps the original binds", (snap / "config/binds.lua").read_text() == four_cases_text())
            check("recovery completed", json.loads((snap / "journal.json").read_text())["state"] == "done")
            w.install_shipped_binds()
            w.upgrade()
            check("the following upgrade is clean", len(w.snapshots()) == 1 and w.overrides.read_bytes() == newer
                  and not json.loads(w.run("status", "--json").stdout)["error"])
            w.run("switch", "--to", "old")
            check("map remains reversible", w.dump().get("edition") == 1)
            w.run("switch", "--to", "new")
            check("reapplying preserves the intervening edit exactly", w.overrides.read_bytes() == newer)

    w = World().profile_12_0(binds_text=four_cases_text())
    w.upgrade(env={"HYPRBRO_SHORTCUTS_TEST_FAULT": "after-move:kill"}, expect=9)
    converted = w.overrides.read_bytes()
    w.overrides.write_bytes(b"bad later edit")
    w.upgrade()
    check("a broken later edit is left intact and explained", w.overrides.read_bytes() == b"bad later edit"
          and "changed since" in w.run("status").stdout)
    w.install_shipped_binds()
    w.overrides.write_bytes(converted + b"-- fixed\n")
    w.upgrade()
    check("a repaired file lets the update finish", not json.loads(w.run("status", "--json").stdout)["error"])


def test_actual_install_hook():
    """Exercise the real copy loop and manifest, including cases where conversion defers to the old map."""
    def apply_hook(w, adopt=False):
        env = {"PATH": os.environ["PATH"], "HOME": str(w.dir / "home"), "HYPRBRO_ROOT": str(w.root),
               "HYPRBRO_REPO": str(w.root), "HYPRBRO_NO_LIVE": "1", "HYPRBRO_NO_SYSTEMCTL": "1",
               "HYPRBRO_TEST_SANDBOX": str(w.dir), "LANG": "C.UTF-8", "HYPRBRO_ADOPT": str(int(adopt))}
        r = subprocess.run(["bash", str(REPO / "core/hooks/install")], capture_output=True, text=True,
                           env=env, timeout=60)
        check("hook: install succeeds", r.returncode == 0, r.stderr[-300:])
        r.check_returncode()

    fixture = "binds-v2026.12.1.lua"
    for case in ("fresh", "inherited", "edited", "untracked", "unknown", "custom", "linked", "sidecar",
                 "broken", "adopt"):
        w = World(binds_fixture=fixture)
        (w.dir / "home").mkdir()
        for f in ("core/lib", "core/customize", "core/session", "core/base", "bin", "hardware", "hypr/scripts",
                  "hypr/shaders", "hypr/search.toml", "hypr/xdph.conf", "hypr/hyprbro.lua", "hypr/local-template"):
            (w.root / f).symlink_to(REPO / f)
        cfg = w.root / "hypr/config"
        for src in (REPO / "hypr/config").iterdir():
            if not (cfg / src.name).exists():
                (cfg / src.name).symlink_to(src)
        if case != "fresh":
            w.profile_12_0(record=case != "untracked",
                           binds_text=None if case in ("inherited", "linked", "broken") else four_cases_text(fixture))
        base = w.hypr / "config/binds.lua"
        beside = base.with_name("binds.lua.hyprbro-new")
        target = w.dir / "personal"
        if case == "linked":
            base.rename(target)
            base.symlink_to(target)
        elif case == "sidecar":
            target.write_bytes(b"keep this")
            beside.symlink_to(target)
        elif case == "broken":
            w.overrides.write_text("return { oops\n")
        elif case == "edited":
            beside.write_text("stale\n")
        elif case == "unknown":
            man = w.state / "manifest/core.tsv"
            man.write_text("b" * 64 + man.read_text()[64:])
        elif case == "custom":
            with base.open("a") as f:
                f.write("\nlocal mine = require('config.mine')\n")

        previous = base.read_bytes() if base.exists() else None
        old_keys = w.overrides.read_bytes() if w.overrides.exists() else None
        old_receipt = w.manifest_sha(base) if previous is not None else None
        shipped = (cfg / "binds.lua").read_bytes()
        apply_hook(w, case == "adopt")
        first = w.overrides.read_bytes()
        snaps = w.snapshots()
        if case in ("edited", "untracked", "custom", "linked", "broken"):
            apply_hook(w)
            check(f"hook {case}: repeated install is stable", snaps == w.snapshots() and first == w.overrides.read_bytes())
        if case in ("fresh", "inherited", "edited"):
            check(f"hook {case}: installed and recorded", base.read_bytes() == shipped and
                  w.manifest_sha(base) == sha(shipped) and not beside.exists())
            check(f"hook {case}: correct map", w.dump().get("edition") == 2)
            check(f"hook {case}: snapshot count", len(snaps) == int(case != "fresh"))
            if case == "fresh":
                home = w.dir / "home"
                for app in ("org.kde.dolphin", "mine"):
                    (home / f".local/share/applications/{app}.desktop").write_text("[Desktop Entry]\nExec=sleep\n")
                query = lambda: subprocess.run(
                    ["xdg-mime", "query", "default", "inode/directory"], capture_output=True, text=True,
                    env={"PATH": os.environ["PATH"], "HOME": str(home), "XDG_CURRENT_DESKTOP": "Hyprland"}).stdout.strip()
                check("hook fresh: folders open in Files", query() == "org.kde.dolphin.desktop", query())
                (home / ".config/mimeapps.list").write_text("[Default Applications]\ninode/directory=mine.desktop\n")
                check("hook fresh: the person's own choice wins", query() == "mine.desktop", query())
            if case == "edited":
                check("hook edited: exact previous base and sidecar saved", (snaps[0] / "config/binds.lua").read_bytes()
                      == previous and (snaps[0] / "config/binds.lua.hyprbro-new").read_bytes() == b"stale\n")
                check("hook edited: only one launcher", len(list((w.hypr / "local").glob("carried-from-binds*.lua"))) == 1)
            continue
        check(f"hook {case}: active file and receipt intact", previous == base.read_bytes() and
              old_receipt == w.manifest_sha(base))
        if case in ("unknown", "untracked", "custom"):
            data = json.loads(w.run("status", "--json").stdout)
            check(f"hook {case}: no fictitious map change", data["edition"] == 1 and data["left_for_you"] and
                  not data["moved"] and not data["how_back"] and len(snaps) == 1 and
                  not (snaps[0] / "pending-notice.json").exists())
        else:
            check(f"hook {case}: untouched files", first == old_keys and not snaps and
                  not (w.hypr / "config/shortcut-editions.json").exists())
        if case == "sidecar":
            check("hook: sidecar link and target intact", beside.is_symlink() and target.read_bytes() == b"keep this")
        elif case == "adopt":
            check("hook: no updates when adopting", not beside.exists() and not (w.state / "shortcuts").exists())
        else:
            check(f"hook {case}: candidate offered separately", beside.read_bytes() == shipped)
        if case == "linked":
            check("hook: linked base kept as a link", base.is_symlink() and target.read_bytes() == previous)
        if case == "broken":
            w.overrides.write_text(V1_OVERRIDES)
            apply_hook(w)
            check("hook: repaired profile can advance", w.dump().get("edition") == 2 and
                  base.read_bytes() == shipped and not (w.state / "shortcuts/last-error.json").exists())



def main():
    for t in (test_workbench_undo, test_later_shortcuts, test_fresh, test_12_0_profile_round_trip, test_empty_edition, test_broken_overrides,
              test_edited_binds, test_edited_binds_not_carried, test_interrupted, test_session_after_upgrade,
              test_baseline_is_once, test_keep_private_files, test_intervening_edit, test_notice_delivery, test_actual_install_hook):
        try:
            t()
        except Exception as e:  # a crash in one test is a failure, not the end of the run
            import traceback
            traceback.print_exc()
            check(f"{t.__name__} crashed", False, e)
    print(f"t_shortcut_migrate: {PASS} ok, {FAIL} FAIL")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
