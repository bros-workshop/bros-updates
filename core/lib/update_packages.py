"""Verify and install the Pacman archives named by a signed BrOS release."""

from configparser import ConfigParser, Error as ConfigError
from contextlib import contextmanager
import fnmatch
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import subprocess
import sys
import tempfile
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
import roles

MANIFEST = "core/update/system-packages.json"
BUNDLE = "core/update/packages"
MAX_MANIFEST = 128 * 1024
SHA256 = re.compile(r"[0-9a-f]{64}")
FINGERPRINT = re.compile(r"[A-F0-9]{40}|[A-F0-9]{64}")
NAME = re.compile(r"[a-z0-9_@][a-z0-9_@.+-]{0,127}")
VERSION = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9.:_+~-]{0,127}")
ARCHIVE_LIMIT = 8 * 1024**3
SMALL_LIMIT = 1024**2
BOOT_PATHS = ("boot/", "efi/", "usr/lib/modules/", "usr/lib/firmware/",
              "usr/lib/systemd/boot/", "usr/share/shim/", "usr/share/limine/")


class PackageError(ValueError):
    pass


def artifact(entry, limit):
    if not isinstance(entry, dict) or set(entry) not in ({"path", "size", "sha256"}, {"url", "size", "sha256"}):
        raise PackageError("Each package artifact needs a source, size and SHA-256.")
    if (type(entry["size"]) is not int or not 0 < entry["size"] <= limit
            or not isinstance(entry["sha256"], str) or not SHA256.fullmatch(entry["sha256"])):
        raise PackageError("Invalid size or SHA-256 in the system package manifest.")
    if "path" in entry:
        path = entry["path"]
        if not isinstance(path, str) or not re.fullmatch(BUNDLE + r"/[a-zA-Z0-9_@.+-]+", path):
            raise PackageError(f"Package files in Git must be directly under {BUNDLE}/.")
        if PurePosixPath(path).name in (".", ".."):
            raise PackageError("Invalid Git package path.")
    else:
        url = entry["url"]
        if not isinstance(url, str) or re.search(r"[\x00-\x20\x7f\\]", url):
            raise PackageError("Invalid package asset URL.")
        parts = urlsplit(url)
        if (parts.scheme != "https" or not parts.hostname or not parts.path.strip("/")
                or parts.username is not None or parts.password is not None or parts.fragment or parts.query):
            raise PackageError("Use a public HTTPS URL for each package asset.")
    return entry


def parse(content):
    if len(content) > MAX_MANIFEST:
        raise PackageError("The system package manifest is too large.")
    try:
        data = json.loads(content)
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise PackageError("Invalid JSON in the system package manifest.") from exc
    if (not isinstance(data, dict) or set(data) != {"format", "certificate", "fingerprint", "packages"}
            or type(data["format"]) is not int or data["format"] != 1):
        raise PackageError("Unsupported system package manifest format.")
    if not FINGERPRINT.fullmatch(str(data["fingerprint"])):
        raise PackageError("The manifest needs the full OpenPGP primary fingerprint.")
    artifact(data["certificate"], SMALL_LIMIT)
    if "path" not in data["certificate"]:
        raise PackageError("Commit the public package certificate inside the signed release.")
    entries = data["packages"]
    if not isinstance(entries, list) or not 1 <= len(entries) <= 64:
        raise PackageError("A package manifest needs between 1 and 64 packages.")
    seen = set()
    for entry in entries:
        if (not isinstance(entry, dict) or set(entry) != {"name", "version", "arch", "archive", "signature"}
                or not NAME.fullmatch(str(entry["name"])) or not VERSION.fullmatch(str(entry["version"]))
                or entry["arch"] not in ("x86_64", "any") or entry["name"] in seen
                or not isinstance(entry["name"], str) or not isinstance(entry["version"], str)):
            raise PackageError("Invalid or duplicate package identity in the system package manifest.")
        seen.add(entry["name"])
        artifact(entry["archive"], ARCHIVE_LIMIT)
        artifact(entry["signature"], SMALL_LIMIT)
    return data


def sources(manifest):
    yield "certificate.asc", manifest["certificate"]
    for entry in manifest["packages"]:
        name = f'{entry["name"]}.pkg.tar.zst'
        yield name, entry["archive"]
        yield name + ".sig", entry["signature"]


