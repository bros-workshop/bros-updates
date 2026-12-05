#!/usr/bin/env python3
"""The real bar and one real Prism notification on the show's private stage: stills, a recording, a formation strip.

    showoff/film/run.sh WORKDIR python3 -I -B showoff/film/bar/demo.py OUTDIR --deck hellfire
        [--style prism_deck|prism|island|classic] [--scene film|wallpaper] [--spectrum spectrum.json] [--extras]
        [--no-network] [--no-sound] [--volume 0.7]

Writes OUTDIR/DECK/: bar_alone.png, bar_crop.png, bar_right_3x.png, demo.mp4 (h264 yuv420p), prism_NNNN.png (test clock, ms into formation),
prism_strip.png, motion_strip.png (frames of the recording), with --extras also island_*.png, gems_*.png, and
result.json. Exits 1 if the recording came out short. One run holds the shared test-bed lock for about 45 s.
"""
import argparse
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
FILM = HERE.parent
sys.path.insert(0, str(FILM.parent / "lib"))
from showoff import env, reel, stage as stagemod  # noqa: E402
sys.path.insert(0, str(FILM))
import rig as rigmod  # noqa: E402
sys.path.insert(0, str(HERE))
import bar as barmod  # noqa: E402
import stage_services  # noqa: E402

W, H, SCALE = 1920, 1080, 1.5
STEPS = [0, 100, 200, 300, 450, 600, 800, 960]
NOTE_AT = 1.0                    # seconds into the recording
SHOW = [90, 150, 220, 300, 420, 560, 750, 990]      # formation ms to pull out of the recording


def recorder(codec: str, out: Path) -> list[str]:
    """take.py's wf-recorder call, plus -D (capture every frame, so a still screen does not shorten the file). VAAPI by
    default: on a busy machine the CPU encoder fell behind and wf-recorder dropped its backlog when stopped."""
    enc = (["-c", "h264_vaapi", "-d", "/dev/dri/renderD128", "-p", "qp=16"] if codec == "h264_vaapi"
           else ["-c", "libx264", "-p", "preset=ultrafast", "-p", "crf=12", "-x", "yuv420p"])
    return ["wf-recorder", "-y", "-D", "-o", stagemod.OUTPUT, "-r", "60", *enc, "-f", str(out)]


def duration(video: Path) -> float:
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(video)],
                       capture_output=True, text=True, check=True)
    return float(r.stdout.strip())


def toast_box(b: "barmod.Bar", state: dict) -> tuple[int, int, int, int]:
    """The first card plus its surroundings, physical px, from the toast layer and the card rect the shell reports."""
    layer = next((l for l in b.layers() if l["namespace"] == "noctalia-notification"), None)
    card = state["entries"][0].get("card")
    if not layer or not card:
        return (360, 0, 1560, 330)
    x = (layer["x"] + card[0]) * SCALE
    y = (layer["y"] + card[1]) * SCALE
    cw, ch = card[2] * SCALE, card[3] * SCALE
    return (max(0, int(x - 60)), 0, min(W, int(x + cw + 60)), min(H, int(y + ch + 60)))


