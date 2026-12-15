"""Initialize a signed system generation on a freshly erased BrOS install."""
from contextlib import nullcontext
import os
from pathlib import Path
import pwd
import secrets
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))

from fixed_release import (closure, expected, git, house_rows, load_json, match_profile, profile_db_path,
                           profile_lock, require, select_manifest, write_blob)
from fixed_release_adopter import inventory
from fixed_release_alpm import Transaction
from fixed_release_apply import (apply, digest, install_signed_root, install_signed_runtime, owned, owned_tree,
                                 record, signed_app_routes, sync_dir, verify_generation)
from fixed_release_recovery import (active_evidence, boot_evidence, boot_evidence_matches,
                                    loader_checkpoint, verify_root_hook_boot)


STATE = Path("/var/lib/bros-fixed-release")
REPOS = Path("/var/lib/bros-fixed-repos")
RUNTIME = Path("/usr/lib/bros/fixed-release")
DATABASE = Path("/var/lib/pacman")
CONFIG = Path("/etc/pacman.conf")
MEDIA = Path("/var/lib/bros-install")
MANIFEST = "core/update/fixed-release.json"
DATA = "core/update/fixed-release-data"


def package_setup(work, anchor, candidate, policy):
    import update

    for path, mode in ((STATE, 0o700), (REPOS, 0o755), (RUNTIME.parent, 0o755)):
        path.mkdir(mode=mode, exist_ok=True)
        owned(owned_tree(path), private=path == STATE)
    pending_path = STATE / "pending.json"
    bootstrap_path = STATE / "factory-bootstrap.json"
    stage = work / "initial-stage"
    stage.mkdir(mode=0o700)
    update.REPO = work
    update.pack_desktop_tag(candidate, stage / "release.bundle")
    commit = candidate["commit"]
    for name, limit in (("lock.json", 8 * 1024**2), ("bros-qoopa.pkg.tar.zst", 128 * 1024**2)):
        write_blob(work, commit, f"{DATA}/{name}", stage / name, limit)
    lock = load_json((stage / "lock.json").read_bytes())
    bound = {"tag": candidate["tag"], "commit": commit, "sequence": policy["sequence"]}
    if bootstrap_path.exists():
        bootstrap = load_json(owned(bootstrap_path, private=True, file=True).read_bytes())
        require(bootstrap["candidate"] == candidate, "The installed factory release changed during first boot.")
        pending = bootstrap["pending"]
        journal = STATE / "journal.json"
        if journal.exists():
            require(load_json(owned(journal, private=True, file=True).read_bytes())["phase"] == "active",
                    "First boot was interrupted while setting up system packages. Reinstall from the BrOS image.")
    else:
        require(not (STATE / "journal.json").exists() and not pending_path.exists(),
                "BrOS cannot prepare an existing system as a fresh factory generation.")
        with Transaction(Path("/"), DATABASE, STATE / "factory-alpm.log") as transaction:
            actual = inventory(transaction.installed())
            variant = match_profile(policy, lock, None, actual, transaction=transaction)
            selected = variant["selected"]
            wanted = expected(profile_lock(lock, variant), selected)
            # The sealed stock image plus Welcome archive can contain reviewed
            # Lexar extras which are not part of the regular base lock.
            lexar = policy.get("lexar_welcome", {}).get("evidence", {}).get("packages", {})
            permitted = {name: (row["version"], row["arch"]) for name, row in lexar.items()}
            require(actual == wanted | {name: value for name, value in permitted.items() if name in actual},
                    "The factory package inventory differs from the signed stock profile.")
        require("welcome" in selected, "The BrOS factory image needs the signed Welcome profile.")
        pending = bound | {"channel": "stable", "selected": selected, "recovery": secrets.token_hex(32),
                           "pacman_conf_sha256": digest(CONFIG)}
        record(bootstrap_path, {"candidate": candidate, "pending": pending})
    require(all(pending.get(key) == value for key, value in bound.items()),
            "The authorized factory release differs from the signed release on the installer.")
    variant = select_manifest(policy, pending["selected"])
    selected_packages = closure(profile_lock(lock, variant), variant)
    require(all(entry["package"]["name"] in selected_packages for entry in house_rows(variant).values()),
            "The selected factory profile misses a house package in this installer.")
    for origin in variant["databases"]:
        path = profile_db_path(variant, origin)
        write_blob(work, commit, f"{DATA}/{path}", stage / f"{origin}.db", 16 * 1024**2)
    record(STATE / "policy.json", {"minimum_sequence": policy["sequence"]})
    record(pending_path, pending)
    routes = signed_app_routes(work, commit)
    os.environ["BROS_FIXED_RELEASE_OFFLINE"] = "1"
    with routes["legacy_guard"](Path("/")) if routes else nullcontext():
        print(apply(stage, anchor=anchor.read_text(), app_routes=routes), flush=True)
    # Publish the verified tools so the unprivileged install observes the
    # same package freeze. First boot only enables login after finish().
    RUNTIME.mkdir(mode=0o755, exist_ok=True)
    install_signed_runtime(work / "runtime")


