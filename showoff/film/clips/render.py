#!/usr/bin/env python3
"""The Show Off film's pre-rendered clips: boot, lock scenes, savers, arcade and the power menu.

    python3 -I showoff/film/clips/render.py OUT [CLIP...]      # default: every clip
    python3 -I showoff/film/clips/render.py OUT --list
    python3 -I showoff/film/clips/render.py OUT --sheets-only  # contact sheets and manifest from OUT/*.mp4

Every renderer runs through showoff/film/run.sh (empty environment, throwaway HOME under OUT/sb/NAME, the
shared test-bed lock held for one chunk at a time, under about a minute each). Nothing here can reach a live
session: the renderers are the components' offscreen paths (bouncer render-test, hyprbro-zone render,
hyprbro-arcade --render, `hyprbro-peace render` with render as the first word, and Drop In's plyshot under
bwrap). Output: OUT/NAME.mp4 (1920x1080, 60 fps, h264 crf 14, yuv420p, no audio), OUT/sheets/NAME.jpg (12
frames), OUT/sheets/overview.jpg, OUT/manifest.json. PNG frames are deleted after each clip is encoded.

The film runs at 120 BPM: a beat is 30 frames at 60 fps, and every clip is a whole number of beats long with
its key event on a beat boundary (recorded in the manifest).
"""
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
RUN = ROOT / "showoff/film/run.sh"
FPS = 60
BEAT = 30            # frames per beat at 120 BPM
CRF = 14
BOUNCER = "bouncer/build/bouncer"
ZONE = "zone/build/hyprbro-zone"
ARCADE = "arcade/build/hyprbro-arcade"
PEACE = "peaceout/build/hyprbro-peace"
DECKS = ["golden-era", "hellfire", "hackerman", "hyperborea", "vaporwave", "zalgo"]

OUT = None           # set in main


# ----------------------------------------------------------------------------------------------- plumbing
def run(box, cmd, *, lock=True, env=None, quiet=True):
    """cmd through run.sh with OUT/sb/BOX as its throwaway world; env goes in via `env` inside the wrapper."""
    work = OUT / "sb" / box
    full = [str(RUN), str(work)] + (["env"] + [f"{k}={v}" for k, v in env.items()] if env else []) + [str(c) for c in cmd]
    e = dict(os.environ)
    e.pop("FILM_NO_LOCK", None)
    if not lock:
        e["FILM_NO_LOCK"] = "1"
    r = subprocess.run(full, cwd=ROOT, env=e, stdout=subprocess.PIPE if quiet else None, stderr=subprocess.PIPE if quiet else None, text=True)
    if r.returncode:
        sys.stderr.write((r.stdout or "") + (r.stderr or "") + f"\nfailed ({r.returncode}): {' '.join(full)}\n")
        raise SystemExit(1)
    return r.stdout or ""


def rel(p):
    """A path as the manifest records it: relative to OUT or the repo."""
    p = Path(p)
    for base, tag in ((OUT, "OUT"), (ROOT, "")):
        try:
            r = p.relative_to(base)
            return f"{tag}/{r}" if tag else str(r)
        except ValueError:
            pass
    return str(p)


def deck(name):
    p = OUT / "decks" / f"{name}.json"
    if not p.exists():
        p.parent.mkdir(parents=True, exist_ok=True)
        run("decks", ["python3", "-I", "-c",
                      "import json,sys; sys.path.insert(0, sys.argv[1]); from longboard import deck; "
                      "json.dump(deck.resolve(sys.argv[2], use_overrides=False), open(sys.argv[3], 'w'), indent=1)",
                      ROOT / "longboard/lib", name, p], lock=False)
    return p


def desktop():
    """The desktop under the savers: a frame of a sandboxed BrOS take (sample windows only), 1920x1080 PNG."""
    p = OUT / "desktop-golden-era.png"
    if not p.exists():
        from PIL import Image
        Image.open(HERE / "desktop-golden-era.jpg").convert("RGB").save(p)
    return p


def fresh(path):
    path = Path(path)
    if path.exists():
        shutil.rmtree(path)
    path.mkdir(parents=True)
    return path


