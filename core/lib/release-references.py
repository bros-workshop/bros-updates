#!/usr/bin/env python3
"""Find old release roots still named by installed configuration or state."""

import os
from pathlib import Path
import re
import stat
import sys


TEXT_SUFFIXES = {
    ".bash", ".conf", ".desktop", ".env", ".fish", ".ini", ".json", ".lua", ".luau", ".path",
    ".service", ".sh", ".socket", ".state", ".target", ".timer", ".toml", ".yaml", ".yml", ".zsh",
}
TEXT_NAMES = {"env", "config", "hyprland.conf", "hyprland.lua"}
INACTIVE_DIRS = {"backup", "backups", "cache", "caches", "manifest", "__pycache__", ".git", "shots"}


def retained_releases(release_dir, candidates, trees, paths, bin_dir):
    release_dir = Path(release_dir).absolute()
    release_roots = {release_dir, release_dir.resolve()}
    pending = {os.fsencode(candidate) for candidate in candidates}
    home = bin_dir.parents[1]
    prefix_paths = {str(root) for root in release_roots}
    for root in release_roots:
        if root.is_relative_to(home):
            relative = root.relative_to(home)
            prefix_paths.update(f"{base}/{relative}" for base in ("~", "$HOME", "${HOME}"))
    prefixes = [os.fsencode(prefix + "/") for prefix in sorted(prefix_paths)]
    # Match a complete path segment, including when the path is a file URL.
    pattern = re.compile(
        rb"(?<![A-Za-z0-9/_.-])(?:file://)?(?:"
        + b"|".join(re.escape(prefix) for prefix in prefixes)
        + rb")((?:tree-)?[0-9a-f]{12,64})(?![A-Za-z0-9_.-])"
    )
    overlap = max(map(len, prefixes)) + 80
    seen = set()
    kept = set()

    def match(data, eof=True):
        for result in pattern.finditer(data):
            if not eof and result.end() == len(data):
                continue
            candidate = result[1]
            if candidate in pending:
                kept.add(candidate)
                pending.remove(candidate)

    def scan(path, *, tree=False, text=False):
        if tree and path.name in INACTIVE_DIRS:
            return
        try:
            mode = path.lstat().st_mode
            if stat.S_ISLNK(mode):
                match(os.fsencode(os.path.abspath(path.parent / os.readlink(path))))
                try:
                    match(os.fsencode(path.resolve()))
                except RuntimeError:  # a symlink loop has no further target
                    pass
                return
            target = path.resolve()
            if target in seen or any(target.is_relative_to(root) for root in release_roots):
                return
            if stat.S_ISDIR(mode) and tree:
                seen.add(target)
                for child in path.iterdir():
                    if not pending:
                        break
                    scan(child, tree=True)
            elif stat.S_ISREG(mode) and (text or path.suffix in TEXT_SUFFIXES or path.name in TEXT_NAMES):
                seen.add(target)
                with path.open("rb") as file:
                    tail = b""
                    while pending:
                        chunk = file.read(65536)
                        data = tail + chunk
                        match(data, eof=not chunk)
                        if not chunk:
                            break
                        tail = data[-overlap:]
        except FileNotFoundError:
            return

    for path in paths:
        if pending:
            scan(path, text=True)
    for path in trees:
        if pending:
            scan(path, tree=True)
            if pending and path.is_symlink():
                raise OSError(f"managed tree is redirected: {path}")
    # Older installations may have a direct link in the launcher directory.
    # Inspect metadata only, including for entry points without an extension.
    if pending:
        try:
            for path in bin_dir.iterdir():
                if path.is_symlink():
                    scan(path)
        except FileNotFoundError:
            pass
    return sorted(os.fsdecode(candidate) for candidate in kept)


def main():
    release, state, config, hypr, xdg_config, xdg_data, home = map(Path, sys.argv[1:8])
    trees = [config, hypr, state, xdg_config / "systemd/user",
             xdg_data / "hyprbro/customize", xdg_data / "systemd/user"]
    paths = {
        xdg_config / "noctalia/topshelf.toml",
        xdg_data / "bash-completion/completions/bro",
        xdg_data / "fish/vendor_completions.d/bro.fish",
        xdg_data / "fish/vendor_conf.d/hyprbro-lingo.fish",
        xdg_data / "zsh/site-functions/_bro",
    }
    # Use the manifest to locate managed text outside the generated trees.
    # Inspect the active file rather than a historical target stored in its record.
    installed_roots = (home, config, state, hypr, xdg_config, xdg_data)
    for manifest in (state / "manifest").glob("*.tsv"):
        if manifest.is_symlink():
            continue
        for line in manifest.read_text(errors="surrogateescape").split("\n"):
            fields = line.split("\t", 2)
            if len(fields) != 3 or fields[1] not in {"file", "link", "fragment"}:
                continue
            path = Path(fields[2])
            if not path.is_absolute() or ".." in path.parts or not any(
                path.is_relative_to(root) for root in installed_roots
            ):
                continue
            if path.is_symlink() or path.suffix in TEXT_SUFFIXES or path.name in TEXT_NAMES:
                paths.add(path)
    applications = xdg_data / "applications"
    try:
        paths.update(path for path in applications.iterdir()
                     if path.name.startswith("hyprbro-") and path.suffix == ".desktop")
    except FileNotFoundError:
        pass
    if os.environ.get("HYPRBRO_NO_LIVE") != "1":
        paths.add(Path("/etc/hyprbro/users"))
    for candidate in retained_releases(release, sys.argv[8:], trees, sorted(paths), home / ".local/bin"):
        print(candidate)


if __name__ == "__main__":
    try:
        main()
    except OSError as error:
        sys.exit(str(error))
