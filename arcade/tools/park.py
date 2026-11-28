#!/usr/bin/env python3
"""Night Session park layouts (round 2): a night skatepark seen from above, built from features.

Grid 27x15, border = coping wall, no openings. Chars:
  #  wall (ledge / rail / box / coping)      .  path with a spark      (space) path, empty
  o  charge gem      F  flip pad (same cells on both faces)      P  player start (A side)
  k  kicker (speed boost)      1-4  drone docks (1,2 on A; 3,4 on B)      *  bowl floor with a spark
  b  bowl floor, empty
Rules checked: closed border, every path cell connected, no dead ends (>= 2 open neighbors), not mirror
symmetric, pads/docks/start present, sparks are lines and clusters (not every path cell).
Writes ../src/night_parks.inc.  Usage: park.py [--print]
"""
import os
import sys

W, H = 27, 15
PATHS = set(" .oFPk1234*b")


class Face:
    def __init__(self):
        self.g = [["#" if x in (0, W - 1) or y in (0, H - 1) else " " for x in range(W)] for y in range(H)]

    def wall(self, *cells):
        for x, y in cells:
            self.g[y][x] = "#"

    def hline(self, x0, x1, y):
        self.wall(*[(x, y) for x in range(x0, x1 + 1)])

    def vline(self, x, y0, y1):
        self.wall(*[(x, y) for y in range(y0, y1 + 1)])

    def diag(self, x0, y0, n, dx=1):
        """a rail at 45 degrees: n wall cells stepping (dx, +1)"""
        self.wall(*[(x0 + i * dx, y0 + i) for i in range(n)])

    def box(self, x0, y0, x1, y1):
        for y in range(y0, y1 + 1):
            self.hline(x0, x1, y)

    def bowl(self, x0, y0, x1, y1, openings, sparks=True):
        """coping ring around (x0..x1, y0..y1) with gaps; the floor gets a spark cluster"""
        for x in range(x0 - 1, x1 + 2):
            self.g[y0 - 1][x] = "#"
            self.g[y1 + 1][x] = "#"
        for y in range(y0 - 1, y1 + 2):
            self.g[y][x0 - 1] = "#"
            self.g[y][x1 + 1] = "#"
        for y in range(y0, y1 + 1):
            for x in range(x0, x1 + 1):
                ring = x in (x0, x1) or y in (y0, y1)
                self.g[y][x] = ("*" if (sparks and ring) else "b")
        for x, y in openings:
            self.g[y][x] = " "

    def put(self, ch, *cells):
        for x, y in cells:
            assert self.g[y][x] in PATHS, (ch, x, y, self.g[y][x])
            self.g[y][x] = ch

    def spark_line(self, x0, y0, x1, y1):
        """sparks along a run (straight or 45 degrees), only on empty path"""
        n = max(abs(x1 - x0), abs(y1 - y0))
        for i in range(n + 1):
            x = x0 + (x1 - x0) * i // n if n else x0
            y = y0 + (y1 - y0) * i // n if n else y0
            if self.g[y][x] == " ":
                self.g[y][x] = "."

    def rows(self):
        return ["".join(r) for r in self.g]


def check(name, rows, front):
    errs = []
    g = rows
    def path(x, y):
        return 0 <= x < W and 0 <= y < H and g[y][x] in PATHS
    for x in range(W):
        if g[0][x] != "#" or g[H - 1][x] != "#":
            errs.append("border open at x=%d" % x)
    for y in range(H):
        if g[y][0] != "#" or g[y][W - 1] != "#":
            errs.append("border open at y=%d" % y)
    cells = [(x, y) for y in range(H) for x in range(W) if path(x, y)]
    for x, y in cells:
        n = sum(path(x + dx, y + dy) for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)))
        if n < 2:
            errs.append("dead end at %d,%d" % (x, y))
    seen = {cells[0]}
    st = [cells[0]]
    while st:
        x, y = st.pop()
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            c = (x + dx, y + dy)
            if path(*c) and c not in seen:
                seen.add(c)
                st.append(c)
    if len(seen) != len(cells):
        errs.append("disconnected: %d of %d reachable" % (len(seen), len(cells)))
    mirror = all((g[y][x] == "#") == (g[y][W - 1 - x] == "#") for y in range(H) for x in range(W))
    if mirror:
        errs.append("mirror symmetric")
    need = "P12" if front else "34"
    for ch in need + "F":
        if not any(ch in r for r in g):
            errs.append("missing %r" % ch)
    sparks = sum(r.count(".") + r.count("*") for r in g)
    frac = sparks / len(cells)
    if frac > 0.75:
        errs.append("sparks cover %.0f%% of the park (want lines and clusters)" % (frac * 100))
    print("%-14s %s  sparks %d (%.0f%% of %d path cells)" % (name, "ok" if not errs else "BAD", sparks, frac * 100, len(cells)))
    for e in errs:
        print("   ", e)
    return not errs


PADS = {"ollie": [(4, 11), (21, 2), (13, 13)], "shove": [(2, 2), (24, 7), (11, 12)]}