def encode(name, frames, *, scale=False):
    """frames: an ordered list of image paths (repeats allowed) -> OUT/NAME.mp4 at 60 fps."""
    seq = fresh(OUT / "frames" / name / "_seq")
    for i, f in enumerate(frames):
        os.link(f, seq / f"{i:05d}{Path(f).suffix}")
    ext = Path(frames[0]).suffix
    vf = "scale=1920:1080:flags=lanczos," if scale else ""
    mp4 = OUT / f"{name}.mp4"
    run("encode", ["ffmpeg", "-nostdin", "-v", "error", "-y", "-framerate", FPS, "-i", seq / f"%05d{ext}",
                   "-vf", vf + "format=yuv420p", "-c:v", "libx264", "-preset", "medium", "-crf", CRF,
                   "-threads", "4", "-an", "-movflags", "+faststart", mp4])
    return mp4


def done(name):
    shutil.rmtree(OUT / "frames" / name, ignore_errors=True)


def times(t0, step, n):
    return [round(t0 + i * step, 4) for i in range(n)]


def fmt_t(t):
    return f"{t:.3f}".rstrip("0").rstrip(".") or "0"


def bouncer_scene(name, deck_name, scene, tlist, opts, chunk=32, sub="", quality=2):
    """Scene frames at exact times (render-test --only scenes), at most 32 times per lock hold."""
    d = OUT / "frames" / name / (sub or "bg")
    d.mkdir(parents=True, exist_ok=True)
    for i in range(0, len(tlist), chunk):
        part = tlist[i:i + chunk]
        arg = ",".join(fmt_t(t) for t in part)
        assert len(arg) < 250, "render-test reads at most 255 characters of --times"
        run("bouncer", [BOUNCER, "render-test", "--out", d, "--quality", quality, "--only", "scenes",
                        "--background", scene, *opts, "--times", arg],
            env={"HYPRBRO_DECK": deck(deck_name), "HYPRBRO_MOTION": "full"})
    files = [d / f"bg-{scene}-q{quality}-t{round(t * 1000):05d}.png" for t in tlist]
    missing = [f for f in files if not f.exists()]
    if missing:
        raise SystemExit(f"{name}: render-test wrote no {missing[0].name}")
    return files


def zt(t):
    """A zone time: the renderer steps on a 1/fps grid and only lands on a requested time at or just below a grid
    point, so times are passed as exact k/60 values floored at 1e-9."""
    return f"{math.floor(t * 1e9 + 1e-3) / 1e9:.9f}"


def zone_frames(name, saver, deck_name, tlist, duration, chunk=64, extra=()):
    d = OUT / "frames" / name / "z"
    d.mkdir(parents=True, exist_ok=True)
    for i in range(0, len(tlist), chunk):
        part = tlist[i:i + chunk]
        run("zone", [ZONE, "render", saver, "--out", d, "--duration", fmt_t(duration), "--fps", FPS, "--scale", "1",
                     "--deck", deck(deck_name), "--desktop", desktop(), "--seed", "7", *extra,
                     "--times", ",".join(zt(t) for t in part)])
    files = [d / f"{saver}-{float(zt(t)):06.2f}.png" for t in tlist]
    if len(set(files)) != len(files):
        raise SystemExit(f"{name}: two times share a file name (zone names frames to 1/100 s)")
    return files


def luma(path, box=None):
    """Mean luminance (0..255) of an image or a box of it given in fractions (x0, y0, x1, y1)."""
    import numpy as np
    from PIL import Image
    im = Image.open(path).convert("L")
    if box:
        w, h = im.size
        im = im.crop((int(box[0] * w), int(box[1] * h), int(box[2] * w), int(box[3] * h)))
    return float(np.asarray(im, dtype=np.float32).mean())


def first_rise(files, box=None, frac=0.5):
    """Index of the first frame whose luminance reaches frac of the way from the first frame's to the peak."""
    v = [luma(f, box) for f in files]
    lo, hi = v[0], max(v)
    for i, x in enumerate(v):
        if x >= lo + frac * (hi - lo):
            return i
    return 0


