"""Cut an approved publisher tree and retain enough state to resume safely."""
from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tarfile
import tempfile

import release_limits as limits
from update import (OID, ORIGIN_FILE, REPO, STATE, TRUST, UpdateError, git, lock, pack_desktop_tag, package_manifest, read,
                    release_source_migration, release_version, remote_git, run, save, signed_origin, write)
from fixed_release import (HOUSE_DIRECTORY, OLDEST_BASE, STOCK_COMPOSITOR, check_boot_signer_files, house_rows,
                           package_blob)
from fixed_release_adopter import load_json

SHA = re.compile(r"[0-9a-f]{64}")
NAME = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._+-]{0,127}")
SOURCE = re.compile(r"https://github\.com/([a-zA-Z0-9-]+/[a-zA-Z0-9._-]+)\.git")
PREFIX = "https://github.com/"
BRANCH = "refs/heads/main"
PUBLISH_PINS = "core/update/publish-assets.json"
MAX_JSON = 1024**2
CHUNK = 1024**2
RELEASE_CHECKS = ["pinbuilds", "kickflip", "fluid"]


def insist(condition, message):
    if not condition:
        raise UpdateError(message)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def blob(head, path, *, limit=MAX_JSON):
    revision = f"{head}:{path}"
    mode = git("ls-tree", head, "--", path).stdout
    if not mode:
        return None
    insist(mode.startswith(("100644 blob ", "100755 blob ")), f"Expected a regular Git file at {path}.")
    size = int(git("cat-file", "-s", revision).stdout)
    insist(0 < size <= limit, f"The publisher's {path} has an invalid size.")
    contents = git("show", revision).stdout
    oid = mode.split("\t", 1)[0].split()[-1]
    raw = contents.encode()
    object_digest = hashlib.new("sha1" if len(oid) == 40 else "sha256", f"blob {size}\0".encode() + raw)
    insist(object_digest.hexdigest() == oid, f"The publisher's {path} is not canonical UTF-8 text.")
    return contents


def checked_json(path):
    with path.open("rb") as stream:
        raw = stream.read(MAX_JSON + 1)
    insist(len(raw) <= MAX_JSON, f"{path} is too large.")
    return json.loads(raw), digest(raw)


def valid_hash(value, pattern):
    return isinstance(value, str) and bool(pattern.fullmatch(value))


def file_matches(path, asset):
    with path.open("rb") as stream:
        details = os.fstat(stream.fileno())
        return (stat.S_ISREG(details.st_mode) and details.st_size == asset["size"]
                and hashlib.file_digest(stream, "sha256").hexdigest() == asset["sha256"])


def artifact(name, sha256, source, tag, size, *, upload):
    insist(valid_hash(name, NAME) and valid_hash(sha256, SHA), "An attachment pin is invalid.")
    insist(type(size) is int and 0 < size <= 2 * 1024**3, f"{name} has an invalid size.")
    return {"name": name, "sha256": sha256, "size": size, "upload": upload,
            "url": f"{source.removesuffix('.git')}/releases/download/{tag}/{name}"}


def house_artifacts(head):
    manifest = blob(head, "core/update/fixed-release.json", limit=65536)
    # Every shipped fork must have its matching source on this release.
    attached = blob(head, PUBLISH_PINS)
    attached = {row.get("name"): row for row in json.loads(attached) if isinstance(row, dict)} if attached else {}
    pins = {}
    for entry in house_rows(json.loads(manifest) if manifest else {}).values():
        source, package = entry["source"], entry["package"]
        insist(attached.get(source["name"]) == source,
               f"Pin the matching source attachment for {package['name']} in {PUBLISH_PINS}.")
        path = f"{HOUSE_DIRECTORY}/packages/{package_blob(package)}"
        pins[path] = {key: package[key] for key in ("sha256", "size")}
    return pins


def check_module_sources(head, folders):
    """The compositor's package brings BrOS's window effects and the other modules already built. Stop when this
    release's own sources for them are not the ones the package was built from: the change would never reach a PC."""
    manifest = blob(head, "core/update/fixed-release.json", limit=65536)
    house = house_rows(json.loads(manifest) if manifest else {}).get(STOCK_COMPOSITOR)
    if house is None:
        return
    pin = house["source"]
    archive = next((folder / pin["name"] for folder in folders if folder and (folder / pin["name"]).is_file()), None)
    insist(archive and file_matches(archive, pin), f"Supply the pinned attachment {pin['name']} with --assets.")

    def members(path):
        with tarfile.open(path) as tar:
            return {item.name: tar.extractfile(item).read() for item in tar if item.isfile()}

    with tempfile.TemporaryDirectory(prefix="bros-modules-") as scratch:
        packaging = Path(scratch) / "fork/packaging"
        modules = packaging / "modules.tar.gz"
        run("tar", "-xzf", archive, "-C", scratch, "fork/packaging")
        built = members(modules)
        # The package's own list of files, so a new file counts as well as a changed or a missing one.
        picked = subprocess.run(["bash", packaging / "pin-modules", REPO, head], capture_output=True, text=True)
        insist(picked.returncode == 0, f"A module's sources are missing from this release. {picked.stderr.strip()}")
        ours = members(modules)
    moved = sorted(name.removeprefix("modules/") for name in built.keys() | ours.keys() if built.get(name) != ours.get(name))
    insist(not moved, f"{house['package']['filename']} was built from other sources than this release has. Build it "
           f"again from this commit. {len(moved)} files differ: {', '.join(moved[:6])}{', …' if moved[6:] else ''}")


