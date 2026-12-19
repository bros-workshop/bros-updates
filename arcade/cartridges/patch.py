"""Local GBA patch formats. Never modify the input, and bound every output."""
import lzma
import struct
import zlib

LIMIT = 32 << 20


def check(condition):
    if not condition:
        raise ValueError("The patch is damaged or needs a different copy.")


class Reader:
    def __init__(self, data):
        self.data = memoryview(data)
        self.pos = 0

    def __bool__(self):
        return self.pos < len(self.data)

    def take(self, n):
        end = self.pos + n
        check(n >= 0 and end <= len(self.data))
        result = self.data[self.pos:end]
        self.pos = end
        return result

    def number(self, n=1):
        if n == 1:
            check(self.pos < len(self.data))
            self.pos += 1
            return self.data[self.pos-1]
        return int.from_bytes(self.take(n), "big")

    def var(self, vcd=False):
        value = 0
        for i in range(5):
            b = self.number()
            if vcd:
                value = (value << 7) | (b & 127)
                if b < 128:
                    return value
            else:
                value += (b & 127) << (7 * i)
                if b >= 128:
                    return value
                value += 1 << (7 * (i + 1))
        raise ValueError("Invalid patch length.")


def copy(out, pos, n):
    # Overlapping target copies repeat the already written prefix.
    check(0 <= pos < len(out))
    prefix = out[pos:pos+n]
    out.extend((prefix * ((n + len(prefix) - 1) // len(prefix)))[:n])


def ips(source, r):
    out = bytearray(source)
    while (pos := r.number(3)) != 0x454f46:
        n = r.number(2)
        if n:
            data = r.take(n)
        else:
            n = r.number(2)
            check(n)
            data = bytes(r.take(1)) * n
        check(pos+n <= LIMIT)
        if pos > len(out):
            out.extend(bytes(pos-len(out)))
        out[pos:pos+n] = data
    if r:
        size = r.number(3)
        check(not r)
        del out[size:]
        out.extend(bytes(size-len(out)))
    return out


def bps(source, r, size):
    r.take(r.var())
    out = bytearray()
    offsets = [0, 0]
    while r:
        action = r.var()
        kind, n = action & 3, (action >> 2) + 1
        check(len(out)+n <= size)
        if kind == 1:
            out.extend(r.take(n))
            continue
        pos = len(out)
        if kind >= 2:
            delta = r.var()
            pos = offsets[kind-2] + (delta >> 1) * (-1 if delta & 1 else 1)
            offsets[kind-2] = pos+n
        if kind == 3:
            copy(out, pos, n)
        else:
            check(0 <= pos <= len(source)-n)
            out.extend(source[pos:pos+n])
    return out


def ups(source, r, size, body):
    out = bytearray(source)
    out.extend(bytes(max(0, size-len(source))))
    pos = 0
    while r:
        pos += r.var()
        end = body.find(b'\0', r.pos)
        check(end >= 0 and pos < len(out) and end-r.pos <= len(out)-pos)
        # XOR a bounded run at a time, with no per-byte Python calls on large releases.
        while r.pos < end:
            count = min(65536, end-r.pos)
            before = int.from_bytes(out[pos:pos+count], 'little')
            delta = int.from_bytes(r.take(count), 'little')
            out[pos:pos+count] = (before ^ delta).to_bytes(count, 'little')
            pos += count
        r.pos += 1
        pos += 1
    del out[size:]
    return out


# RFC 3284 section 5.6, default instruction table.
def instructions(code):
    if code == 0:
        return [('run', 0, 0)]
    if code <= 18:
        return [('add', code-1, 0)]
    if code < 163:
        mode, n = divmod(code-19, 16)
        return [('copy', n+3 if n else 0, mode)]
    if code < 235:
        mode, pair = divmod(code-163, 12)
        return [('add', pair//3+1, 0), ('copy', pair%3+4, mode)]
    if code < 247:
        mode, n = divmod(code-235, 4)
        return [('add', n+1, 0), ('copy', 4, mode+6)]
    return [('copy', 4, code-247), ('add', 1, 0)]


def section(data, compressed, streams, index):
    if not compressed:
        return Reader(data)
    # xdelta3 prefixes each secondary section with its expanded length.
    r = Reader(data)
    size = r.var(True)
    check(0 < size <= LIMIT)
    if streams[index] is None or streams[index].eof:
        streams[index] = lzma.LZMADecompressor(memlimit=128 << 20)
    decoder = streams[index]
    expanded = decoder.decompress(r.data[r.pos:], max_length=size+1)
    check(len(expanded) == size and not decoder.unused_data)
    return Reader(expanded)


def window(base, size, data, ops, addresses):
    out = bytearray()
    near, same, slot = [0]*4, [0]*768, 0
    while ops:
        for op, n, mode in instructions(ops.number()):
            n = n or ops.var(True)
            check(0 < n <= size-len(out))
            if op == 'add':
                out.extend(data.take(n))
            elif op == 'run':
                out.extend(bytes(data.take(1))*n)
            else:
                if mode >= 6:
                    addr = same[(mode-6)*256 + addresses.number()]
                else:
                    addr = addresses.var(True)
                    if mode == 1:
                        addr = len(base)+len(out)-addr
                    elif mode >= 2:
                        addr += near[mode-2]
                near[slot] = same[addr % 768] = addr
                slot = (slot+1) % 4
                if addr < len(base):
                    check(0 <= addr <= len(base)-n)
                    out.extend(base[addr:addr+n])
                else:
                    copy(out, addr-len(base), n)
    check(len(out) == size and not data and not addresses)
    return out


def vcdiff(source, r):
    flags = r.number()
    check(not flags & ~5)
    codec = r.number() if flags & 1 else None
    if codec not in (None, 2):
        raise ValueError("This xdelta compression method isn't supported.")
    if flags & 4:
        r.take(r.var(True))
    out = bytearray()
    streams = [None]*3
    while r:
        win = r.number()
        check(win < 8 and win & 3 != 3)
        base = b''
        if win & 3:
            length, start = r.var(True), r.var(True)
            buf = source if win & 1 else out
            check(start+length <= len(buf))
            base = buf[start:start+length]
        delta = Reader(r.take(r.var(True)))
        size = delta.var(True)
        check(0 < size <= LIMIT-len(out))
        mask = delta.number()
        check(mask < 8 and (not mask or codec == 2))
        lengths = [delta.var(True) for _ in range(3)]
        checksum = delta.number(4) if win & 4 else None
        sections = [section(delta.take(n), mask & (1 << i), streams, i)
                    for i, n in enumerate(lengths)]
        check(not delta)
        block = window(base, size, *sections)
        check(checksum is None or zlib.adler32(block) == checksum)
        out.extend(block)
    return out


def apply(source, data, fmt):
    check(0 < len(source) <= LIMIT and 0 < len(data) <= 2*LIMIT)
    if fmt == 'ips' and data.startswith(b'PATCH'):
        out = ips(source, Reader(data[5:]))
    elif fmt == 'xdelta' and data.startswith(b'\xd6\xc3\xc4\x00'):
        try:
            out = vcdiff(source, Reader(data[4:]))
        except lzma.LZMAError as exc:
            raise ValueError("Invalid compressed patch.") from exc
    else:
        check(fmt in ('bps', 'ups') and data[:4] == fmt.upper().encode()+b'1' and len(data) >= 18)
        old, new, crc = struct.unpack('<III', data[-12:])
        check(zlib.crc32(data[:-4]) == crc and zlib.crc32(source) == old)
        body = data[4:-12]
        r = Reader(body)
        check(r.var() == len(source))
        size = r.var()
        check(0 < size <= LIMIT)
        out = bps(source, r, size) if fmt == 'bps' else ups(source, r, size, body)
        check(len(out) == size and zlib.crc32(out) == new)
    check(out)
    return bytes(out)