def strip(frames: list[tuple[str, Path]], box, out: Path, cols: int = 2) -> None:
    from PIL import Image, ImageDraw, ImageFont
    tiles = [(label, Image.open(p).convert("RGB").crop(box)) for label, p in frames]
    tw, th = tiles[0][1].size
    rows = (len(tiles) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * tw + (cols + 1) * 8, rows * (th + 28) + 8), (24, 24, 28))
    draw = ImageDraw.Draw(sheet)
    try:
        font = ImageFont.truetype("/usr/share/fonts/TTF/DejaVuSans-Bold.ttf", 18)
    except OSError:
        font = ImageFont.load_default()
    for i, (label, im) in enumerate(tiles):
        x = 8 + (i % cols) * (tw + 8)
        y = 8 + (i // cols) * (th + 28)
        draw.text((x + 4, y + 2), label, fill=(235, 235, 235), font=font)
        sheet.paste(im, (x, y + 24))
    sheet.save(out)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("outdir", type=Path)
    ap.add_argument("--deck", required=True)
    ap.add_argument("--style", default="prism_deck", choices=("prism_deck", "prism", "island", "classic"))
    ap.add_argument("--scene", default="film", choices=("film", "wallpaper"),
                    help="film: the take's scene (two sample windows); wallpaper: the shell draws the deck's wallpaper")
    ap.add_argument("--spectrum", type=Path, help="spectrum.json for the film scene's player window")
    ap.add_argument("--seconds", type=float, default=6.0)
    ap.add_argument("--app", default="Discord")
    ap.add_argument("--title", default="skate crew")
    ap.add_argument("--body", default="session at 9, bring the long board")
    ap.add_argument("--speed", type=float, help="Prism speed, 1.0 = formed in 960 ms (default: the product's 0.25)")
    ap.add_argument("--viz", action="store_true", help="the bar's spectrum widget, fed from --spectrum")
    ap.add_argument("--extras", action="store_true", help="also still the island cards and the workspace gems")
    ap.add_argument("--codec", default="h264_vaapi", choices=("h264_vaapi", "libx264"))
    ap.add_argument("--no-network", action="store_true", help="no mock NetworkManager: the bar says Wi-Fi off")
    ap.add_argument("--no-sound", action="store_true", help="no private PipeWire: the bar shows the muted speaker")
    ap.add_argument("--volume", type=float, default=0.70, help="what the sound icon reads, 0..1")
    a = ap.parse_args()

    out = a.outdir.resolve() / a.deck
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    log = open(out / "demo.log", "w")
    t_start = time.monotonic()

    def say(msg: str) -> None:
        log.write(f"{time.monotonic() - t_start:7.2f} {msg}\n")
        log.flush()

    run = out / "rig"
    run.mkdir()
    rig = rigmod.Rig(run)
    card = reel.deck_card(a.deck)
    reel.write_assets({"decks": {a.deck: card}, "motion": "full"}, run)
    (run / f"deck-{a.deck}.card.json").write_text(json.dumps(card))
    st = rig.stage("bar", size=(W, H), scale=SCALE, log=say, background="rgba(05060aff)",
                   extra={"HYPRBRO_OUTLINE_FRONT": "on"})
    result = {"deck": a.deck, "style": a.style, "scene": a.scene, "ok": False}
    b = None
    try:
        st.start()
        outline = env.ROOT / "outline" / "build" / "hypr-outline.so"
        if outline.is_file():
            say("outline: " + st.ctl("plugin", "load", str(outline))[:120])
        say("fragment: " + st.eval(f'dofile({stagemod.lua_str(card["fragment"])})')[:200])
        st.eval('hl.config({ general = { gaps_out = { top = 24, right = 96, bottom = 120, left = 96 } } })')
        b = barmod.start_bar(st, a.deck, out / "bar", wallpaper=a.scene == "wallpaper", notify_style=a.style,
                             speed=a.speed, viz=a.viz, network=not a.no_network, sound=not a.no_sound,
                             volume=a.volume, log=say)
        result["ride"] = b.deck.pop("_film", {})
        t0 = time.time() + 2.0                       # film time 0 of the scene (its sync mark flashes at t0 - 1)
        if a.scene == "film":
            spec = a.spectrum.resolve() if a.spectrum else Path("/nonexistent")
            st.spawn(["qs", "-p", str(env.COMP_DIR / "ui" / "film.qml")], log_name="ui.log", extra_env={
                "FILM_T0": str(int(t0 * 1000)), "FILM_DECK": str(run / f"deck-{a.deck}.card.json"),
                "FILM_SPECTRUM": str(spec), "HYPRBRO_ROOT": str(env.ROOT), "SHOWOFF_MOTION": "full"})
        if a.viz and a.spectrum:
            b.play_spectrum(a.spectrum.resolve(), t0)
        time.sleep(max(0.0, t0 + 1.5 - time.time()))
        b.capture(out / "bar_alone.png")
        result["layers"] = b.layers()
        result["wifi_status"] = b.msg("wifi-status", check=False)
        result["memory_kb"] = {"shell": stage_services.memory_kb(b.proc.pid)} | b.services.memory()

        rec = st.spawn(recorder(a.codec, out / "raw.mp4"), log_name="record.log")
        r0 = time.time()
        time.sleep(NOTE_AT)
        result["notified_at"] = round(time.time() - r0, 2)
        c0 = time.monotonic()
        result["id"] = b.notify(a.app, a.title, a.body)
        if a.style in ("prism", "prism_deck"):
            # how fast the formation clock runs against the wall clock, measured on this take
            e1, w1 = b.wait_cards(1)["entries"][-1], time.monotonic()
            time.sleep(0.8)
            e2, w2 = b.prism_state()["entries"][-1], time.monotonic()
            result["formation_rate"] = round((e2["t"] - e1["t"]) / ((w2 - w1) * 1000), 3)
            result["formation_ms_at_notify_return"] = round(e1["t"] - (w1 - c0) * 1000 * result["formation_rate"], 1)
        time.sleep(max(0.0, r0 + a.seconds - time.time()))
        os.killpg(rec.pid, signal.SIGINT)
        rec.wait(timeout=20)
        say("recorded")
        result["recording_s"] = round(duration(out / "raw.mp4"), 2)

        # stills on the test clock: the same notification, born frozen, stepped through its formation
        b.clear()
        time.sleep(1.2)
        shots = []
        if a.style in ("prism", "prism_deck"):
            b.prism_clock(0)
            b.notify(a.app, a.title, a.body)
            state = b.wait_cards(1)
            time.sleep(0.4)
            fronts = []
            for ms in STEPS:
                b.prism_clock(ms)
                time.sleep(0.25)
                p = out / f"prism_{ms:04d}.png"
                b.capture(p)
                e = b.prism_state()["entries"][0]
                fronts.append({"ms": ms, "front": e.get("front")})
                shots.append((f"{ms} ms", p))
            box = toast_box(b, state)
            result.update(test_clock=True, fronts=fronts, box=box, state=state)
            b.prism_live()
            time.sleep(1.2)
            b.capture(out / "prism_live.png")
            b.clear()
            time.sleep(1.2)
        else:
            b.notify(a.app, a.title, a.body)
            time.sleep(1.5)
            b.capture(out / "toast.png")
            b.clear()
            time.sleep(1.0)

        if a.extras:
            media = {"kind": "media", "title": f"{card['title']} (night mix)", "body": "BrOS radio",
                     "art": card["wallpaper"], "player": "BrOS"}
            for kind, fire, wait in (("volume", lambda: b.island("volume", "0.72"), 0.8),
                                     ("deck", lambda: b.island("deck"), 0.9), ("media", lambda: b.card(media), 0.9)):
                fire()
                time.sleep(wait)
                b.capture(out / f"island_{kind}.png")
                b.island_clear()
                time.sleep(1.0)
            b.gems("fake")
            b.gems("wrap", "on")
            b.gems("kickflip", "on")
            time.sleep(0.5)
            b.capture(out / "gems_rest.png")
            b.gems("kfplay", "1>2")
            time.sleep(0.12)
            b.capture(out / "gems_moving.png")
            time.sleep(0.8)
        result["alive_at_end"] = b.alive()
        result["ok"] = True
    finally:
        if b:
            b.stop()
        rig.close()
        (out / "result.json").write_text(json.dumps(result, indent=1, default=str))

    # wf-recorder writes limited-range pixels but flags the stream full range, which lifts black from 6 to 20 on
    # decode. Correct the flag; no pixel is re-encoded, and the file reads as plain yuv420p.
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(out / "raw.mp4"), "-c", "copy", "-bsf:v",
                    "h264_metadata=video_full_range_flag=0", "-movflags", "+faststart", str(out / "demo.mp4")], check=True)
    (out / "raw.mp4").unlink()
    from PIL import Image
    Image.open(out / "bar_alone.png").crop((0, 0, W, 140)).save(out / "bar_crop.png")
    right = Image.open(out / "bar_alone.png").crop((880, 0, W, 54))      # the bar's right-hand side, at 3x
    right.resize((right.width * 3, right.height * 3), Image.LANCZOS).save(out / "bar_right_3x.png")
    box = tuple(result.get("box") or (360, 0, 1560, 330))
    if shots:
        strip(shots, box, out / "prism_strip.png")
    frames = []
    rate = result.get("formation_rate") or 1.0
    for i, ms in enumerate(SHOW):
        dt = ms / 1000 / rate
        if result["notified_at"] + dt >= a.seconds - 0.2:
            break
        p = out / f"motion_{i}.png"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{result['notified_at'] + dt:.3f}", "-i",
                        str(out / "demo.mp4"), "-frames:v", "1", str(p)], check=True)
        if not p.exists():
            break
        frames.append((f"recording, {dt:.2f} s after notify", p))
    if frames:
        strip(frames, box, out / "motion_strip.png")
    for i in range(len(frames)):
        (out / f"motion_{i}.png").unlink()
    short = result["recording_s"] < a.seconds - 0.5
    if short:
        say(f"SHORT RECORDING: {result['recording_s']} s of {a.seconds} s")
    say("done")
    print(json.dumps({"out": str(out), "ok": result["ok"] and not short, "recording_s": result["recording_s"],
                      "seconds": round(time.monotonic() - t_start, 1)}))
    return 0 if result["ok"] and not short else 1


if __name__ == "__main__":
    sys.exit(main())