def ollie_a():
    f = Face()
    f.bowl(3, 3, 6, 6, [(5, 2), (7, 5)])                  # the bowl, top left
    f.diag(9, 2, 6)                                        # a long rail down to the middle
    f.diag(12, 2, 4)                                       # its partner: a diagonal channel between them
    f.hline(17, 23, 4)                                     # ledges on the right, staggered
    f.hline(19, 25 - 1, 7)
    f.hline(16, 21, 10)
    f.box(9, 10, 11, 11)                                   # a funbox at the bottom
    f.vline(14, 9, 12)                                     # a short wall by the box
    f.diag(23, 9, 3, dx=-1)                                # a little kinked rail bottom right
    f.spark_line(8, 2, 13, 7)                              # spark line down the diagonal channel
    f.spark_line(17, 3, 23, 3)
    f.spark_line(17, 5, 23, 5)
    f.spark_line(19, 8, 24, 8)
    f.spark_line(16, 11, 21, 11)
    f.spark_line(2, 9, 2, 13)
    f.spark_line(3, 13, 12, 13)
    f.spark_line(15, 13, 25, 13)
    f.put("o", (1, 1), (25, 1), (25, 11), (8, 12))
    f.put("k", (15, 7), (6, 9))
    f.put("1", (13, 1))
    f.put("2", (1, 12))
    f.put("P", (13, 8))
    f.put("F", *PADS["ollie"])
    return f.rows()


def ollie_b():
    f = Face()
    f.bowl(19, 9, 23, 11, [(18, 10), (21, 12)])            # the bowl, bottom right
    f.hline(2, 8, 3)                                        # long rails across the top left
    f.hline(4, 11, 6)
    f.diag(13, 3, 5, dx=-1)                                 # a rail falling left
    f.diag(15, 3, 3)                                        # and one falling right: a V
    f.vline(5, 9, 12)
    f.box(8, 9, 10, 10)
    f.hline(19, 24, 4)
    f.spark_line(2, 2, 8, 2)
    f.spark_line(4, 5, 11, 5)
    f.spark_line(1, 7, 11, 7)
    f.spark_line(14, 3, 14, 8)
    f.spark_line(19, 3, 24, 3)
    f.spark_line(19, 5, 25, 5)
    f.spark_line(6, 12, 15, 12)
    f.put("o", (1, 1), (25, 1), (1, 13), (12, 9))
    f.put("k", (3, 10), (25, 9))
    f.put("3", (25, 13))
    f.put("4", (7, 1))
    f.put("F", *PADS["ollie"])
    return f.rows()


def shove_a():
    f = Face()
    f.bowl(17, 3, 21, 5, [(16, 4), (22, 4), (19, 6)])      # a long bowl top right
    f.bowl(4, 9, 7, 11, [(3, 10), (6, 8)])                 # and a small one bottom left
    f.diag(3, 2, 5)                                         # stair rails, top left
    f.diag(6, 2, 4)
    f.hline(10, 14, 3)
    f.hline(10, 14, 6)
    f.diag(15, 8, 4)                                        # a diagonal rail into the bottom right
    f.hline(20, 24, 10)
    f.vline(10, 9, 13)
    f.spark_line(10, 4, 14, 4)
    f.spark_line(10, 5, 14, 5)
    f.spark_line(4, 1, 8, 1)
    f.spark_line(11, 8, 14, 8)
    f.spark_line(16, 8, 19, 11)
    f.spark_line(20, 11, 25, 11)
    f.spark_line(11, 13, 21, 13)
    f.put("o", (1, 13), (25, 1), (25, 13), (9, 7))
    f.put("k", (12, 11), (23, 7))
    f.put("1", (1, 6))
    f.put("2", (17, 13))
    f.put("P", (13, 9))
    f.put("F", *PADS["shove"])
    return f.rows()


def shove_b():
    f = Face()
    f.bowl(9, 4, 13, 8, [(8, 6), (14, 6), (11, 3)])        # the big bowl, center left
    f.diag(18, 2, 3, dx=-1)
    f.diag(20, 2, 5)
    f.hline(2, 6, 4)
    f.vline(4, 7, 11)
    f.hline(16, 23, 10)
    f.box(17, 12, 19, 12)
    f.spark_line(2, 3, 6, 3)
    f.spark_line(2, 5, 6, 5)
    f.spark_line(3, 12, 9, 12)
    f.spark_line(16, 9, 23, 9)
    f.spark_line(16, 11, 23, 11)
    f.spark_line(21, 1, 25, 5)
    f.put("o", (1, 1), (1, 13), (25, 13), (19, 4))
    f.put("k", (6, 9), (14, 11))
    f.put("3", (13, 13))
    f.put("4", (25, 1))
    f.put("F", *PADS["shove"])
    return f.rows()


PARKS = [("OLLIE", ollie_a, ollie_b), ("SHOVE", shove_a, shove_b)]

if __name__ == "__main__":
    ok = True
    out = ["// generated by tools/park.py (night skatepark layouts, round 2) - do not edit by hand"]
    for name, fa, fb in PARKS:
        for face, fn in (("A", fa), ("B", fb)):
            rows = fn()
            ok &= check("%s_%s" % (name.lower(), face.lower()), rows, face == "A")
            if "--print" in sys.argv:
                for r in rows:
                    print("    " + r)
            out.append("static const char *PARK_%s_%s[NS_H] = {" % (name, face))
            out += ['    "%s",' % r for r in rows]
            out.append("};")
    here = os.path.dirname(os.path.abspath(__file__))
    if ok:
        with open(os.path.join(here, "..", "src", "night_parks.inc"), "w") as fh:
            fh.write("\n".join(out) + "\n")
    sys.exit(0 if ok else 1)
