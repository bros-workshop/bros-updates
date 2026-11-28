"""A minimal D-Bus client in pure python (stdlib only): EXTERNAL auth over a unix socket, method calls,
AddMatch, signal parsing. Enough for UPower (OnBattery), power-profiles-daemon (ActiveProfile) and Feral
GameMode (ClientCount) as non-blocking event sources in bro-sendd's select loop.

Wire format: https://dbus.freedesktop.org/doc/dbus-specification.html#message-protocol
Little-endian only (we write 'l'; we read both)."""
import os
import socket
import struct

METHOD_CALL, METHOD_RETURN, ERROR, SIGNAL = 1, 2, 3, 4
_ALIGN = {"y": 1, "b": 4, "n": 2, "q": 2, "i": 4, "u": 4, "x": 8, "t": 8, "d": 8, "h": 4,
          "s": 4, "o": 4, "g": 1, "a": 4, "(": 8, "{": 8, "v": 1}
_FMT = {"y": "B", "b": "I", "n": "h", "q": "H", "i": "i", "u": "I", "x": "q", "t": "Q", "d": "d", "h": "I"}


class DBusError(Exception):
    pass


def _split_sig(sig: str) -> list[str]:
    """'sa{sv}as' -> ['s', 'a{sv}', 'as']"""
    out, i = [], 0
    while i < len(sig):
        j = _one(sig, i)
        out.append(sig[i:j])
        i = j
    return out


def _one(sig: str, i: int) -> int:
    c = sig[i]
    if c == "a":
        return _one(sig, i + 1)
    if c in "({":
        close = ")" if c == "(" else "}"
        depth, j = 0, i
        while True:
            if sig[j] in "({":
                depth += 1
            elif sig[j] in ")}":
                depth -= 1
                if depth == 0:
                    return j + 1
            j += 1
    return i + 1


# ------------------------------------------------------------------------------------- marshaling
class _W:
    def __init__(self):
        self.b = bytearray()

    def pad(self, n):
        self.b += b"\0" * ((-len(self.b)) % n)

    def put(self, t: str, v):
        if t in _FMT:
            self.pad(_ALIGN[t])
            self.b += struct.pack("<" + _FMT[t], int(v) if t != "d" else float(v))
        elif t in "so":
            e = v.encode()
            self.pad(4)
            self.b += struct.pack("<I", len(e)) + e + b"\0"
        elif t == "g":
            e = v.encode()
            self.b += bytes([len(e)]) + e + b"\0"
        elif t == "v":
            sig, val = v
            self.put("g", sig)
            self.put(sig, val)
        elif t.startswith("a"):
            self.pad(4)
            at = len(self.b)
            self.b += b"\0\0\0\0"
            el = t[1:]
            self.pad(_ALIGN[el[0]])
            start = len(self.b)
            items = v.items() if el.startswith("{") else v
            for it in items:
                self.put(el, it)
            struct.pack_into("<I", self.b, at, len(self.b) - start)
        elif t.startswith("(") or t.startswith("{"):
            self.pad(8)
            for sub, val in zip(_split_sig(t[1:-1]), v):
                self.put(sub, val)
        else:
            raise DBusError(f"cannot marshal {t}")


class _R:
    def __init__(self, data: bytes, pos: int = 0, le: bool = True):
        self.d, self.p, self.e = data, pos, "<" if le else ">"

    def align(self, n):
        self.p += (-self.p) % n

    def get(self, t: str):
        if t in _FMT:
            self.align(_ALIGN[t])
            sz = struct.calcsize(_FMT[t])
            v = struct.unpack_from(self.e + _FMT[t], self.d, self.p)[0]
            self.p += sz
            return bool(v) if t == "b" else v
        if t in "so":
            self.align(4)
            n = struct.unpack_from(self.e + "I", self.d, self.p)[0]
            s = self.d[self.p + 4:self.p + 4 + n].decode(errors="replace")
            self.p += 4 + n + 1
            return s
        if t == "g":
            n = self.d[self.p]
            s = self.d[self.p + 1:self.p + 1 + n].decode()
            self.p += n + 2
            return s
        if t == "v":
            sig = self.get("g")
            return self.get(sig)
        if t.startswith("a"):
            self.align(4)
            n = struct.unpack_from(self.e + "I", self.d, self.p)[0]
            self.p += 4
            el = t[1:]
            self.align(_ALIGN[el[0]])
            end = self.p + n
            if el.startswith("{"):
                out = {}
                while self.p < end:
                    k, v = self.get(el)
                    out[k] = v
                return out
            out = []
            while self.p < end:
                out.append(self.get(el))
            return out
        if t.startswith("(") or t.startswith("{"):
            self.align(8)
            return tuple(self.get(s) for s in _split_sig(t[1:-1]))
        raise DBusError(f"cannot unmarshal {t}")


def encode(mtype: int, serial: int, *, path=None, interface=None, member=None, destination=None,
           signature: str = "", body: tuple = (), reply_serial=None) -> bytes:
    bw = _W()
    for t, v in zip(_split_sig(signature), body):
        bw.put(t, v)
    fields = []
    if path: fields.append((1, ("o", path)))
    if interface: fields.append((2, ("s", interface)))
    if member: fields.append((3, ("s", member)))
    if reply_serial is not None: fields.append((5, ("u", reply_serial)))
    if destination: fields.append((6, ("s", destination)))
    if signature: fields.append((8, ("g", signature)))
    hw = _W()
    hw.b += struct.pack("<cBBBII", b"l", mtype, 0, 1, len(bw.b), serial)
    hw.put("a(yv)", fields)
    hw.pad(8)
    return bytes(hw.b) + bytes(bw.b)