def verify_house_artifacts(pins, reader, repo, revision):
    for path, pin in pins.items():
        entry = reader("ls-tree", "-l", revision, "--", path).stdout.partition("\t")[0].split()
        insist(len(entry) == 4 and entry[:2] == ["100644", "blob"] and int(entry[3]) == pin["size"],
               f"The house artifact is missing or has the wrong mode or size at {path}.")
        stream_hash(("/usr/bin/git", "-C", repo, "cat-file", "blob", entry[2]), pin,
                    f"The house artifact hash differs at {path}.",
                    env={"PATH": "/usr/bin", "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null",
                         "GIT_NO_REPLACE_OBJECTS": "1", "GIT_NO_LAZY_FETCH": "1"})


def assets_from_tree(head, tag, source, directory, retained):
    pins = []
    extra = blob(head, PUBLISH_PINS)
    if extra is not None:
        entries = json.loads(extra)
        insist(isinstance(entries, list) and len(entries) <= 32, "The attachment pin list is invalid.")
        for row in entries:
            insist(isinstance(row, dict) and set(row) == {"name", "sha256", "size"},
                   "An attachment needs a name, SHA-256 and size in the signed tree.")
            pins.append(artifact(row["name"], row["sha256"], source, tag, row["size"], upload=True))
    qoopa = blob(head, "qoopa/SHA256SUMS")
    if qoopa is not None:
        archives = 0
        for pin in qoopa.splitlines():
            parts = pin.split()
            insist(len(parts) == 2 and valid_hash(parts[0], SHA) and valid_hash(parts[1], NAME),
                   "A Qoopa source checksum is invalid.")
            sha256, name = parts
            if name == "PKGBUILD":
                recipe = blob(head, "qoopa/PKGBUILD")
                insist(recipe and digest(recipe.encode()) == sha256, "The shipped Qoopa recipe has the wrong hash.")
                continue
            insist(re.fullmatch(r"bros-qoopa-[a-zA-Z0-9.+_-]+\.tar.gz", name),
                   "The Qoopa source attachment name is invalid.")
            local = retained / name
            if not local.is_file() and directory is not None:
                local = directory / name
            insist(local.is_file(), f"Supply the qualified Qoopa source archive {name} with --assets.")
            pins.append(artifact(name, sha256, source, tag, local.stat().st_size, upload=True))
            archives += 1
        insist(archives == 1, "The Qoopa checksum file must pin one source archive.")
    names = {item["name"] for item in pins}
    insist(len(names) == len(pins), "Two publisher pins use the same attachment name.")
    return sorted(pins, key=lambda item: item["name"])


def object_id(ref):
    result = git("rev-parse", "--verify", ref, check=False)
    return result.stdout.strip() if not result.returncode else ""


def verify_tag(command, tag, oid, commit, signer, notes=None, *, anchor=None):
    insist(valid_hash(oid, OID), f"The signed tag {tag} is missing.")
    raw = command("cat-file", "tag", oid).stdout
    header, separator, body = raw.partition("\n\n")
    insist(separator and header.splitlines()[:3] == [f"object {commit}", "type commit", f"tag {tag}"],
           f"The signed tag {tag} does not point directly to the qualified commit.")
    verify = command("-c", "gpg.format=ssh", "-c", "gpg.openpgp.program=/usr/bin/false",
                     "-c", "gpg.x509.program=/usr/bin/false", "-c",
                     f"gpg.ssh.allowedSignersFile={anchor or TRUST}", "verify-tag", oid)
    if signer:
        insist(signer in verify.stderr.split(), f"The tag {tag} does not use the qualified signer.")
    if notes is not None:
        unsigned, marker, _ = body.partition("-----BEGIN SSH SIGNATURE-----\n")
        insist(marker and unsigned == notes, f"The signed notes for {tag} differ from the qualified notes.")


def publishing_remote(chosen=None):
    """The remote a plan names: the chosen one, or the checkout's only one, or public."""
    remotes = git("remote").stdout.split()
    remote = chosen or (remotes[0] if len(remotes) == 1 else "public")
    insist(remote in remotes, "This checkout has " + (f"the remotes {', '.join(remotes)}" if remotes else "no remote")
           + ". Name the publishing one with --remote.")
    return remote


