"""One-shot offline successor. Invoked only on a verified trial root and home."""
import hashlib
import json
import os
from pathlib import Path
import pwd
import secrets
import shutil
import subprocess
import sys
import tarfile
import tempfile

HERE = Path(__file__).resolve().parent
STATE = Path("/var/lib/bros-fixed-release")
DATA = "core/update/fixed-release-data"


def check(value):
    if not value:
        raise ValueError("The new system and desktop did not match. Restart to use your previous system.")


def candidate(data):
    return {"tag": data["tag"], "commit": data["media_commit"], "tag_object": data["tag_object"]}


def successor(previous, data, manifest, config_hash):
    base = previous["authorization"]
    check(previous["phase"] == "active" and base["commit"] == data["commit"] and
          base["channel"] == "stable" and manifest.get("root_hooks") is True)
    pending = {key: base[key] for key in ("channel", "selected", "factory") if key in base}
    pending.update(tag=data["tag"], commit=data["advancing"], sequence=manifest["sequence"],
                   recovery=secrets.token_hex(32), pacman_conf_sha256=config_hash, predecessor=base["commit"])
    # The entire sibling pair is the rollback point. No Snapper number is
    # invented here and no package-level undo is advertised for this repair.
    return {"authorization": pending, "base": base, "plan": {"recovery": pending["recovery"],
            "predecessor": base["commit"], "uid": data["uid"], "snapshot": None}}


def verify_after(previous, current, data, installed):
    auth = current["authorization"]
    check(current["phase"] == "active" and auth["commit"] == data["advancing"] and
          auth["tag"] == data["tag"] and auth["predecessor"] == data["commit"] and
          current["previous"] == previous and not current.get("set_aside_packages") and
          {row["name"]: (row["version"], row["arch"]) for row in current["after"]} == installed)
    before = {row["name"] for row in current["before"]}
    stock = {row["name"] for row in previous["after"]} - set(previous.get("carried_packages", ()))
    check((before - stock) <= installed.keys() and not any(
        row["name"].startswith(("linux-", "limine", "bros-limine", "mkinitcpio")) for row in current["additions"]))


def adopted(home):
    summary = home / ".local/state/hyprbro/installed.json"
    if not summary.exists() or json.loads(summary.read_bytes()).get("adopt") is not True:
        return None
    folder = home / ".config/hypr/config"
    check(folder.is_dir())
    paths = [folder, *folder.rglob("*"), home / ".local/state/hyprbro/shortcuts/profile.json"]
    result = {}
    for path in paths:
        if path.is_symlink():
            result[str(path)] = ("link", os.readlink(path))
        elif path.is_file():
            with path.open("rb") as stream:
                result[str(path)] = ("file", hashlib.file_digest(stream, "sha256").hexdigest())
    return result


def user_install(u, ident, components, extra):
    keep = adopted(u.HOME)
    if keep is None:
        u.install(ident, components, user_only=True, extra=extra)
    else:
        u.shell(u.RELEASE / ident, "install", "--adopt", "--restart", "--no-root", "--no-packages",
                "--yes", "--only", ",".join(components), no_new_privs=True, extra=extra)
        check(adopted(u.HOME) == keep)


def restore_desktop(u, data):
    """Undo the interrupted desktop in the isolated home, before a successor."""
    repair = data["recover"]
    args = (repair["number"], "apply", data["commit"], repair["attempted"], repair["tag"])
    keep = adopted(u.HOME)
    u.prepare_promotion_desktop(*args)
    with u.lock(u.HOME):
        record = u.read(u.RECORD, {})
        pending = u.promotion_desktop_pending(record, *args)
        check(pending["old"]["id"] == data["desktop"] == u.active_id() and
              u.local_head() == u.active_commit() == data["commit"])
        u.recover(record, system_restored=True, desktop_prepared=True)
        restored = u.read(u.RECORD, {})
        check(not restored.get("pending") and restored["current"]["commit"] == data["commit"]
              and u.ready() == (data["desktop"], data["commit"]) and adopted(u.HOME) == keep)


def desktop(data, lib):
    """Only unprivileged code may enter the account's Git repository."""
    check(os.geteuid() == data["uid"] >= 1000)
    sys.path.insert(0, str(lib))
    import update as u
    if sys.argv[1:] == ["restore"]:
        return restore_desktop(u, data)
    wanted, old = candidate(data), data["commit"]
    with u.lock(u.HOME):
        record = u.read(u.RECORD, {})
        before = record["current"]
        check(not record.get("pending") and before["commit"] == old and
              u.ready() == (data["desktop"], old))
        ref = "refs/hyprbro/fixed-baseline/" + wanted["commit"]
        u.git("-c", "protocol.file.allow=always", "fetch", "--no-tags", "--no-write-fetch-head",
              str(HERE / "release.bundle"), f"refs/tags/{wanted['tag']}:{ref}")
        check(u.git("rev-parse", ref).stdout.strip() == wanted["tag_object"] and
              u.git("rev-parse", ref + "^{commit}").stdout.strip() == wanted["commit"])
        ident = u.stage(wanted["commit"], data["desktop"])
        check(ident == wanted["commit"])
        u.verify_release_snapshot(ident)
        tree = u.RELEASE / ident
        components = u.installed_components()
        u.check_tree(tree, components)
        waiting = u.component_plan(tree, components, system_applied=True)
        components += list(waiting)
        extra = {"HYPRBRO_UPDATE_MEDIA": "1", "HYPRBRO_SHOWOFF_NO_FETCH": "1",
                 "HYPRBRO_SHOWOFF_ARCHIVE": str(HERE / "showoff-assets.tar")}
        if waiting:
            activation = u.start_component_activation(ident, waiting)
            extra["HYPRBRO_UPDATE_COMPONENT_INSTANCE"] = activation["adding_instance"]
        u.git("update-ref", "refs/hyprbro/previous", old)
        u.checkout(ident)
        user_install(u, ident, components, extra)
        new = wanted | {"id": ident, "managed": u.managed_paths(components)}
        if waiting:
            u.record_component_activation(new, activation, u.completed_component_instances(waiting))
        u.flip(ident, data["desktop"])
        u.refresh(fixed_desktop=True)
        u.flush_desktop()
        u.save(u.RECORD, {"current": new})
        check(u.ready() == (ident, ident) and u.read(u.RECORD, {})["current"] == new)


