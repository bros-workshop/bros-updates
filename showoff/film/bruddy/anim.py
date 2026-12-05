"""Animation helpers for the film's Bruddy clips: actors posed in screen space and played through the rig.

An Actor is one Bruddy on one fixed anchor (a point on the surface he starts on). Its key poses are authored at
beat times (120 BPM: a beat is 0.5 s, 30 frames at 60 fps) with screen-space helpers: put his pelvis here
(place), plant this foot on that surface (plant), put this hand there (reach). The keys compile to the rig's own
clip format (bruddy/rig/rig.py Clip) and play through rig.run, so the springs, breath, head velocity and the
head's world-space history all come from the rig. Blinks are keyed by hand (the rig's are random).

The sack (Sack) is film fakery: flights between contacts read off the actors' solved bones, as quadratic arcs
whose timing is warped so each crossing of a line lands exactly on the beat it is given.

render_video() renders frames in chunks of about a minute, each chunk holding the project's shared test-bed lock
(~/.cache/hyprbro/qemu/vm.lock) with a few workers under nice, encoding each chunk straight to the final codec;
the chunks are then joined without re-encoding. No PNG sequence is written.
"""
from __future__ import annotations

import fcntl
import math
import os
import subprocess
import time

import stage as S

FPS = 60
BEAT = 0.5
FPB = 30
LOCK = os.path.expanduser("~/.cache/hyprbro/qemu/vm.lock")


def fr(beat):
    return int(round(beat * FPB))


def smooth01(u):
    u = min(1.0, max(0.0, u))
    return u * u * (3 - 2 * u)


# ------------------------------------------------------------------------------------------ actor

