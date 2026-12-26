#!/usr/bin/env python3
"""Take the reading network out of a Tesseract 4 or 5 language file and write it the way engine/letters.cpp reads it.

    pack-letters.py eng.traineddata models/letters.net

Only the network and its alphabet come along. The word lists and the old recognizer stay behind. A developer runs this, never a PC.
"""
import struct
import sys

LSTM, ALPHABET, CODES = 17, 21, 22
CONV, POOL, DOWN, ALONG, BACK, CHOOSE = range(1, 7)


class Reader:
    def __init__(self, data):
        self.data, self.at = data, 0

    def take(self, form):
        values = struct.unpack_from("<" + form, self.data, self.at)
        self.at += struct.calcsize("<" + form)
        return values[0] if len(values) == 1 else values

    def raw(self, size):
        self.at += size
        return self.data[self.at - size:self.at]

    def text(self):
        return self.raw(self.take("I")).decode()


def parts(data):
    count = struct.unpack_from("<i", data)[0]
    starts = struct.unpack_from(f"<{count}q", data, 4)
    ends = sorted(s for s in starts if s >= 0) + [len(data)]
    return [data[s:next(e for e in ends if e > s)] if s >= 0 else b"" for s in starts]


def table(r):
    mode = r.take("B")
    if mode & 129 != 129:
        sys.exit("The weights are not whole numbers. Take the file from tessdata or tessdata_fast.")
    rows, columns, _ = r.take("iib")
    weights = r.raw(rows * columns)
    scales = r.take(f"{r.take('I')}d")
    if len(scales) < rows or b"\x80" in weights:
        sys.exit("These weights look wrong.")
    return struct.pack("<II", rows, columns) + struct.pack(f"<{rows}f", *scales[:rows]) + weights


def layers(r, back=False, down=False):
    if r.take("b") != 0:
        sys.exit("An older kind of file.")
    kind = r.text()
    r.take("bb")
    flags, inputs, outputs, _ = r.take("4i")
    r.text()
    head = lambda k, tables, a=0, b=0: struct.pack("<7I", k, inputs, outputs, a, b, len(tables), 0) + b"".join(tables)
    if kind in ("Series", "RTLReversed", "XYTranspose"):
        found = []
        for _ in range(r.take("I")):
            found += layers(r, back != (kind == "RTLReversed"), down != (kind == "XYTranspose"))
        if flags & 64:
            r.raw(4 * r.take("I"))
        return found
    if kind == "Input":
        shape = r.take("5i")
        if shape[3] != 1:
            sys.exit("Only gray pictures.")
        return [shape[1]]
    if kind == "Convolve":
        if r.take("ii") != (1, 1):
            sys.exit("Only a 3 by 3 window.")
        return ["window"]
    if kind == "Tanh":
        return [head(CONV, [table(r)])]
    if kind == "Maxpool":
        return [head(POOL, [], *r.take("ii"))]
    if kind in ("LSTM", "SummLSTM"):
        if r.take("i") != inputs + outputs or down != (kind == "SummLSTM"):
            sys.exit("A layer this runtime does not know.")
        return [head(DOWN if down else BACK if back else ALONG, [table(r) for _ in range(4)])]
    if kind == "Softmax":
        return [head(CHOOSE, [table(r)])]
    sys.exit(f"A layer this runtime does not know: {kind}")


def main(source, target):
    data = parts(open(source, "rb").read())
    r = Reader(data[LSTM])
    found = layers(r)
    r.text()
    blank = r.take("4i")[3]
    height, chain = found[0], [x for x in found[1:] if x != "window"]
    letters = [line.split(" ")[0] for line in data[ALPHABET].decode().split("\n")[1:] if line]
    letters[0] = " "
    codes = Reader(data[CODES])
    alphabet = [b""] * (blank + 1)
    for n in range(codes.take("I")):
        _, length = codes.take("bi")
        code = codes.take(f"{length}i")
        if length != 1:
            sys.exit("An alphabet with several codes for one letter.")
        if code != blank and n < len(letters):
            alphabet[code] = letters[n].encode()
    out = b"BROSWORDS1\n" + struct.pack("<IIII", height, len(alphabet), blank, len(chain))
    out += b"".join(struct.pack("B", len(a)) + a for a in alphabet) + b"".join(chain)
    open(target, "wb").write(out)
    print(f"{target}: {len(out):,} bytes, height {height}, {len(alphabet) - 1} characters")
    print("without: " + " ".join(c for c in map(chr, range(33, 127)) if c.encode() not in alphabet))


if __name__ == "__main__":
    main(*sys.argv[1:])