def install(data, work):
    # Reauthenticate first. The installer only copied the files while offline.
    sys.path.insert(0, str(HERE))
    import fixed_release_trust as trust
    commit = data["media_commit"]
    with trust.directory(HERE) as fd:
        trust.authenticate_tag(work, fd, candidate(data))
    check(trust.git(work, "rev-parse", "refs/tags/" + data["tag"]).decode().strip() == data["tag_object"])
    runtime = work / "runtime"
    runtime.mkdir()
    with tempfile.TemporaryFile(dir=work) as archive:
        archive.write(trust.git(work, "archive", "--format=tar", commit, "core/lib", "core/libexec"))
        archive.seek(0)
        with tarfile.open(fileobj=archive) as stream:
            stream.extractall(runtime, filter="data")
    lib = runtime / "core/lib"
    # Give the account only the signed desktop controller, never the root
    # helper's private work directory or recovery metadata.
    public = HERE / "controller"
    public.mkdir(mode=0o755)
    shutil.copytree(lib, public / "lib")
    if data.get("recover"):
        account_install(data, "restore")
        if data["advancing"] == data["commit"]:
            return
    check(commit == data["advancing"])
    sys.path.insert(0, str(lib))
    import fixed_release as fixed
    import fixed_release_apply as apply
    import fixed_release_recovery as recovery
    from fixed_release_adopter import inventory
    from fixed_release_alpm import Transaction

    previous = recovery.read(STATE / "journal.json")
    manifest = fixed.load_json(trust.git(work, "show", commit + ":core/update/fixed-release.json"))
    spec = successor(previous, data, manifest, trust.digest(Path("/etc/pacman.conf")))
    fixed.validate_successor(previous, spec["authorization"], manifest)
    profile = fixed.select_manifest(manifest, spec["base"]["selected"], spec["base"].get("factory"))
    stage = work / "stage"
    stage.mkdir(mode=0o700)
    (work / "release.bundle").rename(stage / "release.bundle")
    for name, limit in (("lock.json", 8 << 20), ("bros-qoopa.pkg.tar.zst", fixed.QOOPA_LIMIT)):
        trust.write_blob(work, commit, f"{DATA}/{name}", stage / name, limit)
    for origin in profile["databases"]:
        check(origin in fixed.ORIGINS)
        source = fixed.profile_db_path(profile, origin)
        trust.write_blob(work, commit, f"{DATA}/{source}", stage / f"{origin}.db", 16 << 20)
    routes = apply.signed_app_routes(work, commit)
    check(routes and os.environ.get("BROS_FIXED_RELEASE_OFFLINE") == "1")
    with routes["legacy_guard"](Path("/")):
        apply.apply(stage, successor=spec, app_routes=routes)
    journal = recovery.read(STATE / "journal.json")
    with Transaction(Path("/"), Path("/var/lib/pacman"), STATE / "alpm.log") as transaction:
        verify_after(previous, journal, data, inventory(transaction.installed()))
    signed = apply.install_signed_root(work, commit, data["uid"], keep_boot=True)
    apply.install_signed_runtime(signed)
    apply.record(STATE / "journal.json", journal | {"root_hooks": True,
                 "active_evidence": recovery.active_evidence(Path("/")), "post_boot": recovery.boot_evidence(Path("/"))})
    account_install(data, "desktop")


def account_install(data, action):
    account = pwd.getpwuid(data["uid"])
    check(account.pw_name == data["user"] and account.pw_dir == "/home/" + data["user"])
    home = Path(account.pw_dir)
    env = {"PATH": "/usr/bin", "HOME": str(home), "USER": account.pw_name, "LOGNAME": account.pw_name,
           "LC_ALL": "C.UTF-8", "HYPRBRO_NO_SYSTEMCTL": "1", "HYPRBRO_SHOWOFF_NO_FETCH": "1",
           "HYPRBRO_REPO": str(home / ".local/src/hyprbro"),
           "HYPRBRO_ROOT": str(home / ".local/lib/hyprbro/release/current"),
           "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_NO_LAZY_FETCH": "1"}
    subprocess.run(["/usr/bin/setpriv", "--no-new-privs", "--", "/usr/bin/python3", "-IB",
                    HERE / "advance.py", action], input=json.dumps(data), text=True,
                   user=account.pw_uid, group=account.pw_gid, extra_groups=[], env=env, cwd=home, check=True)


def main(data):
    check(os.geteuid() == 0 and data["phase"] == "trial" and data["uid"] >= 1000)
    with tempfile.TemporaryDirectory(dir=STATE, prefix="keep-") as temp:
        install(data, Path(temp))


if __name__ == "__main__":
    check(sys.argv[1:] in (["desktop"], ["restore"]) and os.geteuid() != 0)
    desktop(json.load(sys.stdin), HERE / "controller/lib")