def bloom_frame(files, r0=290, r1=330):
    """The largest frame-to-frame rise of light in an annulus just outside the ring: the flare as the ring
    closes (the torus dots then grow in gradually over the next ~1.5 s)."""
    import numpy as np
    from PIL import Image
    yy, xx = np.mgrid[:1080, :1920]
    r = np.hypot(xx - 960, yy - 540)
    m = (r > r0) & (r < r1)
    v = [float(np.asarray(Image.open(f).convert("L"), dtype=np.float32)[m].mean()) for f in files]
    return max(range(1, len(v)), key=lambda i: v[i] - v[i - 1])


def fit(frames, n, key=None, at=None):
    """Exactly n frames: shift so frames[key] lands on output frame `at` (padding with the first frame in front),
    then trim or hold the last frame. Returns (frames, key frame in the output)."""
    if key is not None and at is not None:
        if key < at:
            frames = [frames[0]] * (at - key) + list(frames)
        else:
            frames = list(frames[key - at:])
        key = at
    frames = list(frames[:n]) + [frames[-1]] * max(0, n - len(frames))
    return frames, key


# ----------------------------------------------------------------------------------------------- the clips
CLIPS = {}


def clip(fn):
    CLIPS[fn.__name__.replace("_", "-")] = fn
    return fn


def plymouth(name, deck_name, act, size, seconds, fps, events, vf=None):
    """Drop In's theme through plyshot (plycap.sh: render.sh's bwrap jail + FIFO capture + fc-match memo).
    Returns the deduplicated frames: one per refresh of the theme script, whose clock advances per refresh."""
    w = OUT / "frames" / name
    theme = w / "theme-src"
    run("plymouth", ["python3", ROOT / "dropin/plymouth/gen_plymouth.py", theme, "--deck", deck(deck_name),
                     "--size", size, "--act", act], lock=False)
    so = OUT / "fcmemo.so"
    if not so.exists() or (HERE / "fcmemo.c").stat().st_mtime > so.stat().st_mtime:
        subprocess.run(["cc", "-O2", "-shared", "-fPIC", "-o", so, HERE / "fcmemo.c", "-ldl"], check=True)
    cap = w / "cap"
    env = {"PLYCAP_VF": vf} if vf else None
    run("plymouth", [HERE / "plycap.sh", so, theme, cap, act, size, seconds, fps, *events], env=env)
    log = (cap / "log").read_text()
    m = re.search(r"plyshot: (\d+) frames captured, (\d+) flushes in ([\d.]+) s", log)
    dd = fresh(w / "dd")
    run("encode", ["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", cap / "frames.mkv",
                   "-vf", "mpdecimate=hi=1:lo=1:frac=0:max=0", "-fps_mode", "passthrough", dd / "%05d.png"])
    files = sorted(dd.glob("*.png"))
    stats = {"captured": int(m[1]), "flushes": int(m[2]), "wall_seconds": float(m[3]), "distinct": len(files)} if m else {}
    (cap / "frames.mkv").unlink(missing_ok=True)
    return files, stats


def boot_events(scale):
    """Drop In's fixture boot log (dropin/tools/plyshot/boot-status.sh) at `scale` x its times, plus made-up
    gauge readings (boot-metrics' 'hyprbro:stat' packets) so the panel is live; none of it is the host's."""
    txt = (ROOT / "dropin/tools/plyshot/boot-status.sh").read_text()
    ev = []
    for e in re.findall(r"^\s*'([^']*)'", txt, re.M):
        t, rest = e.split(":", 1)
        if "[ WARN ]" in rest or "[ FAIL ]" in rest:          # a product demo boots clean: OK and INFO lines only
            continue
        ev.append((float(t) * scale, rest))
    ev.append((0.5 * scale, "status:hyprbro:gpu 00 BrOS Graphics"))
    t, i = 0.9, 0
    while t < 8.3:
        cpu = int(38 + 30 * math.sin(i * 1.3) ** 2)
        mem, net = 22 + i, 0 if i < 4 else 100
        gpu = int(12 + 20 * abs(math.sin(i * 0.7)))
        svc = min(100, 30 + i * 6)
        ev.append((t * scale, f"status:hyprbro:stat {cpu:03d} {cpu}% of 16 threads|{mem:03d} {mem * 0.32:.1f} / 32.0 GiB|"
                   f"041 41% of 1.8 TB|{net:03d} {net // 100} / 1 links up|{gpu:03d} {gpu}% busy|"
                   f"{svc:03d} {svc * 74 // 100} / 74 active|bros|6.18.4-bros|{int(t * 1000)}|"))
        t += 0.3
        i += 1
    return [f"{t:.3f}:{rest}" for t, rest in sorted(ev, key=lambda x: x[0])]