def publisher_urls(remote):
    insist(valid_hash(remote, NAME), "Choose a configured publishing remote.")
    fetch = git("remote", "get-url", "--all", remote).stdout.splitlines()
    match = SOURCE.fullmatch(fetch[0]) if len(fetch) == 1 else None
    insist(match, "The publishing remote must have one anonymous public GitHub HTTPS read URL.")
    source, slug = fetch[0], match[1]
    urls = git("remote", "get-url", "--push", "--all", remote).stdout.splitlines()
    insist(len(urls) == 1 and urls[0] in {source, f"git@github.com:{slug}.git", f"ssh://git@github.com/{slug}.git"},
           "The publishing remote must push only to the same GitHub repository.")
    return source, slug, urls[0]


def stage_uploads(plan, directory, destination):
    destination.mkdir(mode=0o700, exist_ok=True)
    for asset in plan["assets"]:
        if not asset["upload"]:
            continue
        name = asset["name"]
        target = destination / name
        if not target.exists():
            source = directory / name if directory else None
            insist(source and source.is_file() and not source.is_symlink(),
                   f"Supply the pinned attachment {name} with --assets.")
            try:
                with source.open("rb") as src, tempfile.NamedTemporaryFile(dir=destination, delete=False) as dst:
                    temp = Path(dst.name)
                    try:
                        remaining = asset["size"]
                        while buffer := src.read(min(CHUNK, remaining + 1)):
                            remaining -= len(buffer)
                            insist(remaining >= 0, f"The attachment {name} exceeds its signed size.")
                            dst.write(buffer)
                        dst.flush()
                        os.fsync(dst.fileno())
                        insist(file_matches(temp, asset), f"The attachment {name} differs from its signed pin.")
                        os.replace(temp, target)
                    finally:
                        temp.unlink(missing_ok=True)
            except FileNotFoundError as error:
                raise UpdateError(f"The attachment {name} disappeared during staging.") from error
        insist(not target.is_symlink() and file_matches(target, asset),
               f"The retained attachment {name} differs from its signed pin.")


def signing_fingerprint(pub):
    result = run("/usr/bin/ssh-keygen", "-lf", pub, "-E", "sha256").stdout.split()
    insist(len(result) > 1 and re.fullmatch(r"SHA256:[a-zA-Z0-9+/]+", result[1]),
           "The publisher signing fingerprint is invalid.")
    return result[1]


def check_root_hook_generation(parent, head):
    """Compare immutable trees, including modes. A desktop install skips root hooks."""
    def hooks(revision):
        result = set()
        modes = {}
        for row in git("ls-tree", "-rz", revision).stdout.split("\0"):
            if not row:
                continue
            entry, path = row.split("\t", 1)
            modes[path] = entry.split()[0]
            if path.count("/") == 2 and path.endswith("/hooks/install-root"):
                executable = entry.startswith("100755 blob ")
                if revision == head:
                    insist(executable, f"Make {path} a regular executable file before cutting this release.")
                if executable:
                    result.add(path)
        if revision == head and "core/hooks/install-root" in result:
            check_boot_signer_files(modes, insist)
        return result

    changed = hooks(parent) ^ hooks(head)
    if not changed:
        return
    path = "core/update/fixed-release.json"
    proposed = load_json(blob(head, path, limit=65536) or "{}")
    previous = load_json(blob(parent, path, limit=65536) or "{}")
    insist(isinstance(proposed, dict) and isinstance(previous, dict), "Invalid fixed-release manifest.")
    minimum, sequence = proposed.get("minimum_base"), proposed.get("sequence")
    base = previous.get("sequence", minimum)
    insist(proposed.get("root_hooks") is True and type(minimum) is int and type(sequence) is int
           and type(base) is int and 1 <= minimum <= base < sequence,
           f"Changed system hooks ({', '.join(sorted(changed))}) require a full BrOS generation. "
           "Build the release with root_hooks enabled and a minimum_base that includes the previous release.")


def check_oldest_base(head, oldest, oldest_tag):
    """The desktop reads route.json and root reads minimum_base. Both must name the oldest supported release."""
    route = load_json(blob(head, limits.ROUTE_FILE, limit=4096) or "{}")
    path = "core/update/fixed-release.json"
    proposed = load_json(blob(head, path, limit=65536) or "{}")
    base = load_json(blob(oldest, path, limit=65536) or "{}")
    insist(route.get("minimum") == oldest_tag == OLDEST_BASE,
           f"route.json must name {oldest_tag} as the oldest release this one updates from.")
    insist(not proposed or proposed.get("minimum_base") == base.get("sequence"),
           f"Set minimum_base in {path} to {base.get('sequence')}, the system generation of {oldest_tag}.")