def finish(work, candidate, uid):
    pending_path = STATE / "pending.json"
    path = STATE / "journal.json"
    journal = load_json(owned(path, private=True, file=True).read_bytes())
    auth = journal["authorization"]
    require(journal["phase"] == "active" and (auth["tag"], auth["commit"]) == (candidate["tag"], candidate["commit"]),
            "BrOS could not verify the active factory package generation.")
    verify_generation(REPOS / journal["generation"], journal["files"], CONFIG, DATABASE / "sync")
    with Transaction(Path("/"), DATABASE, STATE / "factory-alpm.log") as transaction:
        require(inventory(transaction.installed()) == inventory(journal["after"]),
                "The installed factory packages differ from the signed generation.")
    root = Path("/")
    before_path = STATE / "factory-boot-before.json"
    observed = boot_evidence(root)
    if journal.get("root_hooks"):
        require(boot_evidence_matches(observed, journal["post_boot"])
                and active_evidence(root) == journal["active_evidence"],
                "BrOS cannot verify the completed system and boot files from first login.")
    else:
        if not before_path.exists():
            record(before_path, {"boot": observed, "enrollment": loader_checkpoint(root / "boot")})
        checkpoint = load_json(owned(before_path, private=True, file=True).read_bytes())
        before, enrollment = checkpoint["boot"], checkpoint["enrollment"]
        require(before["boot_id"] == observed["boot_id"],
                "First boot was interrupted while configuring boot files. Reinstall from the BrOS image.")
        install_signed_root(work, candidate["commit"], uid, repair_enrollment=enrollment["stale_raw"])
        verify_root_hook_boot(root, before, verifier=Path("/usr/bin/sbverify"), loader_enrollment=enrollment)
        os.sync()
        record(path, journal | {"root_hooks": True, "post_boot": boot_evidence(root),
                                "active_evidence": active_evidence(root)})
    pending_path.unlink(missing_ok=True)
    before_path.unlink(missing_ok=True)
    sync_dir(STATE)


def seed_desktop(tag, commit, tag_object):
    """Run as the new desktop account. No privileged code reads this record."""
    import update

    require(os.geteuid() != 0, "Run factory desktop setup as the desktop account.")
    ident, active = update.ready()
    require(active == commit and update.git("rev-parse", f"refs/tags/{tag}").stdout.strip() == tag_object,
            "The factory desktop does not match the verified BrOS release.")
    update.require_trust()
    candidate = update.verify_candidate(update.git, tag_object, tag, f"refs/tags/{tag}")
    require(candidate["commit"] == commit, "The factory desktop did not authenticate the expected tag.")
    with update.lock(update.HOME):
        current = {"id": ident, "commit": commit, "tag": tag, "tag_object": tag_object}
        prior = update.read(update.RECORD, {"current": current})
        require(prior == {"current": current}, "The desktop already has an update history.")
        update.git("update-ref", f"refs/hyprbro/fixed-baseline/{commit}", tag_object)
        update.save(update.RECORD, {"current": current})


def main(args):
    if len(args) == 4 and args[0] == "seed-desktop":
        seed_desktop(*args[1:])
        return
    require(len(args) == 7 and os.geteuid() == 0 and args[0] in {"packages", "finish"}
            and not (MEDIA / "desktop-ready").exists(), "Run BrOS factory setup before first login.")
    phase, workspace, key, tag, commit, tag_object, uid = args
    work, anchor = Path(workspace), Path(key)
    owned(owned_tree(work), private=True)
    require(Path(__file__) == work / "runtime/core/lib/fixed_release_factory.py"
            and uid.isascii() and uid.isdigit() and int(uid) >= 1000
            and pwd.getpwuid(int(uid)).pw_name == (MEDIA / "account").read_text().strip(),
            "BrOS could not authenticate the factory workspace and desktop account.")
    candidate = {"tag": tag, "commit": commit, "tag_object": tag_object}
    if phase == "packages":
        policy = load_json(git(work, "show", f"{commit}:{MANIFEST}"))
        require(policy.get("root_hooks") is True and bool(house_rows(policy)), "This is not a house-package release.")
        package_setup(work, anchor, candidate, policy)
    else:
        finish(work, candidate, int(uid))


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except (OSError, ValueError, KeyError) as error:
        sys.exit(str(error))
