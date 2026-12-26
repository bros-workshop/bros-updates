#!/usr/bin/env python3
"""Turn the two hand networks in MediaPipe's hand_landmarker.task into the small format High Five's own runtime reads.

    python3 -I pack-model.py hand_landmarker.task FOLDER [--half]     writes palm.net and marks.net

Weights are stored as one signed byte each, with a scale per output channel. --half keeps the
16-bit floats of the original instead (twice the size), to compare against. Needs only NumPy.

What changes on the way, and nothing else does:
  DEQUANTIZE disappears (weights are unpacked once, when the file is loaded),
  PRELU joins the step before it, PAD joins the ADD after it, LOGISTIC joins the layer before it,
  RESHAPE and CONCATENATION disappear: the last layers are the outputs, in the order OUTPUTS names.
Every buffer gets a fixed place in one block of memory, reused as soon as its last reader is done.
"""
import struct
import sys
from pathlib import Path
import zipfile

import numpy as np

MAGIC = b"BROSNET1"
PARTS = {"palm.net": "hand_detector.tflite", "marks.net": "hand_landmarks_detector.tflite"}
CONV, DEPTH, ADD, POOL, GROW, MEAN, FULL = range(1, 8)
PLAIN, RELU, RELU6, PRELU, SIGMOID = 0, 1, 3, 4, 5
NAMES = {0: "ADD", 2: "CONCATENATION", 3: "CONV", 4: "DEPTH", 6: "DEQUANTIZE", 9: "FULL", 14: "LOGISTIC",
         17: "POOL", 22: "RESHAPE", 23: "GROW", 34: "PAD", 40: "MEAN", 54: "PRELU"}


class Table:
    """The one FlatBuffers shape this needs: a table whose fields are found through its vtable."""

    def __init__(self, data, at):
        self.data, self.at = data, at
        self.fields = at - struct.unpack_from("<i", data, at)[0]
        self.size = struct.unpack_from("<H", data, self.fields)[0]

    def _slot(self, index):
        place = 4 + 2 * index
        return struct.unpack_from("<H", self.data, self.fields + place)[0] if place < self.size else 0

    def scalar(self, index, kind, default=0):
        slot = self._slot(index)
        return struct.unpack_from("<" + kind, self.data, self.at + slot)[0] if slot else default

    def _follow(self, index):
        slot = self._slot(index)
        if not slot:
            return None
        at = self.at + slot
        return at + struct.unpack_from("<I", self.data, at)[0]

    def table(self, index):
        at = self._follow(index)
        return Table(self.data, at) if at else None

    def raw(self, index, width=1):
        at = self._follow(index)
        if at is None:
            return b""
        count = struct.unpack_from("<I", self.data, at)[0]
        return self.data[at + 4:at + 4 + count * width]

    def ints(self, index):
        return np.frombuffer(self.raw(index, 4), "<i4").tolist()

    def tables(self, index):
        at = self._follow(index)
        if at is None:
            return []
        out = []
        for k in range(struct.unpack_from("<I", self.data, at)[0]):
            here = at + 4 + 4 * k
            out.append(Table(self.data, here + struct.unpack_from("<I", self.data, here)[0]))
        return out


class Source:
    def __init__(self, data, path):
        if data[4:8] != b"TFL3":
            sys.exit(f"{path} is not a TensorFlow Lite model")
        root = Table(data, struct.unpack_from("<I", data, 0)[0])
        codes = [max(c.scalar(0, "b"), c.scalar(3, "i")) for c in root.tables(1)]
        graph = root.tables(2)[0]
        buffers = root.tables(4)
        self.shape, self.const = {}, {}
        for i, t in enumerate(graph.tables(0)):
            self.shape[i] = t.ints(0)
            raw = buffers[t.scalar(2, "I")].raw(0)
            if raw:
                kind = {0: "<f4", 1: "<f2", 2: "<i4"}[t.scalar(1, "b")]
                self.const[i] = np.frombuffer(raw, kind).reshape(self.shape[i])
        self.inputs, self.outputs = graph.ints(1), graph.ints(2)
        self.steps = []
        for o in graph.tables(3):
            code = codes[o.scalar(0, "I")]
            if code not in NAMES:
                sys.exit(f"{path} uses operation {code}, which this runtime does not have")
            self.steps.append((NAMES[code], o.ints(1), o.ints(2), o.table(4)))