def check_delivery(head, tag, parent, previous_tag):
    """Measure the complete publisher tree before any signing or upload."""
    # Reserve space for the future tag. The same tree can pack differently
    # in a shallow client and in a publisher with a long history of deltas.
    candidate = {"tag": tag, "commit": head, "tag_object": head}
    with tempfile.TemporaryDirectory(prefix="release-size-") as tmp:
        bundle = Path(tmp) / "release.bundle"
        pack_desktop_tag(candidate, bundle, repo=REPO)
        whole = bundle.stat().st_size
    bases = {previous_tag: parent}
    oldest = limits.RELEASES[0]
    first = object_id(f"refs/tags/{oldest}^{{commit}}")
    if first:
        bases[oldest] = first
        check_oldest_base(head, first, oldest)
    elif blob(head, limits.ROUTE_FILE):
        raise UpdateError(f"Measure the release in a full publisher checkout with {oldest}.")
    downloads = {}
    for label, base in bases.items():
        with limits.replay_delivery(REPO, head, base) as (client, size):
            bundle = client / "release.bundle"
            pack_desktop_tag(candidate, bundle, repo=client)
            staged = bundle.stat().st_size
            print(f"Download from {label} before signing (local depth-one Git pack) {size:,} bytes, "
                  f"staged bundle {staged:,} bytes.", flush=True)
            whole, downloads[label] = max(whole, staged), size
    print(f"Whole release {whole:,} bytes before signing (largest bundle), "
          f"budget {limits.PACK_BUDGET:,} including {limits.TAG_RESERVE:,} reserved for the tag.", flush=True)
    insist(whole + limits.TAG_RESERVE < limits.PACK_BUDGET,
           "This release exceeds the update budget. Trim the assembled tree before cutting it.")
    # The number people feel, by itself. Say it when asking for the go-ahead.
    print("\n" + "\n".join(f"    UPDATING FROM {label.removeprefix('v')} DOWNLOADS {size / 1e6:.0f} MB"
                           for label, size in downloads.items()) + "\n", flush=True)


def candidate_plan(args, head, tag, retained):
    parents = git("rev-list", "--parents", "-n", "1", head).stdout.split()
    insist(len(parents) == 2 and parents[0] == head, "The publisher needs exactly one prior public commit.")
    parent = parents[1]
    tree = object_id(f"{head}^{{tree}}")
    notes_path = f"core/whats-new/releases/{tag.removeprefix('v')}.txt"
    notes = blob(head, notes_path, limit=64 * 1024)
    insist(notes and notes == notes.strip() + "\n" and "-----BEGIN SSH SIGNATURE-----" not in notes,
           "Commit the exact approved release notes with one final newline.")
    insist(not any(line.startswith("#") for line in notes.splitlines()),
           "Use the plain release-notes format in the qualified publisher.")
    previous = blob(parent, "VERSION", limit=4096)
    previous_tag = "v" + previous.split()[0] if previous and previous.split() else ""
    insist(release_version(previous_tag) and release_version(tag) > release_version(previous_tag),
           "The new release must advance the published parent version.")
    check_root_hook_generation(parent, head)
    prior_tag_oid = object_id(f"refs/tags/{previous_tag}")
    remote = publishing_remote(args.remote)
    source, slug, push = publisher_urls(remote)
    insist(git("symbolic-ref", "HEAD", check=False).stdout.strip() == BRANCH,
           "Run the cut from the public main checkout.")
    package_manifest(git, head)
    origin = signed_origin(blob(head, ORIGIN_FILE, limit=4096))
    migration = release_source_migration(git, head)
    if migration and origin:
        insist(origin == migration["to"], "The signed update origin must match the migration's destination URL.")
    house_pins = house_artifacts(head)
    verify_house_artifacts(house_pins, git, REPO, head)
    return {"schema": 1, "head": head, "tree": tree, "parent": parent, "tag": tag,
            "previous_tag": previous_tag, "previous_oid": prior_tag_oid, "source": source,
            "slug": slug, "push": push, "remote": remote, "notes_sha256": digest(notes.encode()),
            "title": f"BrOS {tag}", "assets": assets_from_tree(head, tag, source, args.assets, retained),
            "house_artifacts": house_pins}, notes


def qualification_pins(plan):
    return {"commit": plan["head"], "tree": plan["tree"], "parent": plan["parent"],
            "notes_sha256": plan["notes_sha256"]}


def derive_plan(args, head, tag, retained, pub):
    plan, notes = candidate_plan(args, head, tag, retained)
    expected = qualification_pins(plan) | {"release_checks": {"commit": head, "tree": plan["tree"],
                                                               "checks": RELEASE_CHECKS}}
    qualification, qualification_sha256 = checked_json(args.qualification)
    insist(qualification == expected, "The accepted receipt must match the exact candidate and approve "
           "its pinbuilds, Kickflip and Fluid checks.")
    verify_tag(git, plan["previous_tag"], plan["previous_oid"], plan["parent"], None)
    return plan | {"signer": signing_fingerprint(pub), "qualification_sha256": qualification_sha256}, notes


