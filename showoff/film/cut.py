"""Cut time-aligned takes of one shot together: each deck in turn, the Prism front wiping one into the next.

    python3 -I showoff/film/cut.py OUT.mp4 --spectrum spectrum.json --score score.wav --takes DIR [--seconds S]

DIR holds one take per deck named in the score's marks (DECK.mkv with its DECK.run/ beside it, from take.py).
Every take ran the same clock, so frame n of the cut is frame n of each take after its sync mark; a wipe starts
early enough for the front to cross the middle of the frame on the bar line where the score changes arrangement.
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from prism_wipe import PrismWipe  # noqa: E402

ROOT = HERE.parents[1]
FPS = 60
W, H = 1920, 1080
FONT = ROOT / "bouncer" / "fonts" / "chakra-petch" / "ChakraPetch-Medium.ttf"


class Take:
    def __init__(self, path: Path, deck: str):
        self.deck = deck
        self.card = json.loads((path.with_suffix(".run") / f"deck-{deck}.card.json").read_text())
        self.proc = subprocess.Popen(
            ["ffmpeg", "-v", "error", "-i", str(path), "-vf", f"fps={FPS}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
            stdout=subprocess.PIPE, stdin=subprocess.DEVNULL)
        self.n = -1
        self.last = None
        mark = None
        while mark is None:                              # the sync mark: film time -1 s
            f = self._read()
            if f is None:
                raise SystemExit(f"{path}: no sync mark")
            if f[6:28, 6:28].min() > 200:
                mark = self.n
            elif self.n > FPS * 12:
                raise SystemExit(f"{path}: no sync mark in the first 12 s")
        self.zero = mark + FPS                           # take frame of film frame 0
        rb = [c for c in self.card["palette"].get("rainbow") or [] if isinstance(c, str)]
        if len(rb) < 2:
            rb = [self.card["palette"].get("accent", "#38d9de"), self.card["palette"].get("accent2", "#b669ff")]
        self.rainbow = np.array([[int(c[i:i + 2], 16) / 255 for i in (1, 3, 5)] for c in rb], np.float32)
        self.label = label(self.card)

    def _read(self):
        buf = self.proc.stdout.read(W * H * 3)
        if len(buf) < W * H * 3:
            return None
        self.n += 1
        self.last = np.frombuffer(buf, np.uint8).reshape(H, W, 3)
        return self.last

    def frame(self, film_frame: int) -> np.ndarray:
        want = self.zero + film_frame
        while self.n < want:
            if self._read() is None:
                break
        f = self.last.astype(np.float32) / 255.0
        la = self.label[..., 3:4]
        y0 = H - self.label.shape[0] - 46
        x0 = 144
        reg = f[y0:y0 + self.label.shape[0], x0:x0 + self.label.shape[1]]
        f[y0:y0 + self.label.shape[0], x0:x0 + self.label.shape[1]] = reg * (1 - la) + self.label[..., :3] * la
        return f

    def close(self):
        self.proc.kill()
        self.proc.wait()


def label(card: dict) -> np.ndarray:
    """The deck's name, small, lower left: a diamond in the deck's accent and letterspaced caps. RGBA float, straight alpha."""
    text = (card.get("title") or card["name"]).upper()
    font = ImageFont.truetype(str(FONT), 27)
    track = 7
    widths = [font.getlength(ch) for ch in text]
    tw = int(sum(widths) + track * (len(text) - 1))
    im = Image.new("RGBA", (tw + 80, 64), (0, 0, 0, 0))
    ink = Image.new("RGBA", im.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(ink)
    acc = card["palette"].get("accent", "#38d9de")
    cy = 32
    d.polygon([(16, cy - 9), (25, cy), (16, cy + 9), (7, cy)], fill=acc)
    x = 44.0
    for ch, cw in zip(text, widths):
        d.text((x, cy), ch, font=font, fill=(240, 244, 250, 235), anchor="lm")
        x += cw + track
    shadow = Image.new("RGBA", im.size, (0, 0, 0, 0))
    shadow.paste((0, 0, 0, 200), mask=ink.split()[3])
    im = Image.alpha_composite(im, shadow.filter(ImageFilter.GaussianBlur(5)))
    im = Image.alpha_composite(im, ink)
    return np.asarray(im, np.float32) / 255.0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("out", type=Path)
    ap.add_argument("--spectrum", type=Path, required=True)
    ap.add_argument("--score", type=Path, required=True)
    ap.add_argument("--takes", type=Path, required=True)
    ap.add_argument("--seconds", type=float)
    ap.add_argument("--stills", type=Path, help="also save these frames as PNG (a directory); every --still-every s")
    ap.add_argument("--still-at", default="", help="comma-separated film times to save")
    a = ap.parse_args()
    spec = json.loads(a.spectrum.read_text())
    marks = spec["marks"]
    total = a.seconds or spec["seconds"]
    takes = {m["deck"]: Take(a.takes / f"{m['deck']}.mkv", m["deck"]) for m in marks}
    wipe = PrismWipe(W, H)
    cuts = [(m["t"] - wipe.center_at, marks[i]["deck"], m["deck"]) for i, m in enumerate(marks[1:])]
    still_at = sorted(float(s) for s in a.still_at.split(",") if s)
    if a.stills:
        a.stills.mkdir(parents=True, exist_ok=True)
    enc = subprocess.Popen(
        ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
         "-i", str(a.score), "-c:v", "libx264", "-preset", "medium", "-crf", "17", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-b:a", "256k", "-movflags", "+faststart", "-shortest", str(a.out)], stdin=subprocess.PIPE)
    n_frames = int(total * FPS)
    for n in range(n_frames):
        t = n / FPS
        cur = marks[0]["deck"]
        frame = None
        for start, da, dbk in cuts:
            if t >= start + wipe.seconds:
                cur = dbk
            elif t >= start:
                frame = wipe.frame(takes[da].frame(n), takes[dbk].frame(n), t - start, takes[dbk].rainbow)
                break
        if frame is None:
            frame = takes[cur].frame(n)
        fade = min(1.0, t / 0.5, (total - t) / 0.7)
        if fade < 1:
            frame = frame * max(fade, 0.0) ** 1.5
        out = (np.clip(frame, 0, 1) * 255 + 0.5).astype(np.uint8)
        enc.stdin.write(out.tobytes())
        if still_at and t >= still_at[0]:
            Image.fromarray(out).save(a.stills / f"t{still_at.pop(0):06.2f}.png")
    enc.stdin.close()
    rc = enc.wait()
    for tk in takes.values():
        tk.close()
    print(json.dumps({"out": str(a.out), "frames": n_frames, "rc": rc,
                      "wipes": [round(c[0], 3) for c in cuts], "wipe_seconds": wipe.seconds}))
    return rc


if __name__ == "__main__":
    sys.exit(main())