def copy_verified(source, target, expected):
    # Authenticate the bytes that Pacman will use even if the source changes during the copy.
    fd = os.open(source, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as incoming:
        info = os.fstat(incoming.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size != expected["size"]:
            raise PackageError(f"Size or file type mismatch for {target.name}.")
        digest = hashlib.sha256()
        size = 0
        with target.open("xb") as staged:
            while chunk := incoming.read(1024**2):
                size += len(chunk)
                if size > expected["size"]:
                    raise PackageError(f"Size mismatch for {target.name}.")
                digest.update(chunk)
                staged.write(chunk)
        if size != expected["size"] or digest.hexdigest() != expected["sha256"]:
            raise PackageError(f"SHA-256 or size mismatch for {target.name}.")


def fetch_asset(url, dest, size):
    result = subprocess.run(
        ["/usr/bin/curl", "--disable", "--fail", "--silent", "--show-error", "--location",
         "--max-redirs", "5", "--proto", "=https", "--proto-redir", "=https",
         "--connect-timeout", "15", "--speed-limit", "1000", "--speed-time", "30",
         "--max-time", "1800", "--max-filesize", str(size), "--output", dest, "--", url],
        capture_output=True,
        env={k: v for k, v in os.environ.items() if not k.startswith(("SSL_CERT_", "CURL_CA_BUNDLE", "CURL_SSL_BACKEND"))}
    )
    if result.returncode:
        raise PackageError(f"Could not download {dest.name}. Check your connection and retry.")


@contextmanager
def stage(manifest, tree, state):
    with tempfile.TemporaryDirectory(prefix="packages-", dir=state) as scratch:
        work = Path(scratch)
        content = json.dumps(manifest).encode()
        (work / "manifest.json").write_bytes(content)
        for name, entry in sources(manifest):
            if "path" in entry:
                source = tree / entry["path"]
            else:
                source = work / (name + ".download")
                fetch_asset(entry["url"], source, entry["size"])
            copy_verified(source, work / name, entry)
            if "url" in entry:
                source.unlink()
        yield work, hashlib.sha256(content).hexdigest()


def installed(name, runner=subprocess.run, pacman=("pacman",)):
    result = runner([*pacman, "-Q", "--", name], capture_output=True, text=True)
    if result.returncode == 1 and not result.stdout:
        return None
    fields = result.stdout.split()
    if result.returncode or len(fields) != 2 or fields[0] != name:
        raise PackageError(f"Could not read the installed version of {name}.")
    return fields[1]


def needed(manifest, runner=subprocess.run, pacman=("pacman",), vercmp="vercmp"):
    entries = []
    for entry in manifest["packages"]:
        name, version = entry["name"], entry["version"]
        current = installed(name, runner, pacman)
        if current is not None:
            order = runner([vercmp, version, current], text=True, capture_output=True, check=True)
            if int(order.stdout) < 0:
                raise PackageError(f"{name} {current} is newer than this release's {version}. Select a newer BrOS release.")
            if int(order.stdout) == 0:
                continue
        entries.append(entry)
    return entries


def check_pins(entries, *trees):
    pins = {line.split()[0] for tree in trees for line in (tree / "core/pin/versions.lock").read_text().splitlines()
            if line.split() and not line.startswith("#")}
    for name in tuple(pins):
        role = roles.role_of(name)
        if role:
            pins |= set(roles.names(role))
    overlap = pins & {entry["name"] for entry in entries}
    if overlap:
        raise PackageError(f"A change to {', '.join(sorted(overlap))} requires a coordinated Hyprland system upgrade.")


def root_run(command, *, extra_env=None, **kwargs):
    env = {"PATH": "/usr/bin:/bin", "LC_ALL": "C", "HOME": "/root"} | (extra_env or {})
    return subprocess.run(command, env=env, **kwargs)


def snap_pac_environment(snapshot_number, configuration=Path("/etc/snap-pac.ini")):
    if not snapshot_number:
        return {}
    settings = ConfigParser(interpolation=None)
    try:
        settings.read(configuration)
        # A custom home or data snapshot policy still gets its normal hook.
        if (settings["DEFAULT"].getboolean("snapshot", False)
                or any(name != "root" and settings[name].getboolean("snapshot", False)
                       for name in settings.sections())):
            return {}
    except (OSError, ValueError, ConfigError):
        return {}
    return {"SNAP_PAC_SKIP": "1"}


def install_batch(staged, manifest_sha, *, snapshot_number=None, root=Path("/"),
                  host_config=Path("/etc/pacman.conf")):
    if not SHA256.fullmatch(manifest_sha):
        raise PackageError("Invalid package manifest digest.")
    fd = os.open(staged / "manifest.json", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as incoming:
        if not stat.S_ISREG(os.fstat(incoming.fileno()).st_mode):
            raise PackageError("Invalid staged system package manifest.")
        content = incoming.read(MAX_MANIFEST + 1)
    if hashlib.sha256(content).hexdigest() != manifest_sha:
        raise PackageError("The staged system package manifest changed.")
    manifest = parse(content)
    with tempfile.TemporaryDirectory(prefix="bros-pacman-", dir="/var/tmp") as scratch:
        work = Path(scratch)
        keyring = work / "gnupg"
        keyring.mkdir(mode=0o700)
        (keyring / "pubring.gpg").touch(mode=0o600)
        for name, entry in sources(manifest):
            copy_verified(staged / name, work / name, entry)

        gpg = ["/usr/bin/gpg", "--homedir", keyring, "--batch", "--no-options",
               "--no-autostart", "--no-auto-key-retrieve", "--no-auto-key-import"]
        cert = work / "certificate.asc"
        fingerprint = manifest["fingerprint"]
        details = root_run([*gpg, "--with-colons", "--show-keys", cert],
                           text=True, capture_output=True, check=True).stdout
        public = [line for line in details.splitlines() if line.startswith(("pub:", "sec:", "fpr:"))]
        if (not public or not public[0].startswith("pub:") or len(public) < 2
                or public[1].split(":")[9] != fingerprint
                or any(line.startswith(("pub:", "sec:")) for line in public[1:])):
            raise PackageError("The release must contain exactly one matching public certificate.")
        root_run([*gpg, "--import", cert], check=True)
        root_run([*gpg, "--import-ownertrust"], text=True, input=f"{fingerprint}:6:\n", check=True)

        # Keep the installed database and normal hooks. This transaction has no repository
        # targets, and its certificate is trusted only by this temporary configuration.
        policy = root_run(["/usr/bin/pacman-conf", "--config", host_config, "RootDir", "DBPath", "HookDir",
                           "IgnorePkg", "IgnoreGroup", "NoUpgrade", "NoExtract", "CacheDir", "LogFile"],
                          text=True, capture_output=True, check=True).stdout
        config = work / "pacman.conf"
        config.write_text("[options]\nArchitecture = auto\n"
                          f"GPGDir = {keyring}\nSigLevel = Required TrustedOnly\n"
                          "LocalFileSigLevel = Required TrustedOnly\n" + policy)
        pacman = ("/usr/bin/pacman", "--config", config)
        if root != Path("/"):
            pacman += ("--root", root)
        entries = needed(manifest, root_run, pacman, "/usr/bin/vercmp")
        if not entries:
            return
        ignore_pkg = set(re.findall(r"^IgnorePkg = (.*)$", policy, re.M))
        ignore_group = set(re.findall(r"^IgnoreGroup = (.*)$", policy, re.M))
        archives = []
        expected = set()
        for entry in entries:
            name = entry["name"]
            archive = work / f"{name}.pkg.tar.zst"
            root_run([*gpg, "--assert-signer", fingerprint, "--verify", str(archive) + ".sig", archive],
                     check=True)
            files = root_run(["/usr/bin/bsdtar", "-tf", archive], text=True, capture_output=True, check=True).stdout
            for path in files.splitlines():
                item = PurePosixPath(path.lstrip("/"))
                if ".." in item.parts or (item.as_posix() + "/").startswith(BOOT_PATHS):
                    raise PackageError(f"{name} changes files that require a coordinated boot update.")
            archives.append(archive)
            expected.add((name, entry["version"], entry["arch"]))
        output = root_run([*pacman, "-Up", "--print-format", "%n %v %a %G", "--", *archives],
                          text=True, capture_output=True, check=True).stdout
        transaction = [line.split() for line in output.splitlines()]
        if {tuple(fields[:3]) for fields in transaction} != expected:
            raise PackageError("The Pacman transaction did not match the signed system package list.")
        for name, _, _, *groups in transaction:
            if (any(fnmatch.fnmatchcase(name, pattern) for pattern in ignore_pkg)
                    or ignore_group.intersection(groups)):
                raise PackageError(f"{name} is held by your Pacman configuration.")
        root_run([*pacman, "-U", "--noconfirm", "--needed", "--", *archives],
                 extra_env=snap_pac_environment(snapshot_number), check=True)
        if needed(manifest, root_run, pacman, "/usr/bin/vercmp"):
            raise PackageError("Pacman did not install every package version in the signed release.")


if __name__ == "__main__":
    try:
        if os.geteuid() != 0 or len(sys.argv) != 4 or not re.fullmatch(r"[1-9][0-9]*", sys.argv[3]):
            raise PackageError("The package installer requires administrator authorization, a staged package set and a root snapshot.")
        if Path("/usr/lib/bros/fixed-release/bro-fixed-release.py").exists():
            raise PackageError("This system requires the installed fixed-release verifier for package updates.")
        install_batch(Path(sys.argv[1]), sys.argv[2], snapshot_number=sys.argv[3])
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"BrOS system packages: {error}", file=sys.stderr)
        sys.exit(1)