def plan_release(args, head, tag):
    """Write an unsigned handoff using public trust and local publisher inputs."""
    retained = STATE / "ship-releases" / tag / "assets"
    plan, _ = candidate_plan(args, head, tag, retained)
    check_delivery(head, tag, plan["parent"], plan["previous_tag"])
    anchor = REPO / "core/update/allowed_signers"
    current = blob(head, "core/update/allowed_signers", limit=4096)
    prior = blob(plan["parent"], "core/update/allowed_signers", limit=4096)
    insist(current and current == prior == anchor.read_text(),
           "The unsigned plan needs the same public signers as the published predecessor.")
    verify_tag(git, plan["previous_tag"], plan["previous_oid"], plan["parent"], None, anchor=anchor)
    for asset in plan["assets"]:
        if asset["upload"]:
            available = [retained / asset["name"]]
            if args.assets is not None:
                available.append(args.assets / asset["name"])
            insist(any(path.is_file() and file_matches(path, asset) for path in available),
                   f"The candidate asset {asset['name']} is missing or differs from its pin.")
    check_module_sources(head, (retained, args.assets))
    insist(not args.plan.exists() and not args.plan.is_symlink(), "Choose a new path for the unsigned plan.")
    save(args.plan, plan | {"qualification": qualification_pins(plan), "required_release_checks": RELEASE_CHECKS})
    print(f"Unsigned plan for {tag} at {head}. Receipt: {args.plan}")


def preflight_key(plan):
    pacman = (run("/usr/bin/pacman", "-Q").stdout if Path("/usr/bin/pacman").is_file() else "")
    runtime = [sys.version, os.uname().release, git("--version").stdout, digest(pacman.encode())]
    return digest(canonical({"plan": plan, "runtime": runtime}))


def github(slug, *args):
    return run("gh", *args, extra={"GH_HOST": "github.com", "GH_REPO": f"github.com/{slug}",
                                    "GH_PROMPT_DISABLED": "1"})


def api(slug, suffix, *args):
    return json.loads(github(slug, "api", f"repos/{slug}/{suffix}", *args).stdout)


def lookup_release(plan):
    pages = api(plan["slug"], "releases?per_page=100", "--paginate", "--slurp")
    matches = [entry for page in pages for entry in page if entry.get("tag_name") == plan["tag"]]
    insist(len(matches) <= 1, "More than one GitHub release uses the qualified tag.")
    return matches[0] if matches else None


def read_refs(plan, sandbox):
    result = remote_git("ls-remote", "--", plan["source"], BRANCH, "refs/tags/v*", sandbox=sandbox)
    refs = {}
    for line in result.stdout.splitlines():
        sha, tab, ref = line.partition("\t")
        insist(tab and ref not in refs and valid_hash(sha, OID), "The public Git ref advertisement is invalid.")
        refs[ref] = sha
    return refs


def verify_refs(plan, refs, *, after=None):
    ref = f"refs/tags/{plan['tag']}"
    previous = f"refs/tags/{plan['previous_tag']}"
    insist(refs.get(previous) == plan["previous_oid"] and refs.get(previous + "^{}") == plan["parent"],
           "The public predecessor tag differs from the accepted parent.")
    expected = {BRANCH: plan["parent"]} if after is None else {BRANCH: plan["head"], ref: after,
                                                              ref + "^{}": plan["head"]}
    insist(all(refs.get(name) == value for name, value in expected.items())
           and (after is not None or ref not in refs and ref + "^{}" not in refs),
           "The public branch or release tag differs from the expected stage.")
    numbered = [ref.removeprefix("refs/tags/") for ref in refs
                if ref.startswith("refs/tags/") and release_version(ref.removeprefix("refs/tags/"))]
    wanted = plan["tag"] if after is not None else plan["previous_tag"]
    insist(numbered and max(numbered, key=release_version) == wanted,
           "A different numbered release is now the latest public tag.")


def remote_refs(plan, sandbox, *, after=None):
    verify_refs(plan, read_refs(plan, sandbox), after=after)


def draft_fields(plan, release, notes, *, is_draft):
    insist(isinstance(release, dict) and type(release.get("id")) is int and release["id"] > 0
           and release.get("tag_name") == plan["tag"] and release.get("name") == plan["title"]
           and release.get("draft") is is_draft and release.get("prerelease") is False
           and release.get("body") in (notes, notes.rstrip("\n")),
           "The GitHub release differs from the qualified tag, draft status, or approved notes.")
    assets = release.get("assets")
    insist(isinstance(assets, list), "The GitHub release attachment list is invalid.")
    published = {}
    for asset in assets:
        name = asset.get("name")
        insist(valid_hash(name, NAME) and name not in published, "The draft has an invalid attachment name.")
        published[name] = asset
    expected = {item["name"]: item for item in plan["assets"] if item["upload"]}
    insist(published.keys() <= expected.keys(), "The GitHub release has an unexpected attachment.")
    return published, expected