@clip
def boot_terminal():
    """Root Access, Drop In's Terminal act: the ring, the console snapping open, the boot log racing past live
    gauges, the hand-over back to the badge. Script frames played at 60 fps = 2x the theme's 30 Hz pace."""
    files, st = plymouth("boot-terminal", "hackerman", "verbose", "1920x1080", 10.4, 40, boot_events(1.0))
    key = first_rise(files, box=(0.05, 0.3, 0.65, 0.8), frac=0.5)          # the console surface appears
    n = 8 * BEAT
    seq, k = fit(files, n, key, BEAT)
    return dict(frames=seq, key=k, deck="hackerman", renderer="plyshot (dropin/tools/plyshot) via clips/plycap.sh",
                args=["gen_plymouth.py --size 1920x1080 --act verbose", "plycap.sh verbose 1920x1080 10.4 s @ 40 fps",
                      "events: boot-status.sh x1.0 + synthetic hyprbro:stat gauges"],
                source_fps=30, capture=st,
                note="Terminal act on Root Access: ring, console snaps open on beat 1, log races (2x) past live gauges, hand-over to the badge.")


@clip
def boot_torus():
    """Golden Era, the Torus act, rendered at 3840x2160 and center-cropped to 1080p (a 2x closer framing at native
    sharpness): the ring draws itself, then the rainbow torus blooms around BrOS. Played at the script's pace
    (30 Hz act, each frame shown twice)."""
    files, st = plymouth("boot-torus", "golden-era", "torus", "3840x2160", 6.4, 40,
                         ["1.5:progress:0.3", "4:progress:0.7", "6:progress:0.9"], vf="crop=1920:1080:960:540")
    key = bloom_frame(files)
    doubled = [f for f in files for _ in (0, 1)]
    seq, k = fit(doubled, 8 * BEAT, 2 * key, 2 * BEAT)
    return dict(frames=seq, key=k, deck="golden-era", renderer="plyshot (dropin/tools/plyshot) via clips/plycap.sh",
                args=["gen_plymouth.py --size 3840x2160 --act torus", "plycap.sh torus 3840x2160 6.4 s @ 40 fps",
                      "ffmpeg crop=1920:1080:960:540 (center)", "events: progress 0.3@1.5 0.7@4 0.9@6"],
                source_fps=30, capture=st,
                note="Torus on Golden Era, 2x closer (4K render, center crop): the ring draws itself and closes with a flare on beat 2, BrOS fades in, the torus dots bloom around it over beats 3-4.5.")


@clip
def lock_prism_ignite():
    t = times(0.0, 1 / 60, 6 * BEAT)
    files = bouncer_scene("lock-prism-ignite", "vaporwave", "prism", t, ["--prism-shape", "d20"])
    return dict(frames=files, key=60, deck="vaporwave", renderer=f"{BOUNCER} render-test --only scenes",
                args=["--background prism --prism-shape d20 --quality 2", "--times 0.000..2.983 step 1/60 (real time)"],
                note="Prism ignition: the beam strikes out of black and the engraved d20 materializes around it (fully lit on beat 2).")


@clip
def lock_prism_cuts():
    files, segs = [], []
    for i, shape in enumerate(["crystal", "d20", "d6", "d8"]):
        t = times(4.0 + i * 1.0, 1 / 60, 2 * BEAT)  # continuous time across the cuts
        files += bouncer_scene("lock-prism-cuts", "vaporwave", "prism", t, ["--prism-shape", shape], sub=shape)
        segs.append(shape)
    return dict(frames=files, key=0, cuts=[0, 60, 120, 180], deck="vaporwave", renderer=f"{BOUNCER} render-test --only scenes",
                args=["--background prism --quality 2", "--prism-shape crystal|d20|d6|d8, 2 beats each",
                      "--times 4.000..7.983 step 1/60, continuous across the cuts"],
                note="Four cuts on the beat (crystal, d20, d6, d8), 2 beats each, over one continuous beam and camera; the side dice keep drifting across the cuts.")