class Actor:
    def __init__(self, name, ox, oy, s, facing=1, deck="world", seed=7):
        self.name, self.ox, self.oy, self.s, self.f = name, float(ox), float(oy), float(s), facing
        self.deck = deck
        self.seed = seed
        self.keys = []             # (seconds, {channel: value}, ease)
        self.marks = []
        self.poses = None

    # ---- mapping between screen px and the rig's adapted units (handles the pose's facing mirror)
    @staticmethod
    def kl():
        return S.rig.body_k()[0]

    @staticmethod
    def ka():
        return S.rig.body_k()[1]

    def full(self, **ch):
        """A full pose: DEFAULTS, the stand pose, then the given channels (named poses via base=...)."""
        base = ch.pop("base", "stand")
        p = {}
        for nm in ([base] if isinstance(base, str) else base):
            p.update(S.rig.expand(S.rig.POSES[nm]))
        p.update(S.rig.expand(ch))
        return S.rig.full_pose(p)

    def _pf(self, p):
        return 1.0 if p.get("facing", 1.0) >= 0 else -1.0

    def from_screen(self, p, X, Y):
        u = (X - self.ox) / (self.f * self.s)
        if self._pf(p) < 0:
            u = 2 * p["root_x"] * self.kl() - u
        return u, (self.oy - Y) / self.s

    def frame(self, p, B=None):
        B = B or S.rig.solve(p)
        return S.draw.Frame(self.ox, self.oy, self.s, self.f, self._pf(p), B.pelvis[0])

    def bone(self, p, name):
        B = S.rig.solve(p)
        return self.frame(p, B)(getattr(B, name))

    def place(self, p, X, Y):
        """Pelvis at screen (X, Y)."""
        kl, fa, fb = self.kl(), S.rig.foot_y(S.rig.author_body()), S.rig.foot_y()
        p["root_x"] = ((X - self.ox) / (self.f * self.s)) / kl
        p["root_y"] = ((self.oy - Y) / self.s - fb) / kl + fa
        return p

    def plant(self, p, side, X, ground):
        """Foot `side` planted at screen x X on a surface at screen y `ground`."""
        kl, fa = self.kl(), S.rig.foot_y(S.rig.author_body())
        ax, _ = self.from_screen(p, X, ground)
        p["ik_foot_%s_x" % side] = ax / kl
        p["ik_foot_%s_y" % side] = ((self.oy - ground) / self.s) / kl + fa
        p["ik_foot_%s_w" % side] = 1.0
        return p

    def free(self, p, *sides):
        for side in sides:
            p["ik_foot_%s_w" % side] = 0.0
        return p

    def reach(self, p, side, X, Y, bend=-1.0):
        """Hand `side` at screen (X, Y) (the rig's arm IK: pelvis-relative targets scaled by arm length)."""
        p["ik_hand_%s_w" % side] = 0.0
        B = S.rig.solve(p)
        hx, hy = self.from_screen(p, X, Y)
        p["ik_hand_%s_x" % side] = (hx - B.pelvis[0]) / self.ka()
        p["ik_hand_%s_y" % side] = (hy - B.pelvis[1]) / self.ka()
        p["ik_hand_%s_w" % side] = 1.0
        p["ik_hand_%s_bend" % side] = bend
        return p

    # ---- keys
    def key(self, beat, p, ease="inout", only=None):
        chans = {k: v for k, v in p.items() if not k.startswith("_") and (only is None or k in only)}
        self.keys.append((beat * BEAT, chans, ease))
        return p

    def blink(self, beat, dur=0.14):
        """A hand-keyed blink (lid down and up) at `beat`."""
        t = beat * BEAT
        self.keys.append((t - 0.001, {"lid": 0.0}, "inout"))
        self.keys.append((t + dur / 2, {"lid": 1.0}, "inout"))
        self.keys.append((t + dur, {"lid": 0.0}, "inout"))

    def mark(self, beat, kind, length=0.6, **kw):
        self.marks.append(dict(t=beat * BEAT + 1e-3, len=length, kind=kind, **kw))

    def clip(self, beats):
        keys = [{"t": t, "set": c, "ease": e} for t, c, e in sorted(self.keys, key=lambda k: k[0])]
        return S.rig.Clip({"name": self.name, "duration": beats * BEAT, "keys": keys, "blink": False,
                           "breathe": True, "interp": "ease", "marks": self.marks, "speech": []})

    def sample(self, beat):
        """The keyed pose at `beat` without springs (for computing IK at a key)."""
        c = self.clip(max(beat + 1, 1))
        return dict(c.sample(beat * BEAT))

    def run(self, beats):
        self._clip = self.clip(beats)
        self.poses = [p for _, p, _ in S.rig.run(self._clip, fps=FPS, secondary=1.0, tick=60, seed=self.seed)]
        return self.poses

    def bone_at(self, f, name):
        p = self.poses[min(f, len(self.poses) - 1)]
        return self.bone(p, name)

    def char(self, f, deck=None):
        """The stage's character dict for frame f."""
        p = self.poses[min(f, len(self.poses) - 1)]
        return {"deck": deck or self.deck, "x": self.ox, "y": self.oy, "s": self.s, "facing": self.f,
                "full": p, "marks": self.marks, "clip_t": f / FPS, "ground": getattr(self, "ground", None)}

    def bbox(self, f, pad=1.0):
        """Rough screen box around his head and its effect (what differs between decks: his white body does not).
        The fire streams up and back, so the box reaches higher than it reaches down."""
        p = self.poses[min(f, len(self.poses) - 1)]
        B = S.rig.solve(p)
        hx, hy = self.frame(p, B)(B.head)
        r = B.head_r * self.s * pad
        return hx - 1.5 * r, hy - 2.6 * r, hx + 1.5 * r, hy + 1.3 * r


# ------------------------------------------------------------------------------------------ the sack

