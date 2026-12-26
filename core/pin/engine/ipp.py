"""The printer language (IPP) over one connection. Requests, replies, and nothing kept."""
import http.client
import io
from ipaddress import ip_address
import re
import socket
import ssl
import struct
import time
from urllib.parse import urlsplit

from . import mdns

INT, BOOL, ENUM = 0x21, 0x22, 0x23
COLLECTION, TEXT, NAME, KEYWORD, URI, CHARSET, LANGUAGE, MIME = 0x34, 0x41, 0x42, 0x44, 0x45, 0x47, 0x48, 0x49
PRINT_JOB, CREATE_JOB, SEND_DOCUMENT, CANCEL_JOB, GET_JOB, GET_PRINTER = 2, 5, 6, 8, 9, 11
OPERATION, JOB, END = 1, 2, 3
LIMIT = 1 << 20  # The longest answer, its headers and all. A real one is well under a tenth of this.


class Unreachable(OSError):
    """No answer, or no usable one. heard means something answered that this file can't talk to."""

    def __init__(self, text, heard=False):
        super().__init__(text)
        self.heard = heard


class SignIn(Exception):
    """The printer wants a name and password, a department code or a PIN."""


class Refused(Exception):
    def __init__(self, status):
        super().__init__(f"0x{status:04x}")
        self.status = status


def put(tag, name, values):
    out = b""
    for value in values if isinstance(values, list) else [values]:
        if tag == COLLECTION:
            data = b""
        elif tag in (INT, ENUM):
            data = struct.pack(">i", value)
        elif tag == BOOL:
            data = bytes([value])
        else:
            data = value.encode()
        out += struct.pack(">BH", tag, len(name)) + name.encode() + struct.pack(">H", len(data)) + data
        if tag == COLLECTION:
            for member, (kind, inner) in value.items():
                out += b"\x4a\0\0" + struct.pack(">H", len(member)) + member.encode() + put(kind, "", inner)
            out += b"\x37\0\0\0\0"
        name = ""
    return out


def request(operation, uri, fields=(), job=(), version=(2, 0)):
    """fields and job are rows of (tag, name, value or list)."""
    rows = [(CHARSET, "attributes-charset", "utf-8"), (LANGUAGE, "attributes-natural-language", "en"),
            (URI, "printer-uri", uri), *fields]
    out = bytes(version) + struct.pack(">HI", operation, 1) + bytes([OPERATION])
    out += b"".join(put(*row) for row in rows)
    if job:
        out += bytes([JOB]) + b"".join(put(*row) for row in job)
    return out + bytes([END])


def _value(tag, data):
    if tag in (INT, ENUM):
        return struct.unpack(">i", data)[0]
    if tag == BOOL:
        return data != b"\0"
    if tag == 0x32:
        return struct.unpack(">iib", data)  # Resolution: across, down, units.
    if tag == 0x33:
        return struct.unpack(">ii", data)  # Range: low, high.
    if tag in (0x35, 0x36):  # Text or name that carries its own language.
        skip = 2 + struct.unpack(">H", data[:2])[0]
        return data[skip + 2:].decode("utf-8", "replace")
    if 0x40 <= tag < 0x60:
        return data.decode("utf-8", "replace")
    return None if tag < 0x20 else data


def reply(data):
    """Return the status and one dictionary per attribute group. A list only holds several values."""
    if len(data) < 8:
        raise ValueError("Short reply")
    status, at, groups = struct.unpack(">H", data[2:4])[0], 8, []

    def field(at):
        size, = struct.unpack(">H", data[at:at + 2])
        end = at + 2 + size
        if end > len(data):
            raise ValueError("Cut-off reply")
        return data[at + 2:end], end

    def collection(at, depth):
        members, name = {}, None
        while True:
            tag = data[at]
            _, at = field(at + 1)
            raw, at = field(at)
            if tag == 0x37:
                return members, at
            if tag == 0x4a:
                name = raw.decode("utf-8", "replace")
                continue
            if tag == COLLECTION:
                if depth > 8:
                    raise ValueError("Deep reply")
                value, at = collection(at, depth + 1)
            else:
                value = _value(tag, raw)
            members.setdefault(name, []).append(value)

    try:
        name = None
        while (tag := data[at]) != END:
            if tag < 0x10:
                groups.append({})
                at += 1
                continue
            raw, at = field(at + 1)
            name = raw.decode("utf-8", "replace") or name
            raw, at = field(at)
            if tag == COLLECTION:
                value, at = collection(at, 0)
            else:
                value = _value(tag, raw)
            groups[-1].setdefault(name, []).append(value)
    except (IndexError, struct.error) as exc:
        raise ValueError("Unreadable reply") from exc

    def flat(value):
        if isinstance(value, dict):
            return {key: flat(item) for key, item in value.items()}
        if isinstance(value, list):
            value = [flat(item) for item in value if item is not None]
            return value[0] if len(value) == 1 else value or None
        return value
    return status, [flat(group) for group in groups]


def _left(stop):
    if (left := stop - time.monotonic()) <= 0:
        raise TimeoutError("Too slow")
    return left


