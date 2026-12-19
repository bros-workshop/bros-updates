"""Read only the Firefox session header. Never enumerate browser tabs or save window IDs."""
import ctypes
import os
from pathlib import Path
import stat

# Firefox excludes private windows from the on-disk recovery list. Require a
# nonempty list from this process, newer than any observed Firefox close.
PREFIX = b'{"version":["sessionrestore",1],"windows":[{'


def restore_env():
    # Firefox consumes this flag by writing false. A plain default then loses
    # to that saved false on the second restore. Lock only this process's
    # one-shot flag, never the user's startup page or session preferences.
    once = 'pref("browser.sessionstore.resume_session_once", true, locked);'
    return dict(os.environ, MOZ_DEFAULT_PREFS=os.environ.get("MOZ_DEFAULT_PREFS", "") + "\n" + once)


def ordinary(pid, since):
    proc = Path("/proc") / str(int(pid))
    if (proc/"exe").readlink() != Path("/usr/lib/firefox/firefox"):
        return False
    for fd in (proc/"fd").iterdir():
        try:
            lock = fd.readlink()
            if lock.name != ".parentlock":
                continue
            path = lock.parent/"sessionstore-backups/recovery.jsonlz4"
            with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb", buffering=0) as file:
                info = os.fstat(file.fileno())
                if not stat.S_ISREG(info.st_mode) or info.st_mtime_ns < max(since, lock.stat().st_mtime_ns):
                    continue
                data = file.read(64)
            if not data.startswith(b"mozLz40\0") or len(data) < 13:
                continue
            # Decode only up to the opening brace. Unknown formats fail closed.
            buf = ctypes.create_string_buffer(len(PREFIX))
            decoder = ctypes.CDLL("liblz4.so.1").LZ4_decompress_safe_partial
            decoder.argtypes = [ctypes.c_char_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int]
            if decoder(data[12:], buf, len(data)-12, len(buf), len(buf)) == len(buf):
                return buf.raw == PREFIX
        except OSError:
            continue
    return False