class Sack:
    """Segments: ('hold', b0, b1, getter) follows a point (a hand); ('fly', b0, b1, p0, p1, apex_y, crossings)
    a quadratic arc from p0 to p1 peaking near apex_y, time-warped so it crosses `line` at the given beats;
    ('rest', b0, b1, p, bounce) lying still (with a small bounce at the start)."""

    def __init__(self, line_L=None):
        self.segs = []
        self.L = line_L              # the net: x + y = L

    def hold(self, b0, b1, getter):
        self.segs.append(("hold", b0, b1, getter))

    def fly(self, b0, b1, p0, p1, apex_y, cross=None):
        self.segs.append(("fly", b0, b1, p0, p1, apex_y, cross))

    def rest(self, b0, b1, p, bounce=0.0):
        self.segs.append(("rest", b0, b1, p, bounce))

    @staticmethod
    def _bez(p0, c, p1, u):
        return ((1 - u) ** 2 * p0[0] + 2 * u * (1 - u) * c[0] + u * u * p1[0],
                (1 - u) ** 2 * p0[1] + 2 * u * (1 - u) * c[1] + u * u * p1[1])

    def _ctrl(self, p0, p1, apex_y):
        # control point so the arc's highest point is about apex_y
        cy = 2 * apex_y - (p0[1] + p1[1]) / 2
        return ((p0[0] + p1[0]) / 2, cy)

    def _u_cross(self, p0, c, p1):
        if self.L is None:
            return None
        prev = None
        for i in range(401):
            u = i / 400
            x, y = self._bez(p0, c, p1, u)
            v = x + y - self.L
            if prev is not None and (v > 0) != (prev[1] > 0):
                return prev[0] + (u - prev[0]) * prev[1] / (prev[1] - v)
            prev = (u, v)
        return None

    def _warp(self, b, b0, b1, uc, bc):
        """u(beat): monotone, through (b0, 0), (bc, uc), (b1, 1) (piecewise quadratic, continuous speed)."""
        if uc is None or bc is None:
            return (b - b0) / (b1 - b0)
        # two segments with linear speed change: keep it simple and monotone (Hermite with averaged slopes)
        xs, ys = [b0, bc, b1], [0.0, uc, 1.0]
        m = [(ys[1] - ys[0]) / (xs[1] - xs[0]), 0.0, (ys[2] - ys[1]) / (xs[2] - xs[1])]
        m[1] = 2 / (1 / max(m[0], 1e-6) + 1 / max(m[2], 1e-6))
        m[0] = max(0.0, 1.5 * (ys[1] - ys[0]) / (xs[1] - xs[0]) - m[1] / 2)
        m[2] = max(0.0, 1.5 * (ys[2] - ys[1]) / (xs[2] - xs[1]) - m[1] / 2)
        i = 0 if b <= bc else 1
        x0, x1, y0, y1, m0, m1 = xs[i], xs[i + 1], ys[i], ys[i + 1], m[i], m[i + 1]
        h = x1 - x0
        t = (b - x0) / h
        h00, h10, h01, h11 = 2 * t ** 3 - 3 * t ** 2 + 1, t ** 3 - 2 * t ** 2 + t, -2 * t ** 3 + 3 * t ** 2, t ** 3 - t ** 2
        return h00 * y0 + h10 * h * m0 + h01 * y1 + h11 * h * m1

    def resolve(self):
        """Call after the actors have run: points given as callables are read off their bones."""
        out = []
        for sg in self.segs:
            sg = list(sg)
            for i, v in enumerate(sg):
                if callable(v) and sg[0] != "hold":
                    sg[i] = v()
            out.append(sg)
        self.rs = out
        self.cross_beats = []
        for sg in self.rs:
            if sg[0] == "fly":
                _, b0, b1, p0, p1, apex, cross = sg
                c = self._ctrl(p0, p1, apex)
                uc = self._u_cross(p0, c, p1)
                sg.append((c, uc))
                if uc is not None:
                    self.cross_beats.append(cross if cross is not None else b0 + uc * (b1 - b0))
        return self

    def at(self, beat):
        """-> (x, y), (vx, vy) px per beat, squash (1 = round)."""
        for sg in self.rs:
            kind, b0, b1 = sg[0], sg[1], sg[2]
            if not (b0 <= beat <= b1) and sg is not self.rs[-1]:
                continue
            if kind == "hold":
                p = sg[3](beat)
                return p, (0.0, 0.0), 1.0
            if kind == "rest":
                p, bounce = sg[3], sg[4]
                age = beat - b0
                dy = 0.0
                sq = 1.0
                if bounce and age < 0.6:
                    dy = -bounce * abs(math.sin(age / 0.6 * math.pi)) * (1 - age / 0.6)
                if age < 0.07:
                    sq = 0.72
                return (p[0], p[1] + dy), (0.0, 0.0), sq
            _, _, _, p0, p1, apex, cross, (c, uc) = sg
            u = self._warp(min(max(beat, b0), b1), b0, b1, uc, cross)
            e = 1e-3
            u2 = self._warp(min(max(beat + e, b0), b1), b0, b1, uc, cross)
            x, y = self._bez(p0, c, p1, u)
            x2, y2 = self._bez(p0, c, p1, u2)
            sq = 1.0
            for bb in (b0, b1):
                d = abs(beat - bb)
                if d < 0.08:
                    sq = min(sq, 0.72 + 0.28 * d / 0.08)
            return (x, y), ((x2 - x) / e, (y2 - y) / e), sq
        return (0.0, 0.0), (0.0, 0.0), 1.0