def stream_hash(command, asset, message, *, env=None):
    try:
        with subprocess.Popen(command, stdout=subprocess.PIPE, env=env) as child:
            output = hashlib.sha256()
            size = 0
            try:
                while chunk := child.stdout.read(CHUNK):
                    size += len(chunk)
                    insist(size <= asset["size"], message)
                    output.update(chunk)
            except BaseException:
                child.kill()
                raise
            insist(child.wait() == 0 and size == asset["size"] and output.hexdigest() == asset["sha256"], message)
    except OSError as error:
        raise UpdateError(message) from error


def verify_draft_asset(plan, name, uploaded, expected, *, is_draft):
    asset_id = uploaded.get("id")
    url = uploaded.get("browser_download_url")
    # Before the tag exists, GitHub assigns a temporary path to a draft.
    # Only the tag segment can vary. Never download from this metadata URL.
    prefix = f"{PREFIX}{plan['slug']}/releases/download/"
    temporary = (is_draft and isinstance(url, str) and
                 re.fullmatch(re.escape(prefix) + r"untagged-[0-9a-f]{20}/" + re.escape(name), url))
    insist(type(asset_id) is int and asset_id > 0 and uploaded.get("size") == expected["size"]
           and uploaded.get("state") == "uploaded" and (url == expected["url"] or temporary),
           f"The draft attachment {name} differs from the publisher plan.")
    fingerprint = uploaded.get("digest")
    if fingerprint:
        insist(fingerprint == "sha256:" + expected["sha256"], f"The draft attachment {name} has the wrong hash.")
    else:
        env = os.environ | {"GH_HOST": "github.com", "GH_REPO": f"github.com/{plan['slug']}", "GH_PROMPT_DISABLED": "1"}
        endpoint = f"repos/{plan['slug']}/releases/assets/{asset_id}"
        stream_hash(("gh", "api", "-H", "Accept: application/octet-stream", endpoint), expected,
                    f"The draft attachment {name} could not be verified.", env=env)


def verify_anonymous(plan, oid, notes, sandbox):
    remote_refs(plan, sandbox, after=oid)
    ref = f"refs/tags/{plan['tag']}"
    candidate = "refs/hyprbro/publisher-check"
    house_pins = plan.get("house_artifacts", {})
    filter_blobs = () if house_pins else ("--filter=blob:none",)
    remote_git("fetch", "--quiet", "--no-tags", "--depth=1", *filter_blobs,
               "--no-write-fetch-head", "--", plan["source"], f"{ref}:{candidate}",
               sandbox=sandbox, timeout=None)

    def fetched(*args):
        return remote_git(*args, sandbox=sandbox)

    insist(fetched("rev-parse", candidate, f"{candidate}^{{tree}}").stdout.splitlines() == [oid, plan["tree"]],
           "The anonymously fetched tag or tree differs from the qualified release.")
    verify_tag(fetched, plan["tag"], oid, plan["head"], plan["signer"], notes)
    verify_house_artifacts(house_pins, fetched, sandbox, candidate)
    for asset in plan["assets"]:
        stream_hash(("curl", "-q", "--fail", "--location", "--silent", "--show-error", "--proto", "=https",
                     "--proto-redir", "=https", "--globoff", "--connect-timeout", "20",
                     "--speed-limit", "1000", "--speed-time", "30", asset["url"]),
                    asset, f"Could not verify the anonymous download of {asset['name']}.",
                    env={key: os.environ[key] for key in ("PATH", "LANG", "LC_ALL") if key in os.environ})


def secure_secret_path(secret, key):
    insist(secret is not None and secret.is_absolute(), "Supply the one-use secret prompt file with --secret-file.")
    insist(secret.resolve() == secret and not secret.is_relative_to(REPO.resolve()),
           "Keep the one-use secret prompt file outside the repository on a real path.")
    insist(not secret.is_relative_to(key.parent.resolve()) and secret != key.resolve()
           and not os.path.samefile(secret, key), "The one-use prompt must not name a signing key or key directory.")
    info = secret.lstat()
    insist(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and not info.st_mode & 0o077
           and info.st_nlink == 1 and 0 < info.st_size <= 65536,
           "The one-use secret prompt file must be private, regular and owned by the release operator.")
    return info


