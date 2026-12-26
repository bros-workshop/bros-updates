"""Find printers and look up their .local names by asking the local network directly.

Nothing runs before or after a question. Only addresses on this network are believed.
"""
import fcntl
from ipaddress import ip_address, ip_network
import selectors
import socket
import struct
import time

GROUP, PORT = "224.0.0.251", 5353
A, PTR, TXT, SRV, ANY = 1, 12, 16, 33, 255
KINDS = (("_ipps", "_tcp", "local"), ("_ipp", "_tcp", "local"))
HOME = tuple(ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16"))


def question(names, kind):
    out = struct.pack(">6H", 0, 0, len(names), 0, 0, 0)
    for name in names:
        for part in name:
            out += bytes([len(part.encode())]) + part.encode()
        out += struct.pack(">BHH", 0, kind, 1)
    return out


def _name(data, at):
    """Labels as a tuple, because a printer's own name can contain dots."""
    parts, end, jumps = [], None, 0
    while size := data[at]:
        if size >= 0xc0:
            end = end or at + 2
            at = struct.unpack(">H", data[at:at + 2])[0] & 0x3fff
            if (jumps := jumps + 1) > 32:
                raise ValueError("Looped name")
            continue
        parts.append(data[at + 1:at + 1 + size].decode("utf-8", "replace").lower())
        at += 1 + size
        if len(parts) > 32:
            raise ValueError("Long name")
    return tuple(parts), end or at + 1


def answers(data):
    """Yield (name, type, value) for each record this file understands."""
    try:
        _, flags, asked, *counts = struct.unpack(">6H", data[:12])
        if not flags & 0x8000:
            return
        at = 12
        for _ in range(asked):
            _, at = _name(data, at)
            at += 4
        for _ in range(sum(counts)):
            name, at = _name(data, at)
            kind, _, _, size = struct.unpack(">HHIH", data[at:at + 10])
            at += 10
            raw = data[at:at + size]
            if len(raw) != size:
                return
            if kind == PTR:
                yield name, kind, _name(data, at)[0]
            elif kind == SRV:
                yield name, kind, (struct.unpack(">H", raw[4:6])[0], ".".join(_name(data, at + 6)[0]))
            elif kind == A and size == 4:
                yield name, kind, socket.inet_ntoa(raw)
            elif kind == TXT:
                fields, spot = {}, 0
                while spot < size:
                    key, _, value = raw[spot + 1:spot + 1 + raw[spot]].partition(b"=")
                    fields.setdefault(key.decode("ascii", "replace").lower(), value.decode("utf-8", "replace"))
                    spot += 1 + raw[spot]
                yield name, kind, fields
            at += size
    except (IndexError, struct.error, ValueError):
        return


def links():
    """This PC's own addresses on real network links."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        for index, name in socket.if_nameindex():
            ask = struct.pack("256s", name.encode()[:15])
            try:
                flags = struct.unpack("H", fcntl.ioctl(probe, 0x8913, ask)[16:18])[0]
                if flags & 0x1 and flags & 0x1000 and not flags & 0x18:  # Up, multicast, not loopback or a tunnel.
                    yield index, socket.inet_ntoa(fcntl.ioctl(probe, 0x8915, ask)[20:24])
            except OSError:
                continue


def ask(names, kind, seconds, active=lambda: True):
    """Ask on every link. Yield each record that comes back until the time is up."""
    packet, stop = question(names, kind), time.monotonic() + seconds
    with selectors.DefaultSelector() as ready:
        try:
            for index, address in links():
                sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                ready.register(sock, selectors.EVENT_READ)
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 255)
                member = struct.pack("4s4si", socket.inet_aton(GROUP), socket.inet_aton(address), index)
                sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, member)
                sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, member)
                try:
                    sock.bind((GROUP, PORT))
                    sock.sendto(packet, (GROUP, PORT))
                except OSError:
                    continue
            repeat = time.monotonic() + 0.8
            while ready.get_map() and active() and (now := time.monotonic()) < stop:
                if now >= repeat:  # One lost packet must not hide a printer.
                    repeat = stop
                    for key in ready.get_map().values():
                        try:
                            key.fileobj.sendto(packet, (GROUP, PORT))
                        except OSError:
                            pass
                for key, _ in ready.select(min(0.25, stop - now)):
                    yield from answers(key.fileobj.recv(9000))
        finally:
            for key in list(ready.get_map().values()):
                key.fileobj.close()


def near(address):
    return any(ip_address(address) in network for network in HOME)


def resolve(host, seconds=2):
    """Addresses for one .local name. The first printer to answer ends the wait."""
    want = tuple(host.lower().rstrip(".").split("."))
    try:
        for name, kind, value in ask([want], A, seconds):
            if kind == A and name == want and near(value):
                return [value]
    except OSError:
        pass
    return []


def find(seconds=3, active=lambda: True):
    """Every printer that answers, as an address CUPS, Hardware and the engine all understand."""
    found, places, details = {}, {}, {}

    def hear(names, kind, limit):
        for name, kind, value in ask(names, kind, limit, active):
            if kind == PTR and name in KINDS:
                found[value] = name[0][1:]
            elif kind == SRV:
                places[name] = value
            elif kind == TXT:
                details[name] = value

    hear(KINDS, PTR, seconds)
    if silent := [name for name in found if name not in places][:16]:
        hear(silent, ANY, 1)  # Most printers volunteer this with the first answer.
    return sorted(f"{found[name]}://{places[name][1]}:{places[name][0]}/"
                  + details.get(name, {}).get("rp", "ipp/print").strip("/") for name in found if name in places)
