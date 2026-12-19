"""One child per approved action. Approved inputs stay in the pipe, never on a command line."""
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import time

from job_store import Store

COMMAND = [sys.executable, "-ISB", str(Path(__file__).with_name("job_worker.py"))]


class Stopped(Exception):
    pass


class Worker:
    def __init__(self, store, row):
        self.store, self.row = store, row
        self.ident = row["id"]
        self.next_at = 0
        self.phase = None

    def check(self):
        if self.store.stopped(self.ident):
            raise Stopped

    def progress(self, phase, **detail):
        self.check()
        now = time.monotonic()
        if phase != self.phase or now >= self.next_at:
            self.phase = phase
            self.store.progress(self.ident, dict(detail, phase=phase))
            self.next_at = now + .33

    def run(self, work):
        with self.store.turn(self.row) as ready:
            try:
                if not ready:
                    raise Stopped
                self.row["state"] = "running"
                self.store.save(self.row)
                result = work(self)
            except Stopped:
                result = dict(state="stopped", reason="stop")
            except Exception:
                result = dict(state="failed", reason="lost")
            self.row.update(result, ended=time.time())
            self.store.save(self.row)
        return self.row


def start(row, lease, approval):
    """Pass a small approved snapshot through a one-way pipe. No user input or path in argv."""
    try:
        packet = json.dumps(dict(row=row, lease=lease, approval=approval), allow_nan=False).encode()
        read, write = os.pipe()
        try:
            with os.fdopen(write, "wb", buffering=0) as pipe:
                if len(packet) > os.fpathconf(write, "PC_PIPE_BUF") or pipe.write(packet) != len(packet):
                    raise OSError("job approval")
            # The request finder may have an active timer. No Python runs in a forked session.
            return subprocess.Popen(COMMAND, stdin=read, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                    pass_fds=(lease,), start_new_session=True)
        finally:
            os.close(read)
    finally:
        os.close(lease)


def serve(owners):
    if not stat.S_ISFIFO(os.fstat(0).st_mode):
        raise ValueError("job approval")
    packet = json.loads(sys.stdin.buffer.read(os.fpathconf(0, "PC_PIPE_BUF") + 1))
    row, lease = packet["row"], packet["lease"]
    store = Store()
    store.prepare()
    if (row.get("state") != "waiting" or store.read(row["id"]) != row or
            not os.path.samestat(os.fstat(lease), (store.run / (row["id"] + ".active")).lstat())):
        raise ValueError("inactive job")
    os.setpriority(os.PRIO_PROCESS, 0, max(15, os.getpriority(os.PRIO_PROCESS, 0)))
    try:
        subprocess.run(["/usr/bin/ionice", "-c", "3", "-p", str(os.getpid())], timeout=1)
    except (OSError, subprocess.TimeoutExpired):
        pass
    work, notify = owners[row["kind"]]
    result = Worker(store, row).run(lambda worker: work(worker, packet["approval"]))
    os.close(lease)
    if not store.visible() and result["state"] != "stopped":
        notify(result)