def decode(buf: bytes):
    """-> (message dict, bytes consumed) or (None, 0) if incomplete."""
    if len(buf) < 16:
        return None, 0
    le = buf[0:1] == b"l"
    e = "<" if le else ">"
    mtype, flags, ver, blen, serial, flen = struct.unpack_from(e + "BBBIII", buf, 1)
    hdr_end = 16 + flen
    hdr_end += (-hdr_end) % 8
    total = hdr_end + blen
    if len(buf) < total:
        return None, 0
    r = _R(buf[:hdr_end], 12, le)
    fields = dict(r.get("a(yv)"))
    msg = {"type": mtype, "serial": serial, "path": fields.get(1), "interface": fields.get(2),
           "member": fields.get(3), "error": fields.get(4), "reply_serial": fields.get(5),
           "sender": fields.get(7), "signature": fields.get(8, ""), "body": ()}
    if msg["signature"]:
        br = _R(buf[hdr_end:total], 0, le)
        try:
            msg["body"] = tuple(br.get(t) for t in _split_sig(msg["signature"]))
        except (struct.error, IndexError, DBusError, UnicodeDecodeError):
            msg["body"] = ()
    return msg, total


# ------------------------------------------------------------------------------------- connection
def bus_address(system: bool) -> str | None:
    if system:
        a = os.environ.get("DBUS_SYSTEM_BUS_ADDRESS", "unix:path=/run/dbus/system_bus_socket")
    else:
        a = os.environ.get("DBUS_SESSION_BUS_ADDRESS") or f"unix:path={os.environ.get('XDG_RUNTIME_DIR', f'/run/user/{os.getuid()}')}/bus"
    for part in a.split(";"):
        if part.startswith("unix:"):
            kv = dict(x.split("=", 1) for x in part[5:].split(",") if "=" in x)
            if "path" in kv:
                return kv["path"]
            if "abstract" in kv:
                return "\0" + kv["abstract"]
    return None


class Bus:
    """Blocking setup (auth, Hello), then non-blocking: feed() after select() says readable."""

    def __init__(self, system: bool, timeout: float = 2.0):
        path = bus_address(system)
        if not path:
            raise DBusError("no usable bus address")
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(timeout)
        self.sock.connect(path)
        self.sock.sendall(b"\0AUTH EXTERNAL " + str(os.getuid()).encode().hex().encode() + b"\r\n")
        line = self._readline()
        if not line.startswith(b"OK"):
            raise DBusError(f"auth failed: {line!r}")
        self.sock.sendall(b"BEGIN\r\n")
        self.buf = b""
        self.serial = 0
        self.pending: list[dict] = []
        self.unique = self.call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "Hello")[0]

    def _readline(self) -> bytes:
        b = b""
        while not b.endswith(b"\r\n"):
            c = self.sock.recv(1)
            if not c:
                raise DBusError("bus closed during auth")
            b += c
        return b

    def fileno(self) -> int:
        return self.sock.fileno()

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass

    def send(self, **kw) -> int:
        self.serial += 1
        self.sock.sendall(encode(METHOD_CALL, self.serial, **kw))
        return self.serial

    def call(self, dest, path, iface, member, signature="", body=(), timeout=2.0):
        """Blocking call; signals that arrive meanwhile are queued for messages()."""
        serial = self.send(destination=dest, path=path, interface=iface, member=member, signature=signature, body=body)
        self.sock.settimeout(timeout)
        try:
            while True:
                for m in self._drain():
                    if m["reply_serial"] == serial and m["type"] in (METHOD_RETURN, ERROR):
                        if m["type"] == ERROR:
                            raise DBusError(f"{m['error']}: {m['body'][0] if m['body'] else ''}")
                        return m["body"]
                    self.pending.append(m)
                chunk = self.sock.recv(65536)
                if not chunk:
                    raise DBusError("bus closed")
                self.buf += chunk
        except socket.timeout:
            raise DBusError(f"timeout calling {member}") from None
        finally:
            self.sock.settimeout(None)

    def _drain(self):
        out = []
        while True:
            m, n = decode(self.buf)
            if not m:
                return out
            self.buf = self.buf[n:]
            out.append(m)

    def add_match(self, rule: str):
        self.call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "AddMatch", "s", (rule,))

    def get_property(self, dest, path, iface, prop):
        return self.call(dest, path, "org.freedesktop.DBus.Properties", "Get", "ss", (iface, prop))[0]

    def name_has_owner(self, name: str) -> bool:
        return bool(self.call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                              "NameHasOwner", "s", (name,))[0])

    def feed(self) -> list[dict]:
        """Read what is available (call after select). Raises DBusError when the bus went away."""
        self.sock.setblocking(False)
        try:
            while True:
                try:
                    chunk = self.sock.recv(65536)
                except BlockingIOError:
                    break
                if not chunk:
                    raise DBusError("bus closed")
                self.buf += chunk
        finally:
            self.sock.setblocking(True)
        out, self.pending = self.pending, []
        return out + self._drain()
