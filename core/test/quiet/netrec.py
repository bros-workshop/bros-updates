#!/usr/bin/env python3
"""netrec.py — the recording end of the quiet-session proof (core/test/quiet/README.md).

Runs only inside the proof's private network namespace, where nftables sends every outgoing TCP and UDP packet
here instead of to the internet (there is no interface that leads anywhere). It records, one JSON line each:
  dns   every name looked up (answered with the sink address, so the client goes on to connect and show itself)
  tcp   every connection: the original destination, plus the TLS server name or HTTP Host it announced
  udp   every datagram: the original destination and size
Nothing is ever forwarded. Usage: netrec.py LOGFILE [READYFILE]
"""
import json
import socket
import struct
import sys
import threading
import time

SINK_V4 = "10.255.0.2"          # what every name resolves to; nftables redirects it back here
CATCH_PORT = 9443               # nftables redirects all non-loopback TCP/UDP here
SO_ORIGINAL_DST = 80
IP6T_SO_ORIGINAL_DST = 80
IP_RECVORIGDSTADDR = 20

_lock = threading.Lock()
_log = None


def record(kind, **fields):
    fields = {"t": round(time.time(), 3), "kind": kind, **fields}
    with _lock:
        _log.write(json.dumps(fields, sort_keys=True) + "\n")
        _log.flush()


# ---------------------------------------------------------------- DNS
def parse_qname(data, off):
    labels = []
    while off < len(data):
        n = data[off]
        if n == 0:
            return ".".join(labels), off + 1
        if n & 0xC0:
            return ".".join(labels), off + 2
        labels.append(data[off + 1:off + 1 + n].decode("ascii", "replace"))
        off += 1 + n
    return ".".join(labels), off


QTYPES = {1: "A", 28: "AAAA", 5: "CNAME", 12: "PTR", 15: "MX", 16: "TXT", 33: "SRV", 65: "HTTPS", 64: "SVCB"}


def dns_answer(query):
    if len(query) < 12:
        return None, None, None
    qid, _flags, qd = struct.unpack("!HHH", query[:6])
    if qd < 1:
        return None, None, None
    name, off = parse_qname(query, 12)
    qtype, qclass = struct.unpack("!HH", query[off:off + 4])
    question = query[12:off + 4]
    answers = b""
    count = 0
    if qtype == 1:
        answers = b"\xc0\x0c" + struct.pack("!HHIH", 1, 1, 0, 4) + socket.inet_aton(SINK_V4)
        count = 1
    # everything else: NOERROR with no answer, so clients fall back to A
    header = struct.pack("!HHHHHH", qid, 0x8180, 1, count, 0, 0)
    return header + question + answers, name, QTYPES.get(qtype, str(qtype))


def dns_udp(sock, via):
    while True:
        data, peer = sock.recvfrom(4096)
        reply, name, qtype = dns_answer(data)
        if name is not None:
            record("dns", name=name, qtype=qtype, via=via)
        if reply:
            sock.sendto(reply, peer)


# ---------------------------------------------------------------- what a connection announces
def tls_sni(buf):
    try:
        if len(buf) < 5 or buf[0] != 0x16:
            return None
        p = 5
        if buf[p] != 0x01:
            return None
        p += 4 + 2 + 32
        p += 1 + buf[p]                                   # session id
        p += 2 + struct.unpack("!H", buf[p:p + 2])[0]     # cipher suites
        p += 1 + buf[p]                                   # compression
        end = p + 2 + struct.unpack("!H", buf[p:p + 2])[0]
        p += 2
        while p + 4 <= end:
            etype, elen = struct.unpack("!HH", buf[p:p + 4])
            if etype == 0:
                q = p + 4 + 2
                if buf[q] == 0:
                    n = struct.unpack("!H", buf[q + 1:q + 3])[0]
                    return buf[q + 3:q + 3 + n].decode("ascii", "replace")
            p += 4 + elen
    except (IndexError, struct.error):
        return None
    return None


def http_host(buf):
    if not buf[:8].split(b" ")[0] in (b"GET", b"POST", b"HEAD", b"PUT", b"OPTIONS", b"CONNECT", b"DELETE", b"PATCH"):
        return None, None
    lines = buf.split(b"\r\n")
    request = lines[0].decode("latin-1", "replace")[:300]
    for line in lines[1:]:
        if line.lower().startswith(b"host:"):
            return line[5:].strip().decode("latin-1", "replace"), request
    return None, request


def original_dst(conn, family):
    try:
        if family == socket.AF_INET:
            raw = conn.getsockopt(socket.SOL_IP, SO_ORIGINAL_DST, 16)
            port = struct.unpack("!H", raw[2:4])[0]
            return socket.inet_ntoa(raw[4:8]), port
        raw = conn.getsockopt(socket.IPPROTO_IPV6, IP6T_SO_ORIGINAL_DST, 28)
        port = struct.unpack("!H", raw[2:4])[0]
        return socket.inet_ntop(socket.AF_INET6, raw[8:24]), port
    except OSError:
        return None, None


def handle_tcp(conn, family):
    dst, port = original_dst(conn, family)
    conn.settimeout(3)
    buf = b""
    try:
        while len(buf) < 4096:
            chunk = conn.recv(4096)
            if not chunk:
                break
            buf += chunk
            if tls_sni(buf) or b"\r\n\r\n" in buf:
                break
    except OSError:
        pass
    finally:
        conn.close()
    sni = tls_sni(buf)
    host, request = (None, None) if sni else http_host(buf)
    record("tcp", dst=dst, port=port, sni=sni, host=host, request=request, bytes=len(buf))


def tcp_server(family, addr):
    s = socket.socket(family, socket.SOCK_STREAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    if family == socket.AF_INET6:
        s.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
    s.bind((addr, CATCH_PORT))
    s.listen(64)
    while True:
        conn, _ = s.accept()
        threading.Thread(target=handle_tcp, args=(conn, family), daemon=True).start()


def udp_catch():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_IP, IP_RECVORIGDSTADDR, 1)
    s.bind(("0.0.0.0", CATCH_PORT))
    while True:
        data, anc, _flags, _peer = s.recvmsg(65535, 256)
        dst = port = None
        for level, ctype, cdata in anc:
            if level == socket.SOL_IP and ctype == IP_RECVORIGDSTADDR:
                port = struct.unpack("!H", cdata[2:4])[0]
                dst = socket.inet_ntoa(cdata[4:8])
        record("udp", bytes=len(data))  # destination: nft-seen.txt (REDIRECT hides it here)


def main():
    global _log
    _log = open(sys.argv[1], "a", encoding="utf-8")
    socks = []
    for addr in ("127.0.0.1",):
        u = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        u.bind((addr, 53))
        socks.append(u)
        threading.Thread(target=dns_udp, args=(u, "resolver"), daemon=True).start()
    threading.Thread(target=tcp_server, args=(socket.AF_INET, "0.0.0.0"), daemon=True).start()
    threading.Thread(target=tcp_server, args=(socket.AF_INET6, "::"), daemon=True).start()
    threading.Thread(target=udp_catch, daemon=True).start()
    time.sleep(0.3)
    if len(sys.argv) > 2:
        open(sys.argv[2], "w").close()
    record("ready")
    while True:
        time.sleep(3600)


if __name__ == "__main__":
    main()
