"""The small web server behind the code: the one program a stranger can talk to. It lives in a locked room (room.py).

It speaks HTTP, checks the code and unseals what a phone says. What the phone wants goes to Phone (front.py) over one
pipe, and Phone decides: this program has no files, no way out and nothing to start.

A request that isn't ours gets a closed connection and not one byte. Ours are all POSTs with a sealed body (sealed.py),
except the first, which fetches the page.

    server.py DOOR PIPE    the numbers of the listening socket and the pipe, both open already
"""
import asyncio
import base64
import hashlib
import ipaddress
import itertools
import re
import secrets
import socket
import struct
import sys
import time

import room
import sealed

PIECE = 1 << 20        # bytes of a file in one request
MOST = PIECE + 65536   # bytes of any request, and of anything on the pipe
PEOPLE = 24            # open connections,
EACH = 8               # and from one address
FIRST = 10             # seconds for a new connection to show an address of ours
QUIET = 60             # seconds between two requests
BODY = 120             # seconds for a request's body to arrive, or its answer to leave
WAIT = 25              # seconds a quiet page's question stays open
STAY = 40              # seconds without a word before a phone counts as gone
WAITING = 64           # hellos of one code that nobody has followed up yet,
SOON = 10              # and seconds until one doesn't count anymore


async def take(reader):
    """One message off the pipe."""
    size = struct.unpack("<I", await reader.readexactly(4))[0]
    if size > MOST + 65536:
        raise sealed.Broken("too long")
    return sealed.unpack(await reader.readexactly(size))


def give(writer, head, body=b""):
    message = sealed.pack(head, body)
    writer.write(struct.pack("<I", len(message)))
    writer.write(message)


class Session:
    def __init__(self, code, key, owner, about):
        self.code, self.owner, self.about = code, owner, about
        self.up, self.down = sealed.subkey(key, sealed.UP), sealed.subkey(key, sealed.DOWN)
        self.name = secrets.token_urlsafe(6)
        self.top, self.used = 0, set()
        self.until = time.monotonic() + SOON    # for its first message

    def once(self, number):
        """True the first time a number comes by. Late ones count while they're near the newest."""
        if number in self.used or number + 4096 < self.top or number < 1:
            return False
        self.used.add(number)
        if number > self.top:
            self.top = number
            if len(self.used) > 8192:
                self.used = {n for n in self.used if n + 4096 >= number}
        return True


class Code:
    def __init__(self, token):
        self.token, self.key, self.kept, self.until = token, b"", False, 0
        self.owner = ""       # The page that opened a one-time code. Nobody else gets in with it.
        self.session = None
        self.waiting = {}     # Sessions that nobody has said a word in yet, by name,
        self.salts = set()    # and every hello so far. Each counts once.

    def alive(self):
        return self.kept or self.session is not None or time.monotonic() < self.until

    def admits(self, owner):
        return self.kept or not self.owner or secrets.compare_digest(self.owner.encode(), owner.encode())