@clip
def lock_nightmarket_walk():
    step = 2.5 / 60    # 2.5x real time, still smooth: the dolly is slow
    t = times(0.525, step, 10 * BEAT)   # starts so the measured full glow (below) falls on frame 30
    files = bouncer_scene("lock-nightmarket-walk", "vaporwave", "nightmarket", t,
                          ["--nightmarket-walk", "true", "--nightmarket-props", "true"])
    key = first_rise(files[:90], frac=0.85)
    if key != BEAT:
        print(f"   note: Night Market full glow measured at frame {key}, expected {BEAT}", flush=True)
    return dict(frames=files, key=BEAT, measured_key=key, deck="vaporwave", renderer=f"{BOUNCER} render-test --only scenes",
                args=["--background nightmarket --nightmarket-walk true --nightmarket-props true --quality 2",
                      f"--times 0.525..{t[-1]:.3f} step {step:.5f} (2.5x real time)"],
                note="Night Market: the neon powers up, then the dolly walks the wet alley at 2.5x; signs at full glow near beat 1.")


@clip
def lock_nightmarket_decks():
    step = 2.5 / 60
    files = []
    for i, d in enumerate(["golden-era", "hellfire", "hackerman", "hyperborea"]):
        t = times(16.0 + i * 2 * BEAT * step, step, 2 * BEAT)   # the walk keeps going across the cuts
        files += bouncer_scene("lock-nightmarket-decks", d, "nightmarket", t,
                               ["--nightmarket-walk", "true", "--nightmarket-props", "true"], sub=d)
    return dict(frames=files, key=0, cuts=[0, 60, 120, 180], deck="golden-era, hellfire, hackerman, hyperborea",
                renderer=f"{BOUNCER} render-test --only scenes",
                args=["--background nightmarket --nightmarket-walk true --nightmarket-props true --quality 2",
                      "--times 16.000..25.958 step 0.04167 (2.5x), one deck per 2 beats, continuous dolly"],
                note="Deck montage: one continuous Night Market dolly repainted in four decks, a cut every 2 beats.")


@clip
def lock_zalgo_slider():
    d = OUT / "frames" / "lock-zalgo-slider" / "w"
    d.mkdir(parents=True, exist_ok=True)
    run("bouncer", [BOUNCER, "render-test", "--out", d, "--only", "slide-live", "--slide_effect", "zalgo",
                    "--background", "prism", "--prism-shape", "d20"],
        env={"HYPRBRO_DECK": deck("zalgo"), "HYPRBRO_MOTION": "full"})
    src = sorted(d.glob("word-*.png"))
    if len(src) != 81:
        raise SystemExit(f"lock-zalgo-slider: expected 81 frames, got {len(src)}")
    doubled = [f for f in src for _ in (0, 1)]            # 30 fps source, each frame shown twice
    seq, k = fit(doubled, 5 * BEAT, 0, 0)
    return dict(frames=seq, key=0, deck="zalgo", renderer=f"{BOUNCER} render-test --only slide-live",
                args=["--slide_effect zalgo --background prism --prism-shape d20", "81 frames at 30 fps, doubled to 60"],
                source_fps=30, note="The opt-in Zalgo glitch on the unlock slider over Prism (Zalgo deck), from the word's first frame.")


@clip
def saver_starfield():
    T = 14.0
    t = [510 / 60 + k / 60 for k in range(9 * BEAT)]       # 8.50 .. 12.983 s
    files = zone_frames("saver-starfield", "starfield", "golden-era", t, T)
    return dict(frames=files, key=8 * BEAT, deck="golden-era", renderer=f"{ZONE} render starfield",
                args=[f"--duration {T:g} --fps 60 --scale 1 --seed 7", "--times 8.500..12.983 step 1/60"],
                note="Starfield: the flight brakes and every star spirals onto the rainbow ring; the last stars melt into it on beat 8 (T-1.5 s).")


@clip
def saver_burnout():
    T = 18.0
    t = [1.0 + k / 60 for k in range(8 * BEAT)]
    files = zone_frames("saver-burnout", "burnout", "golden-era", t, T)
    return dict(frames=files, key=60, deck="golden-era", renderer=f"{ZONE} render burnout",
                args=[f"--duration {T:g} --fps 60 --scale 1 --seed 7 --desktop desktop-golden-era", "--times 1.00..4.983 step 1/60"],
                note="Burnout: ember-edged holes open in the desktop and eat it (first holes break through near beat 2); real time, short --duration.")


