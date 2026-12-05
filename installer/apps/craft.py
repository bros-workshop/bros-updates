"""User-owned Craft payloads. Track content digests so uninstall preserves edits."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tarfile
import tempfile

APPS = {"wordcraft", "deckcraft", "gridcraft"}
ARCHIVE = Path("/var/lib/bros-install/media/craft.tar.zst")

def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()

def allowed(name, app):
    return (name in (f"bin/{app}", f"bin/{app}-cli", f"share/applications/ai.storyteller.{app}.desktop") or
            re.fullmatch(r"share/icons/hicolor/(?:[0-9]+x[0-9]+|scalable)/apps/ai\.storyteller\." + app + r"\.(?:png|svg)", name))

def install(app, jobs, progress):
    if app not in APPS or os.geteuid() == 0:
        raise ValueError("Use a signed-in desktop account")
    prefix = Path.home() / ".local"
    manifest = jobs / (".files-" + app)
    old = json.loads(manifest.read_text()) if manifest.exists() else {}
    files = {}
    with tempfile.TemporaryDirectory(dir=jobs) as directory:
        staging = Path(directory)
        with tarfile.open(ARCHIVE, "r|zst") as archive:
            for member in archive:
                name = member.name
                if not allowed(name, app):
                    continue
                if not member.isfile() or name in files:
                    raise ValueError("Invalid Craft archive")
                out = staging / name
                out.parent.mkdir(parents=True, exist_ok=True)
                with archive.extractfile(member) as src, out.open("wb") as dest:
                    if name.endswith(".desktop"):
                        dest.write(src.read().replace(b"/usr/local/bin/", b""))
                    else:
                        shutil.copyfileobj(src, dest)
                out.chmod(0o755 if name.startswith("bin/") else 0o644)
                files[name] = digest(out)
                progress(min(.75, .15 * len(files)))
        if not {f"bin/{app}", f"bin/{app}-cli", f"share/applications/ai.storyteller.{app}.desktop"} <= files.keys():
            raise ValueError("Incomplete Craft payload")
        for name, sha in files.items():
            dest = prefix / name
            if dest.is_symlink() or (dest.exists() and digest(dest) not in {old.get(name), sha}):
                raise ValueError("An existing Craft file has local changes")
        for name, sha in files.items():
            dest = prefix / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            # Stage in the destination directory, including when XDG_STATE_HOME is on another volume.
            with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as tmp:
                temp = Path(tmp.name)
            try:
                shutil.copy2(staging / name, temp)
                os.replace(temp, dest)
            finally:
                temp.unlink(missing_ok=True)
        new = manifest.with_suffix(".new")
        new.write_text(json.dumps(files))
        os.replace(new, manifest)

def uninstall(app, jobs):
    if app not in APPS or os.geteuid() == 0:
        raise ValueError("Use a signed-in desktop account")
    manifest = jobs / (".files-" + app)
    if not manifest.exists():
        return
    for name, sha in json.loads(manifest.read_text()).items():
        dest = Path.home() / ".local" / name
        if allowed(name, app) and dest.is_file() and not dest.is_symlink() and digest(dest) == sha:
            dest.unlink()
    manifest.unlink()