class Server:
    def __init__(self, page, icon, pipe, host, network):
        self.page, self.icon, self.pipe, self.host = page, icon, pipe, host.encode()
        self.network = ipaddress.ip_network(network)
        self.codes, self.offers, self.about = {}, [], {}
        self.version = 0
        self.news = asyncio.Condition()
        self.asks, self.waiting = itertools.count(1), {}
        self.lines = {}          # each connection: its address, and whether it has shown one of ours
        inline = re.findall(rb"<script>(.*?)</script>", page, re.S)
        scripts = " ".join(f"'sha256-{base64.b64encode(hashlib.sha256(s).digest()).decode()}'" for s in inline)
        self.rules = ("default-src 'none'; connect-src 'self'; img-src 'self' blob: data:; media-src blob:; "
                      f"style-src 'unsafe-inline'; script-src {scripts}; base-uri 'none'; form-action 'none'; "
                      "frame-ancestors 'none'")

    # ---- Phone, on the pipe ----
    async def follow(self, reader):
        while True:
            head, body = await take(reader)
            op = head["op"]
            if op == "answer":
                answer = self.waiting.pop(head["n"], None)
                if answer and not answer.done():
                    answer.set_result((head["is"], bytes(body)))
            elif op == "code":
                code = self.codes.setdefault(head["token"], Code(head["token"]))
                code.key, code.kept, code.until = base64.b64decode(head["key"]), head["kept"], time.monotonic() + head["left"]
                await self.change()
            elif op == "forget":
                code = self.codes.pop(head["token"], None)
                if code:
                    code.session = None
                    code.waiting.clear()
            elif op == "show":
                self.offers, self.about = head["offers"], head["about"]
                await self.change()

    async def ask(self, code, do, head, load=b""):
        n = next(self.asks)
        self.waiting[n] = asyncio.get_running_loop().create_future()
        try:
            give(self.pipe, {**head, "n": n, "code": code.token, "do": do}, load)
            await self.pipe.drain()
            return await asyncio.wait_for(self.waiting[n], BODY)
        finally:
            self.waiting.pop(n, None)

    def tell(self, code, do, **more):
        give(self.pipe, {**more, "n": 0, "code": code.token, "do": do})

    async def change(self):
        async with self.news:
            self.version += 1
            self.news.notify_all()

    # ---- the phone, or whoever it is ----
    def crowded(self, address):
        """Room for one more? Whoever has shown an address of ours goes before somebody who hasn't yet."""
        if sum(a == address for a, _ in self.lines.values()) >= EACH:
            return True
        if len(self.lines) >= PEOPLE:
            stranger = next((w for w, (_, known) in self.lines.items() if not known), None)
            if not stranger:
                return True
            del self.lines[stranger]
            stranger.transport.abort()
        return False

    async def line(self, reader, writer):
        peer = writer.get_extra_info("peername")
        if not peer or ipaddress.ip_address(peer[0]) not in self.network or self.crowded(peer[0]):
            writer.transport.abort()
            return
        self.lines[writer] = (peer[0], False)
        try:
            while await self.request(reader, writer, peer[0]):
                pass
        except (asyncio.IncompleteReadError, asyncio.LimitOverrunError, asyncio.TimeoutError, OSError, ValueError, UnicodeError,
                MemoryError):
            pass
        finally:
            self.lines.pop(writer, None)
            writer.close()

    async def request(self, reader, writer, peer):
        known = self.lines[writer][1]
        head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), QUIET if known else FIRST)
        lines = head.split(b"\r\n")
        found = re.fullmatch(rb"(GET|POST) /([\w-]{6,24})(?:/([\w.-]{1,24}))? HTTP/1\.1", lines[0])
        code = self.codes.get(found[2].decode()) if found else None
        fields = [(k.strip().lower(), v.strip()) for k, _, v in (l.partition(b":") for l in lines[1:] if l)]
        values = dict(fields)
        # A page from somewhere else can make a browser call here, but it can't hide its own name while it does.
        if not code or not code.alive() or len(values) != len(fields) or values.get(b"host") != self.host \
                or values.get(b"origin", b"http://" + self.host) != b"http://" + self.host or writer not in self.lines:
            return False
        self.lines[writer] = (peer, True)
        verb, action = found[1], (found[3] or b"").decode()
        if verb == b"GET":
            if action == "icon.png":
                await self.answer(writer, self.icon, "image/png")
            elif not action:
                # Whoever has the address gets the page. It holds nothing private, and only the key gets any further.
                await self.answer(writer, self.page.replace(b"ICON", f"/{code.token}/icon.png".encode()),
                                  "text/html; charset=utf-8")
            else:
                return False
            return True
        size = values.get(b"content-length", b"")
        if not re.fullmatch(rb"\d{1,8}", size) or int(size) > (MOST if action != "hi" else 4096) or b"transfer-encoding" in values:
            return False
        if values.get(b"expect", b"").lower() == b"100-continue":
            writer.write(b"HTTP/1.1 100 Continue\r\n\r\n")
        body = await asyncio.wait_for(reader.readexactly(int(size)), BODY)
        if action == "hi":
            reply = self.hello(code, body)
        elif code.session and action == code.session.name:
            reply = await self.talk(code.session, body, peer)
        elif action in code.waiting and code.waiting[action].until > time.monotonic():
            reply = await self.talk(code.waiting[action], body, peer)
        else:
            reply = None
        if reply is None:
            return False
        await self.answer(writer, reply, "application/octet-stream")
        return True

    async def answer(self, writer, body, kind):
        # "same-origin", because with "no-referrer" a browser may leave our own page's name out of Origin.
        head = (f"HTTP/1.1 200 OK\r\nContent-Type: {kind}\r\nContent-Length: {len(body)}\r\nCache-Control: no-store\r\n"
                "Referrer-Policy: same-origin\r\nX-Content-Type-Options: nosniff\r\nCross-Origin-Resource-Policy: same-origin\r\n")
        if kind.startswith("text/html"):
            head += f"Content-Security-Policy: {self.rules}\r\n"
        writer.write(head.encode() + b"\r\n")
        writer.write(body)
        await asyncio.wait_for(writer.drain(), BODY)

    def hello(self, code, body):
        """Open a session for whoever says hi, and let it wait. Somebody who overheard a hello can say it again without the key,
        so it changes nothing yet: the phone is here once talk() has a message that only the key could make."""
        salt = bytes(body[:16])
        first = sealed.subkey(code.key, salt)
        head, _ = sealed.unpack(sealed.unseal(first, 0, body[16:]))
        owner = str(head.get("me", ""))[:64]
        if len(owner) < 16 or not code.admits(owner) or salt in code.salts:
            return None
        code.salts.add(salt)
        ours = secrets.token_bytes(16)    # New for every answer, so no two are ever sealed with the same key.
        fresh = Session(code, sealed.subkey(first, ours), owner, {"name": str(head.get("name", ""))[:60], "kind": str(head.get("kind", ""))[:20]})
        code.waiting = {name: one for name, one in code.waiting.items() if one.until > time.monotonic()} | {fresh.name: fresh}
        if len(code.waiting) > WAITING:
            del code.waiting[next(iter(code.waiting))]
        return ours + sealed.seal(fresh.down, 0, sealed.pack({"session": fresh.name, "piece": PIECE, "kept": code.kept, **self.about}))

    def enter(self, session, peer):
        """Its first message is good, so this is the phone. The session it had before ends here."""
        code = session.code
        del code.waiting[session.name]
        if not code.admits(session.owner):
            return False
        code.owner, code.session = session.owner, session
        self.tell(code, "hello", peer=peer, **session.about)
        return True

    async def talk(self, session, body, peer):
        number = struct.unpack_from("<Q", body)[0] if len(body) >= 8 else 0
        head, load = sealed.unpack(sealed.unseal(session.up, number, body[8:]))
        if not session.once(number) or (session is not session.code.session and not self.enter(session, peer)):
            return None
        do = head.get("do")
        if do == "wait":
            reply = await self.wait(session, head.get("seen")), b""
        elif do in ("send", "put", "stop", "text", "get", "bye"):
            reply = await self.ask(session.code, do, {k: v for k, v in head.items() if k in ("files", "id", "at", "text")}, load)
        else:
            return None
        return sealed.seal(session.down, number, sealed.pack(*reply))

    async def wait(self, session, seen):
        """The page asks what's new and the answer waits until something is."""
        self.tell(session.code, "here")
        try:
            async with self.news:
                await asyncio.wait_for(self.news.wait_for(lambda: self.version != seen), WAIT)
        except asyncio.TimeoutError:
            pass
        return {"seen": self.version, "offers": self.offers, "kept": session.code.kept}


async def main(door, pipe):
    import page
    whole, icon = page.whole(), page.icon()
    reader, writer = await asyncio.open_connection(sock=socket.socket(fileno=int(pipe)), limit=MOST * 2)
    door = socket.socket(fileno=int(door))
    start, _ = await take(reader)
    server = Server(whole, icon, writer, "%s:%d" % door.getsockname(), start["network"])
    await asyncio.start_server(server.line, sock=door, limit=16384)
    key = sealed.subkey(bytes(32), bytes(16))
    sealed.unseal(key, 1, sealed.seal(key, 1, b""))     # OpenSSL reads its settings the first time. After the lock it can't.
    asyncio.get_running_loop().set_exception_handler(lambda loop, about: None)   # It would look for the source to print it.
    room.lock()
    give(writer, {"do": "ready", "n": 0, "code": ""})
    try:
        await server.follow(reader)
    except (asyncio.IncompleteReadError, OSError):
        pass            # Phone is gone, and so are we.


if __name__ == "__main__":
    asyncio.run(main(*sys.argv[1:]))