def arcade(name, scene, frames, warm, seed, extra_env=None):
    d = OUT / "frames" / name / "a"
    if d.exists():
        shutil.rmtree(d)
    d.parent.mkdir(parents=True, exist_ok=True)
    conf = OUT / "sb" / "arcade" / "home/.config/hyprbro"
    conf.mkdir(parents=True, exist_ok=True)
    (conf / "arcade.conf").write_text("colors = deck\ncrt = subtle\n")
    env = {"HYPRBRO_DECK": deck("golden-era"), **(extra_env or {})}
    run("arcade", [ARCADE, "--render", d, "--scene", scene, "--frames", frames, "--fps", FPS, "--warm", warm,
                   "--seed", seed, "--size", "1920x1080"], env=env)
    return sorted(d.glob("*.png"))


@clip
def arcade_launcher():
    src = arcade("arcade-launcher", "launcher", 150, 0, 7, {"ARCADE_RENDER_BOOT": "1", "ARCADE_RENDER_ENTER": "1"})
    key = first_rise(src, frac=0.5)
    seq, k = fit(src, 5 * BEAT, key, BEAT)
    return dict(frames=seq, key=k, deck="golden-era", renderer=f"{ARCADE} --render",
                args=["--scene launcher --frames 150 --fps 60 --warm 0 --seed 7", "ARCADE_RENDER_BOOT=1 ARCADE_RENDER_ENTER=1", "crt = subtle"],
                note="Arcade launcher arriving: CRT line, snap-open on beat 1, four glowing cards with their mini-games live.")


@clip
def arcade_shatter():
    src = arcade("arcade-shatter", "shatter", 5 * BEAT, 41.5, 11)
    return dict(frames=src, key=0, deck="golden-era", renderer=f"{ARCADE} --render",
                args=["--scene shatter --frames 150 --fps 60 --warm 41.5 --seed 11", "crt = subtle"],
                note="Shatter at its busiest: multiball, glass bricks bursting (seed 11 after 41.5 s of autopilot).")


@clip
def arcade_grind():
    src = arcade("arcade-grind", "grind:infinite", 5 * BEAT, 44, 11)
    return dict(frames=src, key=0, deck="golden-era", renderer=f"{ARCADE} --render",
                args=["--scene grind:infinite --frames 150 --fps 60 --warm 44 --seed 11", "crt = subtle"],
                note="Grind (infinite) with a long rainbow snake winding across the board (seed 11, 44 s in).")


@clip
def arcade_night():
    src = arcade("arcade-night", "night", 4 * BEAT, 23.8667, 11)   # the board swings to its B side mid-clip
    return dict(frames=src, key=BEAT, deck="golden-era", renderer=f"{ARCADE} --render",
                args=["--scene night --frames 120 --fps 60 --warm 23.8667 --seed 11", "crt = subtle"],
                note="Night Session mid-chase; the whole board swings round to its B side, mid-swing on beat 1 (seed 11, 23.87 s in).")