def sign(plan, notes_file, secret, key, spent, home):
    info = secure_secret_path(secret, key)
    fd = os.open(secret, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        insist(os.path.samestat(info, os.fstat(fd)), "The signing prompt file changed before signing.")
        helper = home / "askpass"
        helper.write_text("#!/bin/sh\nset -eu\nset -C\n: > \"$BROS_SHIP_SPENT\"\n"
                          "exec /usr/bin/cat -- \"$BROS_SHIP_INPUT\"\n")
        helper.chmod(0o700)
        try:
            run("git", "-C", REPO, "-c", "core.hooksPath=/dev/null", "-c", "gpg.format=ssh",
                "-c", "gpg.ssh.program=/usr/bin/ssh-keygen", "-c", f"user.signingkey={key}",
                "tag", "-s", "--cleanup=verbatim", "-F", notes_file, plan["tag"], plan["head"],
                capture=False, extra={"SSH_ASKPASS": str(helper), "SSH_ASKPASS_REQUIRE": "force",
                                      "SSH_AUTH_SOCK": None, "DISPLAY": ":0",
                                      "BROS_SHIP_INPUT": f"/proc/{os.getpid()}/fd/{fd}",
                                      "BROS_SHIP_SPENT": str(spent)})
        finally:
            helper.unlink(missing_ok=True)
            if spent.exists() or object_id(f"refs/tags/{plan['tag']}"):
                current = secret.lstat() if secret.exists() else None
                if current and os.path.samestat(info, current):
                    secret.unlink()
        insist(spent.is_file(), "The signing step did not consume the one-use prompt file.")
    finally:
        os.close(fd)


@dataclass
class Publisher:
    plan: dict
    notes: str
    root: Path
    state: dict
    sandbox: Path

    def mark(self, **values):
        self.state.update(values)
        save(self.root / "state.json", self.state)

    @contextmanager
    def phase(self, label):
        print(f"BrOS release {self.plan['tag']}: {label}…", flush=True)
        try:
            yield
        except (OSError, ValueError, subprocess.SubprocessError, UpdateError) as error:
            details = error.stderr.strip() if isinstance(error, subprocess.CalledProcessError) and error.stderr else str(error)
            raise UpdateError(f"Stopped at {label}. State is retained in {self.root}. {details}") from error

    def cut(self, args, key, test_release, clean_head, home):
        plan = self.plan
        notes_file = home / "notes.txt"
        notes_file.write_text(self.notes)
        ref = f"refs/tags/{plan['tag']}"
        spent = self.root / "signing-input-used"
        with self.phase("checking public inputs"):
            github(plan["slug"], "auth", "status", "--hostname", "github.com")
            local = object_id(ref)
            expected = self.state.get("tag_oid")
            if local or expected:
                insist(local and self.state.get("signing_started") and spent.is_file()
                       and (not expected or expected == local),
                       "A local tag already exists without a matching publisher signing receipt.")
                verify_tag(git, plan["tag"], local, plan["head"], plan["signer"], self.notes)
                self.mark(tag_oid=local)
            elif spent.exists():
                # A failed or interrupted signer has no tag to resume.
                insist(args.resume, "Retry an interrupted signing step with --resume and a fresh prompt file.")
                spent.unlink()
            if self.state.get("push_started") and not self.state.get("pushed"):
                self.recover_push(local)
            else:
                remote_refs(plan, self.sandbox, after=local if self.state.get("pushed") else None)
            existing = lookup_release(plan)
            if existing and not self.state.get("draft_started"):
                raise UpdateError("A GitHub release already exists without a matching publisher draft receipt.")
        if self.state.get("verified"):
            insist(existing and existing.get("id") == self.state.get("draft_id"), "The verified release has moved.")
            published, expected = draft_fields(plan, existing, self.notes, is_draft=False)
            insist(published.keys() == expected.keys(), "The verified release attachment set has changed.")
            for name, asset in expected.items():
                verify_draft_asset(plan, name, published[name], asset, is_draft=False)
            return
        with self.phase("running the isolated preflight"):
            inputs = preflight_key(plan)
            if self.state.get("preflight") != inputs:
                test_release()
                insist(clean_head() == plan["head"], "The publisher changed during preflight.")
                self.mark(preflight=inputs)
            insist(clean_head() == plan["head"], "The publisher changed after qualification.")
        if not local:
            with self.phase("signing the qualified tag"):
                secure_secret_path(args.secret_file, key)
                self.mark(signing_started=True)
                sign(plan, notes_file, args.secret_file, key, spent, home)
                local = object_id(ref)
                verify_tag(git, plan["tag"], local, plan["head"], plan["signer"], self.notes)
                self.mark(tag_oid=local)
        with self.phase("creating and checking the draft"):
            existing = lookup_release(plan)
            if existing is None:
                insist(not self.state.get("draft_id") and not self.state.get("publish_started"),
                       "The recorded GitHub release is missing.")
                self.mark(draft_started=True)
                request = home / "draft.json"
                request.write_bytes(canonical({"tag_name": plan["tag"], "name": plan["title"],
                                               "body": self.notes, "draft": True, "prerelease": False}))
                existing = api(plan["slug"], "releases", "--method", "POST", "--input", request)
            is_draft = not self.state.get("publish_started") or existing.get("draft") is not False
            insist(not self.state.get("published") or not is_draft, "The published release has reverted to a draft.")
            uploaded, expected = draft_fields(plan, existing, self.notes, is_draft=is_draft)
            if recorded_id := self.state.get("draft_id"):
                insist(existing["id"] == recorded_id, "The recorded GitHub draft has moved.")
            self.mark(draft_id=existing["id"])
            for name, asset in expected.items():
                if name in uploaded:
                    verify_draft_asset(plan, name, uploaded[name], asset, is_draft=is_draft)
                    continue
                insist(is_draft and not self.state.get("pushed"), f"The attachment {name} is missing after the push.")
                path = self.root / "assets" / name
                insist(file_matches(path, asset), f"The staged attachment {name} differs from its signed pin.")
                github(plan["slug"], "release", "upload", plan["tag"], path, "--repo", plan["slug"])
                refreshed = api(plan["slug"], f"releases/{existing['id']}")
                refreshed_assets, _ = draft_fields(plan, refreshed, self.notes, is_draft=True)
                insist(name in refreshed_assets, f"The uploaded attachment {name} is missing from the draft.")
                verify_draft_asset(plan, name, refreshed_assets[name], asset, is_draft=True)
        if not self.state.get("pushed"):
            with self.phase("atomically pushing the exact commit and tag"):
                remote_refs(plan, self.sandbox)
                insist(publisher_urls(plan["remote"]) == (plan["source"], plan["slug"], plan["push"])
                       and clean_head() == plan["head"] and object_id(ref) == local,
                       "The qualified publisher, push destination or signed tag changed before the push.")
                self.mark(push_started=True)
                run("git", "-C", REPO, "-c", "core.hooksPath=/dev/null", "push", "--atomic",
                    f"--force-with-lease={BRANCH}:{plan['parent']}", f"--force-with-lease={ref}:",
                    "--", plan["remote"], f"{plan['head']}:{BRANCH}", f"{local}:{ref}", capture=False)
                remote_refs(plan, self.sandbox, after=local)
                self.mark(pushed=True)
        if not self.state.get("published"):
            with self.phase("publishing the verified draft"):
                remote_refs(plan, self.sandbox, after=local)
                self.mark(publish_started=True)
                if is_draft:
                    request = home / "publish.json"
                    request.write_bytes(canonical({"draft": False}))
                    api(plan["slug"], f"releases/{existing['id']}", "--method", "PATCH", "--input", request)
                published = api(plan["slug"], f"releases/{existing['id']}")
                assets, expected = draft_fields(plan, published, self.notes, is_draft=False)
                insist(assets.keys() == expected.keys(), "The public release attachment set has changed.")
                for name, asset in expected.items():
                    verify_draft_asset(plan, name, assets[name], asset, is_draft=False)
                self.mark(published=True)
        with self.phase("verifying the anonymous tag signature and all attachments"):
            verify_anonymous(plan, local, self.notes, self.sandbox)
            self.mark(verified=True)

    def recover_push(self, local):
        refs = read_refs(self.plan, self.sandbox)
        if refs.get(BRANCH) == self.plan["parent"]:
            verify_refs(self.plan, refs)
        else:
            insist(local, "The locally signed tag is missing after an attempted push.")
            verify_refs(self.plan, refs, after=local)
            self.mark(pushed=True)


def release(args, head, tag, *, key, pub, test_release, clean_head):
    insist(args.qualification is not None, "Supply the accepted publisher receipt with --qualification.")
    root = STATE / "ship-releases" / tag
    root.mkdir(parents=True, mode=0o700, exist_ok=True)
    insist(root.resolve() == root and not root.is_relative_to(REPO.resolve()),
           "Keep publisher state in a private update state directory outside the checkout.")
    with lock(root):
        state_path = root / "state.json"
        state = read(state_path, None)
        insist(state_path.exists() == args.resume, "Use --resume for an existing cut and omit it for a new cut.")
        if args.resume and not args.remote:
            args.remote = ((state or {}).get("plan") or {}).get("remote")  # a resumed cut keeps its plan's remote
        plan, notes = derive_plan(args, head, tag, root / "assets", pub)
        check_delivery(head, tag, plan["parent"], plan["previous_tag"])
        if args.resume:
            insist(isinstance(state, dict) and state.get("plan") == plan,
                   "The cut inputs differ from the retained publisher plan. Leave the old state in place.")
        else:
            state = {"plan": plan}
            save(state_path, state)
        stage_uploads(plan, args.assets, root / "assets")
        check_module_sources(head, (root / "assets",))
        with tempfile.TemporaryDirectory(prefix="work-", dir=root) as directory:
            home = Path(directory)
            sandbox = home / "anonymous.git"
            remote_git("init", "--bare", "--template=", "--quiet", sandbox, sandbox=home)
            Publisher(plan, notes, root, state, sandbox).cut(args, key, test_release, clean_head, home)
            print(f"Published and verified {tag}. Release receipt: {state_path}", flush=True)
    print(f"Published and anonymously verified {tag}. Receipt: {state_path}")
