"""The installed protocol for authenticating and launching a Stable release."""
from contextlib import contextmanager
import hashlib
import io
import os
import re
import stat
import subprocess
import tarfile

TAG = re.compile(r"v[0-9]+(?:\.[0-9]+){2}")
OID = re.compile(r"[0-9a-f]{40}")
ANCHOR = (
    'bros namespaces="git" ssh-ed25519 '
    'AAAAC3NzaC1lZDI1NTE5AAAAIKiTNZiynu5HGwgZc5DM58gZyRaTeANaygXyXs6VJj/R\n'
)
BUNDLE_LIMIT = 256 * 1024**2
DIRECTORY = os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_RDONLY


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


@contextmanager
def directory(path):
    """Pin an absolute directory by descriptor and reject intermediate symlinks."""
    require(path.is_absolute() and ".." not in path.parts, "Use an absolute stage path.")
    fd = os.open("/", DIRECTORY)
    try:
        for part in path.parts[1:]:
            child = os.open(part, DIRECTORY, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


def copy_input(stage_fd, name, destination, *, limit, sha256=None, size=None):
    require(re.fullmatch(r"[A-Za-z0-9_.:-]+", name) and name not in {".", ".."},
            "Invalid staged filename.")
    fd = os.open(name, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=stage_fd)
    try:
        metadata = os.fstat(fd)
        require(stat.S_ISREG(metadata.st_mode) and metadata.st_size <= limit,
                f"Invalid staged file: {name}")
        with open(f"/proc/self/fd/{fd}", "rb") as source, destination.open("xb") as target:
            remaining = limit
            while chunk := source.read(min(remaining + 1, 1024 * 1024)):
                remaining -= len(chunk)
                require(remaining >= 0, f"Staged file exceeds its authorized size: {name}")
                target.write(chunk)
    finally:
        os.close(fd)
    if sha256 is not None:
        require(destination.stat().st_size == size and digest(destination) == sha256,
                f"Staged file differs from the signed release: {name}")


def git(directory, *args):
    # The only repository read by Git is a fresh private bare repository. No
    # user config, Git environment, hooks, alternate object store or templates.
    result = subprocess.run(
        ["/usr/bin/git", "-c", "gpg.format=ssh", "-c", "gpg.ssh.program=/usr/bin/ssh-keygen",
         "-c", f"gpg.ssh.allowedSignersFile={directory / 'allowed_signers'}",
         "-c", "core.hooksPath=/dev/null", "-c", "protocol.file.allow=always",
         "-c", "fetch.fsckObjects=true", *args], cwd=directory,
        env={"PATH": "/usr/bin", "HOME": str(directory), "GIT_CONFIG_NOSYSTEM": "1",
             "GIT_CONFIG_GLOBAL": "/dev/null", "LC_ALL": "C"},
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120,
    )
    require(result.returncode == 0, f"Git {args[0]} failed ({result.returncode}).")
    return result.stdout


def write_blob(private, commit, name, destination, limit):
    """Copy a bounded regular blob from the independently verified commit."""
    entry = git(private, "ls-tree", commit, "--", name)
    require(entry.startswith((b"100644 blob ", b"100755 blob ")),
            f"Signed file is missing or unsupported: {name}")
    ref = f"{commit}:{name}"
    require(0 < int(git(private, "cat-file", "-s", ref)) <= limit,
            f"Signed file exceeds its size limit: {name}")
    with destination.open("xb") as stream:
        stream.write(git(private, "show", ref))
    return destination


def authenticate_tag(private, stage_fd, pending, anchor=ANCHOR):
    tag = pending["tag"]
    require(isinstance(tag, str) and TAG.fullmatch(tag)
            and isinstance(pending["commit"], str) and OID.fullmatch(pending["commit"]),
            "Invalid root transition identity.")
    copy_input(stage_fd, "release.bundle", private / "release.bundle", limit=BUNDLE_LIMIT)
    (private / "allowed_signers").write_text(anchor)
    git(private, "init", "--bare", "--template=", ".")
    # The legacy controller imports only a depth-one candidate. Its bundle
    # has the complete signed tree but need not contain the predecessor history.
    (private / "shallow").write_text(pending["commit"] + "\n")
    ref = f"refs/tags/{tag}"
    git(private, "fetch", "--no-tags", "./release.bundle", f"{ref}:{ref}")
    git(private, "verify-tag", ref)
    tag_object = git(private, "cat-file", "tag", ref)
    expected_header = f"object {pending['commit']}\ntype commit\ntag {tag}\n".encode()
    require(tag_object.startswith(expected_header), "Signed tag name or commit differs from root policy.")



def run_signed_apply(private, pending, action, arguments, uid):
    """Extract the verified apply entry point and its modules in the private copy."""
    runtime = private / "runtime"
    runtime.mkdir(mode=0o700)
    entry = runtime / "apply.py"
    commit = pending["commit"]
    write_blob(private, commit, "core/libexec/bro-fixed-release.py", entry, 1024**2)
    archive = git(private, "archive", "--format=tar", commit, "core/lib", "core/libexec")
    with tarfile.open(fileobj=io.BytesIO(archive)) as stream:
        stream.extractall(runtime, filter="data")
    with subprocess.Popen(["/usr/bin/python3", "-IB", entry, action, private,
                           pending["tag"], commit, *arguments],
                          env={"PATH": "/usr/bin", "HOME": "/", "LC_ALL": "C", "SUDO_UID": str(uid)}) as process:
        while True:
            try:
                return process.wait()
            except KeyboardInterrupt:
                # The signed child handles recovery. Preserve its workspace
                # until it has finished with both the release and checkpoint.
                continue