@clip
def peace_menu():
    """Stills of the menu arriving and of the send-off, at their true times (stop-motion, no blending), around the
    60 fps dial sweep (rendered at 1280x720 by the binary, upscaled to 1080p)."""
    box = "peace"
    st = OUT / "sb" / box / "home/.local/state/hyprbro/dropin"
    st.mkdir(parents=True, exist_ok=True)
    rig = OUT / "sb" / box / "rig.json"
    rig.write_text('{"panel": {"width": 1920, "height": 1080}}\n')
    # Drop In's wordmark for the ring, written the way peaceout/test/render.sh does (into this sandbox only)
    conf = run(box, ["python3", ROOT / "dropin/lib/dropin_common.py", "entrance-conf", deck("golden-era"), st / "wordmark.pgm"],
               lock=False, env={"HYPRBRO_RIG": rig})
    (st / "entrance.conf").write_text(conf)
    if "wordmark_ref=1080" not in conf:
        raise SystemExit("peace-menu: Drop In wrote no wordmark")
    d = fresh(OUT / "frames" / "peace-menu" / "p")
    # `render` MUST stay the first argument: any other first word is a real power action.
    run(box, [PEACE, "render", "--out", d, "--size", "1920x1080"],
        env={"HYPRBRO_DECK": deck("golden-era"), "PEACEOUT_RENDER_HOVER": "1"})
    from PIL import Image
    up = d / "up"
    up.mkdir()
    hover = []
    for i in range(186):
        p = up / f"h{i:04d}.png"
        Image.open(d / "hover" / f"f{i:04d}.png").convert("RGB").resize((1920, 1080), Image.LANCZOS).save(p, compress_level=1)
        hover.append(p)

    def stills(prefix, ts, start, end):
        """frames start..end-1 of the clip, each showing the latest still whose time has passed."""
        out = []
        for f in range(start, end):
            t = (f - start) / FPS
            pick = max(x for x in ts if x <= t + 1e-9)
            out.append(d / prefix.format(pick * 1000))
        return out

    menu_t = [0.0, 0.05, 0.10, 0.16, 0.24, 0.34, 0.50]
    send_t = [0.0, 0.08, 0.16, 0.22, 0.27, 0.36, 0.45, 0.55, 0.70, 0.90, 1.15, 1.6]
    seq = stills("menu-in-{:03.0f}ms.png", menu_t, 0, BEAT)                 # 0.0-0.5 s: arriving
    seq += hover                                                           # 0.5-3.6 s: one turn of the dial, settling
    seq += stills("sendoff-{:04.0f}ms.png", send_t, 0, 12 * BEAT - len(seq))   # 3.6 s on: squash, line, dot, ring
    return dict(frames=seq, key=9 * BEAT, events={"dial sweep starts": BEAT, "send-off starts": BEAT + len(hover),
                                                  "BrOS appears in the ring": 9 * BEAT},
                deck="golden-era", renderer=f"{PEACE} render (render as the first argument)",
                args=["render --out DIR --size 1920x1080", "PEACEOUT_RENDER_HOVER=1", "Drop In wordmark in the sandbox state (as peaceout/test/render.sh)"],
                source_fps="mixed: stills at 7 + 12 instants, dial sweep 60 fps at 1280x720 upscaled",
                note="Power menu: arrives (stop-motion stills), the light-beam dial sweeps once around at 60 fps, then the send-off squashes to a line, a dot, and the BrOS ring on beat 9.")


# ----------------------------------------------------------------------------------------------- outputs
def sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def probe(mp4):
    r = subprocess.run(["ffprobe", "-v", "error", "-count_frames", "-select_streams", "v", "-show_entries",
                        "stream=nb_read_frames,width,height,r_frame_rate,pix_fmt,codec_name", "-of", "json", mp4],
                       capture_output=True, text=True, check=True)
    return json.loads(r.stdout)["streams"][0]


