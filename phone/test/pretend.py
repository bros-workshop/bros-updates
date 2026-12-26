"""A pretend phone: what page.js says to the PC, over a plain socket."""
# testguard: not-an-entry-point
import base64
import secrets
import socket
import struct

import sealed


class Shut(Exception):
    """The PC closed the line without an answer."""


class Phone:
    def __init__(self, address, me=None, kind="iphone", name="iPhone"):
        rest, _, key = address.partition("#")
        host, _, self.path = rest.removeprefix("http://").partition("/")
        self.host, port = host.split(":")
        self.port, self.key = int(port), base64.urlsafe_b64decode(key + "=")
        self.me, self.kind, self.name = me or secrets.token_hex(16), kind, name
        self.line, self.number = None, 0

    def shut(self):
        if self.line:
            self.line.close()
            self.line = None

    def raw(self, request):
        """Send bytes, return everything that comes back."""
        with socket.create_connection((self.host, self.port), 5) as line:
            line.sendall(request)
            line.shutdown(socket.SHUT_WR)
            back = b""
            try:
                while part := line.recv(65536):
                    back += part
            except ConnectionResetError:
                pass
            return back

    def post(self, action, body):
        if not self.line:
            self.line = socket.create_connection((self.host, self.port), 10)
        self.line.sendall(f"POST /{self.path}/{action} HTTP/1.1\r\nHost: {self.host}:{self.port}\r\nContent-Length: {len(body)}\r\n\r\n".encode() + body)
        back = b""
        while b"\r\n\r\n" not in back:
            part = self.line.recv(65536)
            if not part:
                self.line.close()
                self.line = None
                raise Shut
            back += part
        head, _, rest = back.partition(b"\r\n\r\n")
        size = int(head.lower().split(b"content-length: ")[1].split(b"\r\n")[0])
        while len(rest) < size:
            rest += self.line.recv(1 << 20)
        return rest

    def hello(self):
        """What the page does: say hi, and at once ask what's new. The second one shows that it has the key."""
        head = self.hi()
        self.ask({"do": "wait", "seen": -1})
        return head

    def hi(self):
        salt = secrets.token_bytes(16)
        first = sealed.subkey(self.key, salt)
        back = self.post("hi", salt + sealed.seal(first, 0, sealed.pack({"me": self.me, "kind": self.kind, "name": self.name})))
        key = sealed.subkey(first, back[:16])
        self.up, self.down = sealed.subkey(key, sealed.UP), sealed.subkey(key, sealed.DOWN)
        head, _ = sealed.unpack(sealed.unseal(self.down, 0, back[16:]))
        self.session, self.number = head["session"], 0
        return head

    def ask(self, head, body=b""):
        self.number += 1
        self.last = struct.pack("<Q", self.number) + sealed.seal(self.up, self.number, sealed.pack(head, body))
        back = self.post(self.session, self.last)
        head, load = sealed.unpack(sealed.unseal(self.down, self.number, back))
        return head, bytes(load)

    def send(self, name, body, piece=1 << 20, kind="image/jpeg"):
        mark = secrets.token_hex(8)
        answer, _ = self.ask({"do": "send", "files": [{"id": mark, "name": name, "size": len(body), "kind": kind}]})
        if "problem" in answer:
            return answer
        at = 0
        while True:
            answer, _ = self.ask({"do": "put", "id": mark, "at": at}, body[at:at + piece])
            if answer.get("done") or "problem" in answer:
                return answer
            at = answer["have"]
