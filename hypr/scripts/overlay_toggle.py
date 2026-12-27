"""One Linux FIFO per overlay doubles as its lock and close request queue."""
import fcntl
import os
import stat


def open_or_close(name):
    runtime = os.environ.get("XDG_RUNTIME_DIR") or "/tmp"
    path = os.path.join(runtime, f"{name}-{os.getuid()}.fifo")
    try:
        os.mkfifo(path, 0o600)
    except FileExistsError:
        pass

    # Open both ends before competing for the lock. Even during GTK imports
    # the winner can receive a close. The last close drops all queued bytes.
    fd = os.open(path, os.O_RDWR | os.O_NONBLOCK | os.O_NOFOLLOW)
    pipe = os.fdopen(fd, "rb", buffering=0)
    info = os.fstat(fd)
    if not stat.S_ISFIFO(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        pipe.close()
        raise PermissionError(f"Expected a private FIFO at {path}")
    # On Linux lockf and flock are independent. Serialize just the handoff
    # so a new owner can drain leftover bytes before any new close is sent.
    # flock alone stays held through imports, the event loop and cleanup.
    fcntl.lockf(fd, fcntl.LOCK_EX)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        with pipe:
            try:
                os.write(fd, b"x")
            except BlockingIOError:
                pass  # Already full of close requests.
        raise SystemExit(0)
    while pipe.read(4096):
        pass
    fcntl.lockf(fd, fcntl.LOCK_UN)
    return pipe
