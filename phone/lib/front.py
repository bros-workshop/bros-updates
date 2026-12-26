"""Phone's end of the pipe to the page server. Every word on it is treated as a stranger's.

The server says "this phone wants that". Here it's checked, and here the files are read and written. If the server breaks
the rules or dies, it's gone, and the port with it.
"""
import asyncio
import base64
from pathlib import Path
import socket
import subprocess
import time

import inbox
import network as net
import room
import sealed
from server import MOST, PEOPLE, PIECE, STAY, give, take

HERE = Path(__file__).resolve().parent
FILES = 2000           # files in one go
WINDOW = 20_000        # and in one evening
TEXT = 200_000         # letters of a text
LARGEST = 1 << 50


def words(value, most):
    if not isinstance(value, str):
        raise ValueError("not a text")
    return value[:most]


def number(value, most=LARGEST):
    if type(value) is not int or not 0 <= value <= most:
        raise ValueError("not a number we take")
    return value


class Visit:
    """A phone that's here: what it's sending, and when it last said something."""

    def __init__(self):
        self.arrivals, self.heard = {}, time.monotonic()

    def here(self):
        return time.monotonic() - self.heard < STAY


class Front:
    """`desk` hears what happens: hello, begin, moved, arrived, text, taken, gone, let_go, lost. `offers` is what the PC holds out."""

    def __init__(self, folder, desk, codes=(), about=None):
        self.folder, self.desk = folder, desk
        self.codes = {code.token: code for code in codes}
        self.about = about or (lambda: {})
        self.offers = {}
        self.count = 0
        self.listener = self.pipe = self.reader = self.job = None
        self.reads = set()
        self.held = []       # sockets that keep the port to ourselves on every address (network.claim)

    async def listen(self, address, port, network):
        """The port is ours before anybody could be let in. OSError when somebody else has it."""
        door, self.held = net.claim(address, port)
        try:
            with door:
                here = door.getsockname()[1]
                ours, theirs = socket.socketpair()
                with theirs:
                    command = room.command("/usr/bin/python3", "-sB", HERE / "server.py", door.fileno(), theirs.fileno(), show=(HERE, HERE.parent / "page"))
                    self.job = await asyncio.create_subprocess_exec(*command, pass_fds=(door.fileno(), theirs.fileno()), stdin=subprocess.DEVNULL,
                                                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self.reader, self.pipe = await asyncio.open_connection(sock=ours, limit=MOST * 2)
            give(self.pipe, {"op": "start", "network": network})
            for code in self.codes.values():
                self.tell_code(code)
            self.show()
            if (await asyncio.wait_for(take(self.reader), 30))[0].get("do") != "ready":
                raise ValueError
        except (asyncio.IncompleteReadError, asyncio.TimeoutError, OSError, ValueError):
            await self.close()
            raise RuntimeError("the page server's room didn't open")
        self.listener = asyncio.ensure_future(self.follow(self.reader))
        return here

    async def close(self):
        """The port shuts, and every connection with it. Then it's free for others again."""
        listener, self.listener = self.listener, None
        if listener and listener is not asyncio.current_task():
            listener.cancel()
            await asyncio.wait({listener})
        job, pipe, reader, held = self.job, self.pipe, self.reader, self.held
        self.job = self.pipe = self.reader = None
        self.held = []
        try:
            if job and job.returncode is None:
                job.kill()
            if job:
                await job.wait()
            if reader:
                try:             # bubblewrap goes first. The pipe ends when the last one that could answer the port has gone.
                    while await asyncio.wait_for(reader.read(MOST), 10):
                        pass
                except (OSError, asyncio.TimeoutError):
                    pass
                pipe.transport.abort()
        finally:
            for one in held:
                one.close()
        for code in self.codes.values():
            self.leave(code)

    def leave(self, code):
        if code.session:
            for arrival in code.session.arrivals.values():
                arrival.drop()
            code.session = None

    # ---- to the server ----
    def tell(self, head):
        if self.pipe:
            give(self.pipe, head)

    def tell_code(self, code):
        self.tell({"op": "code", "token": code.token, "key": base64.b64encode(code.key).decode(), "kept": code.kept,
                   "left": max(0, code.until - time.monotonic())})

    def add(self, code):
        self.codes[code.token] = code
        self.tell_code(code)

    def forget(self, code):
        self.leave(code)
        self.codes.pop(code.token, None)
        self.tell({"op": "forget", "token": code.token})

    def show(self):
        """What the page may know. Never where a file is."""
        self.tell({"op": "show", "about": self.about(), "offers": [{k: o[k] for k in ("id", "name", "size", "kind", "text") if k in o}
                                                                  for o in self.offers.values()]})

    def moving(self):
        """Files still on their way in, from a phone we heard a moment ago."""
        return any(not a.path for c in self.codes.values() if c.session and c.session.here()
                   for a in c.session.arrivals.values())

    # ---- from the server ----
    async def follow(self, reader):
        try:
            while True:
                head, load = await take(reader)
                do, code, n = head["do"], self.codes.get(words(head["code"], 40)), number(head["n"])
                if do == "hello" and code:
                    self.hello(code, head)
                elif do == "here" and code and code.session:
                    code.session.heard = time.monotonic()
                elif do == "get" and n:
                    if len(self.reads) >= PEOPLE:
                        await asyncio.wait(self.reads, return_when=asyncio.FIRST_COMPLETED)
                    job = asyncio.ensure_future(self.reply(n, code, do, head, load))   # A slow disk holds up nobody else.
                    self.reads.add(job)
                    job.add_done_callback(self.reads.discard)
                elif n:
                    await self.reply(n, code, do, head, load)
        except Exception:       # Whatever went wrong: with nobody at this end, there's no server and no port.
            pass
        if self.listener:       # It died or talked nonsense, and wasn't told to go.
            await self.desk.let_go()
            try:
                await self.close()
            finally:
                self.desk.lost()

    async def reply(self, n, code, do, head, load):
        act = {"send": self.send, "put": self.put, "stop": self.stop, "text": self.text, "get": self.get, "bye": self.bye}.get(do)
        result, extra = {"problem": "odd"}, b""
        try:
            if act and code and code.session:
                code.session.heard = time.monotonic()
                result, extra = await act(code, head, load)
        except inbox.Full as full:
            result = {"problem": "full", "missing": full.missing}
        except OSError:
            result = {"problem": "disk"}
        except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
            pass
        if self.pipe:
            give(self.pipe, {"op": "answer", "n": n, "is": result}, extra)
            await self.pipe.drain()

    def hello(self, code, head):
        # The same phone may be back from a reload or a lock. What it was sending goes on where it stopped.
        visit = Visit()
        visit.arrivals = code.session.arrivals if code.session else {}
        name, kind = words(head["name"], 60), words(head["kind"], 20)
        code.session, code.seen, code.peer = visit, time.time(), str(inbox.address(head["peer"]))
        code.name = inbox.clean(name) if name else code.name or "Phone"
        code.kind = kind if kind in ("iphone", "ipad", "android") else "phone"
        self.desk.hello(code)

    async def send(self, code, head, load):
        """The names and sizes of what's coming. The answer says how much of each is here already."""
        files, arrivals = head["files"], code.session.arrivals
        if not isinstance(files, list) or not 0 < len(files) <= FILES:
            raise ValueError
        rows = {}
        for file in files:
            when = file.get("when")
            when = when / 1000 if isinstance(when, (int, float)) and 0 < when / 1000 < time.time() + 86400 else None
            rows[words(file["id"], 40)] = words(file["name"], 1000), number(file["size"]), when, words(file.get("kind") or "", 80)
        fresh = {mark: row for mark, row in rows.items() if mark not in arrivals}
        coming = sum(a.size - a.have for c in self.codes.values() if c.session for a in c.session.arrivals.values() if not a.path)
        left = inbox.room(self.folder, coming) - sum(size for _, size, _, _ in fresh.values())
        if fresh and left < 0:
            raise inbox.Full(-left)
        self.count += len(fresh)
        if self.count > WINDOW:
            raise ValueError
        for mark, row in fresh.items():
            arrivals[mark] = inbox.Arrival(self.folder, *row)
        if fresh:
            self.desk.begin(code, [arrivals[mark] for mark in fresh])
        return {"have": {mark: arrivals[mark].have for mark in rows}}, b""

    async def put(self, code, head, load):
        arrival = code.session.arrivals[words(head["id"], 40)]
        have = arrival.write(number(head["at"]), load)
        done = have == arrival.size
        if done and not arrival.path:
            arrival.finish()
            self.desk.arrived(code, arrival)
        else:
            self.desk.moved(code, arrival)
        return {"have": have, "done": done}, b""

    async def stop(self, code, head, load):
        for mark, arrival in list(code.session.arrivals.items()):
            if not arrival.path:
                arrival.drop()
                del code.session.arrivals[mark]
        self.desk.moved(code, None)
        return {}, b""

    async def text(self, code, head, load):
        text = words(head["text"], TEXT + 1)
        if not text.strip() or len(text) > TEXT:
            raise ValueError
        self.desk.text(code, text)
        return {}, b""

    async def get(self, code, head, load):
        offer, at = self.offers[words(head["id"], 40)], number(head["at"])
        if "file" not in offer:
            raise ValueError
        body = await asyncio.to_thread(read, offer["file"], at)
        if at + len(body) >= offer["size"] or not body:
            self.desk.taken(code, offer)
        return {"size": offer["size"]}, body

    async def bye(self, code, head, load):
        code.session.heard = time.monotonic() - STAY
        self.desk.gone(code)
        return {}, b""


def read(path, at):
    with open(path, "rb") as file:
        file.seek(at)
        return file.read(PIECE)