class _Answer(io.RawIOBase):
    """What the printer says back, read inside one deadline and one size. A socket's own limit starts over at every byte."""

    def __init__(self, sock, stop):
        self.sock, self.raw, self.stop, self.room = sock, sock.makefile("rb", 0), stop, LIMIT

    def makefile(self, _mode):
        return io.BufferedReader(self)

    def readable(self):
        return True

    def readinto(self, buffer):
        if self.stop:
            self.sock.settimeout(_left(self.stop))
        got = self.raw.readinto(buffer)
        self.room -= got
        if self.room < 0:
            raise Unreachable("Too long an answer", heard=True)
        return got

    def close(self):
        self.raw.close()
        super().close()


def _open(host, port, timeout):
    """A printer's own .local name works even when no name service is running here."""
    stop, name = time.monotonic() + timeout, host.lower().rstrip(".")
    places = mdns.resolve(name) if name.endswith(".local") else []
    for place in [*places, host]:
        try:
            link = socket.create_connection((place, port), _left(stop))
            link.settimeout(_left(stop))  # For the encrypted greeting, which comes next.
            return link
        except OSError as exc:
            problem = exc
    raise problem


class Printer:
    """timeout is for a whole question, from connecting to the last byte of the answer."""

    def __init__(self, uri, timeout=8):
        part = urlsplit(uri)
        if part.scheme not in ("ipp", "ipps") or not part.hostname:
            raise ValueError("Not a printer address")
        self.uri, self.path, self.timeout = uri, part.path or "/", timeout
        self.version = (2, 0)
        host, port = part.hostname, part.port or 631
        kind = http.client.HTTPSConnection if part.scheme == "ipps" else http.client.HTTPConnection
        extra = {}
        if part.scheme == "ipps":
            # Printers sign their own certificates and older ones only speak early TLS.
            # The link is private. The queue's saved identity says which printer it is.
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            context.check_hostname = False
            context.verify_mode = ssl.CERT_NONE
            context.set_ciphers("DEFAULT:@SECLEVEL=0")
            context.minimum_version = ssl.TLSVersion.TLSv1
            extra["context"] = context
        self.http = kind(host, port, timeout=timeout, **extra)
        self.http._create_connection = lambda address, limit, source=None: _open(*address, limit)
        try:
            literal = ip_address(host).version == 6
        except ValueError:
            literal = False
        self.host = f"{f'[{host}]' if literal else host}:{port}"

    def close(self):
        self.http.close()

    def _exchange(self, head, body, stop):
        headers = {"Content-Type": "application/ipp", "Host": self.host, "User-Agent": "BrOS"}

        def parts(blocks):
            yield head
            yield from blocks
        if self.http.sock is None:
            self.http.timeout = _left(stop) if stop else self.timeout
            self.http.connect()
        # A printer that is warming up or out of paper stops reading. Whoever sends pages watches it.
        self.http.sock.settimeout(_left(stop) if stop else None)
        self.http.response_class = lambda sock, **how: http.client.HTTPResponse(_Answer(sock, stop), **how)
        try:
            if body is None:
                self.http.request("POST", self.path, head, headers)
            elif isinstance(body, tuple):  # A finished file, in blocks, and its size.
                blocks, size = body
                headers["Content-Length"] = str(len(head) + size)
                self.http.request("POST", self.path, parts(blocks), headers)
            else:  # Pages that are still being drawn.
                headers["Transfer-Encoding"] = "chunked"
                self.http.request("POST", self.path, parts(body), headers, encode_chunked=True)
        except (BrokenPipeError, ConnectionResetError):
            if body is None:
                raise  # A printer that stops reading early has usually said why.
        answer = self.http.getresponse()
        data = answer.read(LIMIT + 1)
        if answer.status in (401, 403):
            raise SignIn
        if answer.status != 200:
            raise Unreachable(f"HTTP {answer.status}", heard=True)
        return reply(data)

    def call(self, operation, fields=(), job=(), body=None):
        """Only a question may be asked twice. A page that might have left is never sent again."""
        again = operation in (GET_JOB, GET_PRINTER)
        stop = time.monotonic() + self.timeout if body is None else None
        if not again:
            self.close()  # An idle connection may be dead already, and this can't be repeated.
        while True:
            head = request(operation, self.uri, fields, job, self.version)
            try:
                status, groups = self._exchange(head, body, stop)
            except (OSError, http.client.HTTPException, ValueError) as exc:
                self.close()
                if again and not isinstance(exc, (TimeoutError, Unreachable)):
                    again = False
                    continue
                if isinstance(exc, Unreachable):
                    raise
                heard = isinstance(exc, (ssl.SSLError, http.client.HTTPException, ValueError))
                raise Unreachable(str(exc), heard) from exc
            except BaseException:
                self.close()
                raise
            if status == 0x0503 and self.version != (1, 1) and body is None:
                self.version = (1, 1)
                continue
            if status in (0x0401, 0x0402, 0x0403):
                raise SignIn
            if status >= 0x0400:
                raise Refused(status)
            return groups

    def ask(self, names):
        groups = self.call(GET_PRINTER, [(KEYWORD, "requested-attributes", list(names))])
        facts = {}
        for group in groups[1:]:
            facts.update(group)
        return facts


def many(value):
    return [] if value is None else value if isinstance(value, list) else [value]


def reasons(value):
    """Reason keywords without their severity."""
    return [re.sub(r"-(report|warning|error)$", "", item) for item in many(value)
            if isinstance(item, str) and item != "none"]