# ------------------------------------------------------------------------------------------ rendering

def _encode_cmd(path, alpha):
    base = ["ffmpeg", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgba" if alpha else "rgb24",
            "-s", "%dx%d" % (S.W, S.H), "-r", str(FPS), "-i", "-", "-an"]
    if alpha:
        return base + ["-c:v", "qtrle", "-pix_fmt", "argb", path]
    return base + ["-c:v", "libx264", "-preset", "medium", "-crf", "14", "-pix_fmt", "yuv420p", path]


_FRAME_FN = None


def _work(i):
    return i, _FRAME_FN(i).tobytes()


def _frames_in(path):
    """Frames in a finished chunk file (0 if it is missing or unreadable)."""
    if not os.path.exists(path) or os.path.getsize(path) < 1024:
        return 0
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_packets", "-show_entries",
                        "stream=nb_read_packets", "-of", "csv=p=0", path], capture_output=True, text=True)
    try:
        return int(r.stdout.strip().split(",")[0])
    except ValueError:
        return 0


def render_video(frame_fn, n, out_path, alpha=False, workers=3, chunk=30, frames=None, tmpdir=None, log=print,
                 keep=None, resume=False):
    """Render frames 0..n-1 through frame_fn(i) -> uint8 HxWx3 (or HxWx4 premultiplied when alpha) into out_path,
    in chunks that each hold the shared test-bed lock. keep: {frame index: callback(img)} for contact sheets.
    resume: keep chunk files left by an interrupted run of the SAME code and inputs when they hold exactly their
    frame count (the render is deterministic), and render only the rest."""
    global _FRAME_FN
    import multiprocessing as mp
    _FRAME_FN = frame_fn
    idx = list(frames) if frames is not None else list(range(n))
    tmpdir = tmpdir or os.path.dirname(out_path)
    ext = ".mov" if alpha else ".mp4"
    parts = []
    t0 = time.time()
    os.makedirs(os.path.dirname(LOCK), exist_ok=True)
    for ci in range(0, len(idx), chunk):
        part = os.path.join(tmpdir, ".part-%s-%03d%s" % (os.path.basename(out_path).split(".")[0], ci // chunk, ext))
        sub = idx[ci:ci + chunk]
        if resume and _frames_in(part) == len(sub):
            parts.append(part)
            log("chunk %d-%d kept from the interrupted run" % (sub[0], sub[-1]), flush=True)
            continue
        with open(LOCK, "a+") as lk:
            tw = time.time()
            fcntl.flock(lk, fcntl.LOCK_EX)
            waited = time.time() - tw
            ff = subprocess.Popen(_encode_cmd(part, alpha), stdin=subprocess.PIPE)
            with mp.get_context("fork").Pool(workers) as pool:
                for i, buf in pool.imap(_work, sub):
                    ff.stdin.write(buf)
                    if keep and i in keep:
                        import numpy as np
                        keep[i](np.frombuffer(buf, np.uint8).reshape(S.H, S.W, 4 if alpha else 3))
            ff.stdin.close()
            ff.wait()
            fcntl.flock(lk, fcntl.LOCK_UN)
        parts.append(part)
        log("chunk %d-%d done (%.0fs total, waited %.0fs for the lock)" % (sub[0], sub[-1], time.time() - t0, waited),
            flush=True)
    lst = os.path.join(tmpdir, ".parts.txt")
    with open(lst, "w") as fh:
        for p in parts:
            fh.write("file '%s'\n" % p)
    cmd = ["ffmpeg", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy"]
    if not alpha:
        cmd += ["-movflags", "+faststart"]
    subprocess.run(cmd + [out_path], check=True)
    for p in parts:
        os.remove(p)
    os.remove(lst)
    return out_path


def frames_from_video(path, idx, size=None, alpha=False):
    """Decode selected frames (by index) from a rendered video into PIL images, without writing files."""
    from PIL import Image
    import numpy as np
    w, h = S.W, S.H
    pf = "rgba" if alpha else "rgb24"
    ch = 4 if alpha else 3
    cmd = ["ffmpeg", "-loglevel", "error", "-i", path, "-f", "rawvideo", "-pix_fmt", pf, "-"]
    pr = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    want = set(idx)
    out = {}
    i = 0
    while True:
        buf = pr.stdout.read(w * h * ch)
        if len(buf) < w * h * ch:
            break
        if i in want:
            im = Image.fromarray(np.frombuffer(buf, np.uint8).reshape(h, w, ch), "RGBA" if alpha else "RGB")
            if size:
                im = im.resize(size, Image.LANCZOS)
            out[i] = im
        i += 1
        if i > max(want):
            break
    pr.terminate()
    pr.stdout.close()
    pr.wait()
    return out


def _font(path, size):
    from PIL import ImageFont
    try:
        return ImageFont.truetype(path, size)
    except OSError:
        return ImageFont.load_default()


def sheet(images, cols, labels, title, path, bg=(10, 9, 16)):
    from PIL import Image, ImageDraw
    w, h = images[0].size
    rows = math.ceil(len(images) / cols)
    sh = Image.new("RGB", (cols * w, rows * (h + 18) + 34), bg)
    d = ImageDraw.Draw(sh)
    d.text((8, 8), title, font=_font(S.FONT_UI, 18), fill=(230, 232, 240))
    fk = _font(S.FONT_KICK, 13)
    for k, im in enumerate(images):
        x, y = (k % cols) * w, 34 + (k // cols) * (h + 18)
        if im.mode == "RGBA":                 # premultiplied: out = rgb + checker * (1 - a)
            import numpy as np
            chk = Image.new("RGB", im.size, (60, 60, 70))
            dd = ImageDraw.Draw(chk)
            for yy in range(0, h, 16):
                for xx in range(0, w, 16):
                    if (xx // 16 + yy // 16) % 2:
                        dd.rectangle((xx, yy, xx + 15, yy + 15), fill=(90, 90, 100))
            a = np.asarray(im, np.float32) / 255
            c = np.asarray(chk, np.float32) / 255
            im = Image.fromarray((np.clip(a[..., :3] + c * (1 - a[..., 3:4]), 0, 1) * 255 + 0.5).astype(np.uint8))
        sh.paste(im, (x, y))
        d.text((x + 4, y + h + 2), labels[k], font=fk, fill=(150, 160, 185))
    sh.save(path, optimize=True)