def same_pad(size, kernel, stride):
    out = -(-size // stride)
    return out, max((out - 1) * stride + kernel - size, 0) // 2


class Packer:
    def __init__(self, source, half):
        self.s, self.half = source, half
        self.blobs, self.steps, self.shapes = [], [], []
        self.where = {}
        for i in source.inputs:
            self.where[i] = self.tensor(source.shape[i][1:])

    def tensor(self, shape):
        shape = list(shape)
        shape = [1] * (3 - len(shape)) + shape
        self.shapes.append(tuple(shape))
        return len(self.shapes) - 1

    def blob(self, values, channel_axis=None):
        values = np.asarray(values, "<f4")
        if channel_axis is None:                      # biases and slopes: tiny, kept exact
            self.blobs.append((0, 0, values.size, values.tobytes()))
        elif self.half:
            self.blobs.append((1, 0, values.size, values.astype("<f2").tobytes()))
        else:
            moved = np.moveaxis(values, channel_axis, 0)
            scale = np.abs(moved.reshape(moved.shape[0], -1)).max(axis=1) / 127
            scale[scale == 0] = 1
            wide = scale.reshape([-1 if k == channel_axis % values.ndim else 1 for k in range(values.ndim)])
            small = np.clip(np.rint(values / wide), -127, 127).astype(np.int8)
            # A layer whose channels are the last axis (depthwise) and one whose are the first are told apart by kind.
            self.blobs.append((2 if channel_axis == 0 else 3, moved.shape[0], values.size,
                               scale.astype("<f4").tobytes() + small.tobytes()))
        return len(self.blobs) - 1

    def add(self, kind, a, b, out, *rest):
        row = [kind, a, b, out, *(rest or (0, 0, 0, 0, 0, PLAIN, -1, -1, -1))]
        self.steps.append(row + [0] * (16 - len(row)))

    def run(self):
        s = self.s
        padded = {}
        for name, i, o, x in s.steps:
            out = o[0]
            if name == "DEQUANTIZE":
                s.const[out] = s.const[i[0]].astype(np.float32)
            elif name in ("CONV", "DEPTH"):
                weights = s.const[i[1]]
                _, kh, kw, _ = weights.shape
                stride_w, stride_h = x.scalar(1, "i"), x.scalar(2, "i")
                act = x.scalar(3 if name == "CONV" else 4, "b")
                dilation = [x.scalar(k, "i", 1) for k in ((4, 5) if name == "CONV" else (5, 6))]
                assert dilation == [1, 1] and stride_w == stride_h
                _, h, w, _ = s.shape[i[0]]
                oh, top = same_pad(h, kh, stride_h)
                ow, left = same_pad(w, kw, stride_w)
                if x.scalar(0, "b") == 1:
                    assert kh == kw == 1, "only 1x1 layers are unpadded here"
                assert [oh, ow] == s.shape[out][1:3]
                if name == "DEPTH":
                    assert x.scalar(3, "i") == 1 and weights.shape[3] % 8 == 0
                self.where[out] = self.tensor(s.shape[out][1:])
                self.add(CONV if name == "CONV" else DEPTH, self.where[i[0]], -1, self.where[out],
                         kh, kw, stride_h, top, left, act,
                         self.blob(weights, 0 if name == "CONV" else 3), self.blob(s.const[i[2]]), -1)
            elif name == "FULL":
                self.where[out] = self.tensor([s.shape[out][-1]])
                self.add(FULL, self.where[i[0]], -1, self.where[out], 1, 1, 1, 0, 0, x.scalar(0, "b"),
                         self.blob(s.const[i[1]], 0), self.blob(s.const[i[2]]), -1)
            elif name in ("PRELU", "LOGISTIC"):
                last = self.steps[-1]
                assert last[3] == self.where[i[0]] and last[9] == PLAIN, "the step before must feed this one alone"
                last[9] = PRELU if name == "PRELU" else SIGMOID
                if name == "PRELU":
                    last[12] = self.blob(s.const[i[1]].reshape(-1))
                self.where[out] = self.where[i[0]]
            elif name == "PAD":
                pad = s.const[i[1]]
                assert not pad[:3].any() and pad[3][0] == 0, "only channels are padded here"
                padded[out] = self.where[i[0]]
            elif name == "ADD":
                a, b = i
                if b in padded:
                    a, b = b, a
                assert x is None or x.scalar(0, "b") == 0
                self.where[out] = self.tensor(s.shape[out][1:])
                # The input with fewer channels, if one has fewer, is always the second.
                self.add(ADD, self.where[b], padded.get(a, self.where.get(a)), self.where[out])
            elif name == "POOL":
                assert [x.scalar(k, "i") for k in (1, 2, 3, 4)] == [2, 2, 2, 2]
                self.where[out] = self.tensor(s.shape[out][1:])
                self.add(POOL, self.where[i[0]], -1, self.where[out])
            elif name == "GROW":
                assert not x.scalar(2, "b") and x.scalar(3, "b")
                assert [2 * n for n in s.shape[i[0]][1:3]] == s.shape[out][1:3]
                self.where[out] = self.tensor(s.shape[out][1:])
                self.add(GROW, self.where[i[0]], -1, self.where[out])
            elif name == "MEAN":
                self.where[out] = self.tensor([s.shape[out][-1]])
                self.add(MEAN, self.where[i[0]], -1, self.where[out])
            elif name in ("RESHAPE", "CONCATENATION"):
                self.where[out] = [self.where[k] for k in i if k in self.where]
        flat = []

        def spread(item):
            if isinstance(item, list):
                for inner in item:
                    spread(inner)
            else:
                flat.append(item)
        for i in s.outputs:
            spread(self.where[i])
        return flat

    def place(self, outputs):
        """Give each buffer an offset. An ADD writes over its first input when nothing reads that again."""
        size = lambda t: (int(np.prod(self.shapes[t])) + 15) // 16 * 16
        last = {t: len(self.steps) for t in outputs}
        for n, step in enumerate(self.steps):
            for t in step[1:3]:
                if t >= 0:
                    last[t] = max(last.get(t, 0), n)
        offset = {0: 0}
        live = {0: size(0)}
        total = size(0)
        for n, step in enumerate(self.steps):
            a, out = step[1], step[3]
            if step[0] == ADD and last[a] == n and self.shapes[a] == self.shapes[out]:
                offset[out] = offset[a]
                live[out] = live.pop(a)
            else:
                want, spot = size(out), 0
                for t in sorted(live, key=lambda t: offset[t]):
                    if offset[t] - spot >= want:
                        break
                    spot = max(spot, offset[t] + live[t])
                offset[out], live[out] = spot, want
                total = max(total, spot + want)
            for t in [t for t in live if last.get(t, -1) <= n]:
                del live[t]
        return offset, total

    def write(self, path, outputs):
        offset, total = self.place(outputs)
        head = bytearray(MAGIC)
        head += struct.pack("<6I", len(self.shapes), len(self.steps), len(self.blobs), len(outputs), total, 0)
        for t, shape in enumerate(self.shapes):
            head += struct.pack("<4i", *shape, offset[t])
        for step in self.steps:
            head += struct.pack("<16i", *step)
        head += struct.pack(f"<{len(outputs)}i", *outputs)
        body, rows = bytearray(), bytearray()
        for kind, scales, count, data in self.blobs:
            body += b"\0" * (-len(body) % 4)
            rows += struct.pack("<4I", kind, scales, count, len(body))
            body += data
        Path(path).write_bytes(bytes(head + rows) + bytes(body))
        return total * 4


def main():
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    with zipfile.ZipFile(sys.argv[1]) as kit:
        for name, inside in PARTS.items():
            packer = Packer(Source(kit.read(inside), inside), "--half" in sys.argv[3:])
            outputs = packer.run()
            target = Path(sys.argv[2]) / name
            memory = packer.write(target, outputs)
            print(f"{name}: {len(packer.steps)} steps, {target.stat().st_size} bytes, {memory / 1e6:.1f} MB of working memory, "
                  f"outputs {[packer.shapes[t] for t in outputs]}")


if __name__ == "__main__":
    main()