def sheet(name, key=None, n=12):
    """12 evenly spaced frames (the key frame among them) with frame numbers."""
    from PIL import Image, ImageDraw
    mp4 = OUT / f"{name}.mp4"
    total = int(probe(mp4)["nb_read_frames"])
    picks = sorted(set([round(i * (total - 1) / (n - 1)) for i in range(n)] + ([key] if key is not None else [])))
    tmp = fresh(OUT / "frames" / f"_sheet-{name}")
    sel = "+".join(f"eq(n\\,{p})" for p in picks)
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", mp4, "-vf", f"select='{sel}'",
                    "-fps_mode", "passthrough", tmp / "%03d.png"], check=True)
    ims = sorted(tmp.glob("*.png"))
    tw, th, cols = 480, 270, 4
    rows = math.ceil(len(ims) / cols)
    S = Image.new("RGB", (cols * (tw + 4), rows * (th + 20) + 26), (14, 14, 18))
    dr = ImageDraw.Draw(S)
    dr.text((6, 6), f"{name}  ({total} frames, {total / FPS:.2f} s, {total / BEAT:g} beats)", fill=(235, 235, 235))
    for i, (p, f) in enumerate(zip(ims, picks)):
        x, y = (i % cols) * (tw + 4), 26 + (i // cols) * (th + 20)
        S.paste(Image.open(p).convert("RGB").resize((tw, th), Image.LANCZOS), (x, y))
        lab = f"frame {f}  beat {f / BEAT:.2f}" + ("  KEY" if f == key else "")
        dr.text((x + 4, y + th + 4), lab, fill=(255, 210, 90) if f == key else (200, 200, 200))
    out = OUT / "sheets" / f"{name}.jpg"
    out.parent.mkdir(exist_ok=True)
    S.save(out, quality=85)
    shutil.rmtree(tmp)
    return out


def overview(manifest):
    from PIL import Image, ImageDraw
    items = list(manifest["clips"].items())
    tw, th, cols = 384, 216, 4
    rows = math.ceil(len(items) / cols)
    S = Image.new("RGB", (cols * (tw + 4), rows * (th + 20)), (14, 14, 18))
    dr = ImageDraw.Draw(S)
    tmp = fresh(OUT / "frames" / "_overview")
    for i, (name, c) in enumerate(items):
        p = tmp / f"{name}.png"
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", OUT / c["file"], "-vf",
                        f"select='eq(n\\,{c['key_frame']})'", "-frames:v", "1", p], check=True)
        x, y = (i % cols) * (tw + 4), (i // cols) * (th + 20)
        S.paste(Image.open(p).convert("RGB").resize((tw, th), Image.LANCZOS), (x, y))
        dr.text((x + 4, y + th + 4), f"{name}  {c['beats']:g} beats", fill=(220, 220, 220))
    S.save(OUT / "sheets" / "overview.jpg", quality=85)
    shutil.rmtree(tmp)


def main():
    global OUT
    args = sys.argv[1:]
    if not args or args[0].startswith("-"):
        print(__doc__)
        return 2
    OUT = Path(args[0]).resolve()
    OUT.mkdir(parents=True, exist_ok=True)
    rest = args[1:]
    if "--list" in rest:
        for k, f in CLIPS.items():
            print(k)
        return 0
    sheets_only = "--sheets-only" in rest
    names = [a for a in rest if not a.startswith("-")] or list(CLIPS)
    for n in names:
        if n not in CLIPS:
            raise SystemExit(f"no clip {n}; --list shows them")
    mpath = OUT / "manifest.json"
    manifest = json.loads(mpath.read_text()) if mpath.exists() else {}
    manifest.update({"film_bpm": 120, "beat_frames": BEAT, "fps": FPS, "size": [1920, 1080],
                     "codec": f"h264 crf {CRF} yuv420p, no audio"})
    manifest.setdefault("clips", {})
    for n in names:
        if not sheets_only:
            shutil.rmtree(OUT / "frames" / n, ignore_errors=True)
            print(f"== {n}", flush=True)
            info = CLIPS[n]()
            frames = info.pop("frames")
            if len(frames) % BEAT:
                raise SystemExit(f"{n}: {len(frames)} frames is not a whole number of beats")
            encode(n, frames)
            done(n)
            info["frames"] = len(frames)
            info["key_frame"] = info.pop("key")
            entry = {"file": f"{n}.mp4", **info}
        else:
            entry = manifest["clips"][n]
        mp4 = OUT / entry["file"]
        pr = probe(mp4)
        entry.update(frames=int(pr["nb_read_frames"]), seconds=int(pr["nb_read_frames"]) / FPS,
                     beats=int(pr["nb_read_frames"]) / BEAT, fps=FPS, key_beat=entry["key_frame"] / BEAT,
                     sha256=sha256(mp4), bytes=mp4.stat().st_size,
                     stream=f"{pr['codec_name']} {pr['width']}x{pr['height']} {pr['pix_fmt']} {pr['r_frame_rate']}")
        entry["sheet"] = f"sheets/{n}.jpg"
        manifest["clips"][n] = entry
        sheet(n, entry["key_frame"])
        mpath.write_text(json.dumps(manifest, indent=1) + "\n")
        print(f"   {n}: {entry['frames']} frames, {entry['beats']:g} beats, key {entry['key_frame']}, {entry['bytes'] / 1e6:.1f} MB", flush=True)
    order = [k for k in CLIPS if k in manifest["clips"]]
    manifest["clips"] = {k: manifest["clips"][k] for k in order}
    mpath.write_text(json.dumps(manifest, indent=1) + "\n")
    overview(manifest)
    shutil.rmtree(OUT / "frames", ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
