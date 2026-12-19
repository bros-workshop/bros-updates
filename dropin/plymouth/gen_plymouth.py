#!/usr/bin/env python3
"""Generate the HyprBro Plymouth script theme from the deck.

usage: gen_plymouth.py OUTDIR [--deck DECK.json] [--size WxH] [--install-dir /usr/share/plymouth/themes/hyprbro]
                              [--act NAME|shuffle]

OUTDIR receives hyprbro.plymouth, hyprbro.script and the PNG assets. --install-dir is the absolute path the
theme will live at (written into the .plymouth file; Plymouth needs absolute ImageDir/ScriptFile).
"""
import argparse
import json
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))

import numpy as np  # noqa: E402

import ringart as ra  # noqa: E402
from dropin_common import ALL_ACTS, hex_rgb, load_deck, panel_size  # noqa: E402

TEXTS = {
    "txt_slow_start": "BrOS needs a little more time to start.",
    "txt_slow_stop": "BrOS is still closing everything.",
    "txt_shutdown": "peace out, BrOS.",
    "txt_reboot": "see you in a minute, BrOS.",
    "txt_updates": "installing updates. hang tight, BrOS.",
    "txt_firmware": "updating firmware. don't power off, BrOS.",
    "txt_unlock": "unlock it, BrOS.",
    "handover_msg": "hyprbro:handover",
}


BOOT_FONT_MAX = 1_500_000   # bytes; the font file is copied into every initramfs image


def boot_font(family, *, mono=False):
    """A font family whose file is small enough for the initramfs. mkinitcpio copies whatever
    plymouth-font-file (fc-match) resolves Font= to, and a deck font like Inter resolves to a 13 MB .ttc
    collection (+4 MB per compressed image, measured). Plymouth's freetype label uses one face anyway."""
    import subprocess

    def resolve(name):
        try:
            out = subprocess.run(["fc-match", "-f", "%{file}", name], capture_output=True, text=True, timeout=10).stdout
            return out.strip() if out.strip() and os.path.isfile(out.strip()) else None
        except (OSError, subprocess.SubprocessError):
            return None
    fallbacks = (["JetBrains Mono", "DejaVu Sans Mono", "monospace"] if mono else
                 ["Noto Sans", "DejaVu Sans", "Cantarell", "Liberation Sans", "Sans"])
    for name in [family, *fallbacks]:
        f = resolve(name)
        if f and os.path.getsize(f) <= BOOT_FONT_MAX and not f.endswith((".ttc", ".otc")):
            return name, f
    return fallbacks[-1], resolve(fallbacks[-1])


def scr_str(s):
    return '"' + str(s).replace("\\", "\\\\").replace('"', '\\"') + '"'


def build(outdir, deck, size, install_dir, act=None):
    os.makedirs(outdir, exist_ok=True)
    pal = deck["palette"]
    W, H = size
    S = min(W, H)
    g = ra.geometry(S)

    ring, pieces = ra.lit_ring(S, pal)
    ra.save_png(ring, os.path.join(outdir, "ring.png"))
    ra.save_png(ra.ring_image(S, pal, lit=0.0), os.path.join(outdir, "ring_dim.png"))
    ra.save_png(ra.ring_image(S, pal, lit=0.0, radius_f=ra.BIG_R), os.path.join(outdir, "ring_big.png"))
    ra.save_png(ra.bloom_image(S, pal, half=True), os.path.join(outdir, "bloom.png"))
    for k, p in enumerate(pieces):
        ra.save_png(p["core"]["img"], os.path.join(outdir, "piece_%d.png" % k))
        ra.save_png(p["glow"]["img"], os.path.join(outdir, "pglow_%d.png" % k))
    white = (1.0, 1.0, 1.0)
    ra.save_png(ra.glow_dot(0.11 * S, 0.0055 * S, 0.02 * S, white, core_white=1.0, glow_amp=0.5),
                os.path.join(outdir, "head.png"))
    ra.save_png(ra.glow_dot(0.05 * S, 0.0035 * S, 0.010 * S, (1.0, 0.97, 0.92), core_white=1.0, glow_amp=0.55),
                os.path.join(outdir, "spark.png"))
    for h, rgb in enumerate(ra.hue_colors(pal)):
        ra.save_png(ra.glow_dot(0.020 * S, 0.0016 * S, 0.0045 * S, rgb, core_white=0.35),
                    os.path.join(outdir, "dot_s_%d.png" % h))
        ra.save_png(ra.glow_dot(0.030 * S, 0.0026 * S, 0.0065 * S, rgb, core_white=0.45),
                    os.path.join(outdir, "dot_m_%d.png" % h))
    for h, rgb in enumerate(ra.hue_colors(pal)):
        th = (h + 0.5) / ra.N_HUES * 2 * np.pi
        ra.save_png(ra.streak(0.035 * S, 0.0040 * S, th, rgb), os.path.join(outdir, "streak_s_%d.png" % h))
        ra.save_png(ra.streak(0.085 * S, 0.0060 * S, th, rgb), os.path.join(outdir, "streak_l_%d.png" % h))
    # The Phosphor field uses a soft edge mask. Keep the text layer clear.
    xx, yy = np.meshgrid(np.linspace(-1, 1, 192), np.linspace(-1, 1, 108))
    edge = np.clip((xx ** 4 + yy ** 4 - 0.36) * 0.32, 0, 0.48)
    vignette = np.zeros((108, 192, 4), np.uint8)
    accent = np.array(hex_rgb(pal["accent"]))
    bg = np.array(hex_rgb(pal["bg"]))
    glow = np.exp(-((xx * 1.1) ** 2 + (yy * 1.4) ** 2)) * 0.030
    vignette[:, :, :3] = np.clip(np.rint((bg * (0.86 - edge[..., None]) +
                                          glow[..., None] * accent) * 255), 0, 255)
    vignette[:, :, 3] = 255
    ra.save_png(vignette, os.path.join(outdir, "console_vignette.png"))
    scan = np.zeros((3, 1, 4), np.uint8)
    scan[2, 0, 3] = 41
    ra.save_png(scan, os.path.join(outdir, "console_scan.png"))

    # Console chrome and real progress arc.
    ra.save_png(ra.glow_dot(0.22 * S, 0, 0.029 * S, hex_rgb(pal["accent"]),
                            core_white=0, glow_amp=0.36),
                os.path.join(outdir, "console_aura.png"))
    for h, rgb in enumerate(ra.hue_colors(pal)):
        ra.save_png(ra.glow_dot(0.014 * S, 0.0016 * S, 0.0035 * S, rgb, core_white=0.45),
                    os.path.join(outdir, "progress_%d.png" % h))
    for name, rgb, alpha in (("console_rule", hex_rgb(pal["muted"]), 80),
                             ("console_edge", hex_rgb(pal["accent"]), 218),
                             ("console_surface", hex_rgb(pal["surface"]), 145)):
        pixel = np.array([[[round(v * 255) for v in rgb] + [alpha]]], dtype=np.uint8)
        ra.save_png(pixel, os.path.join(outdir, name + ".png"))
    for name, tint, alpha in (("track", hex_rgb(pal["muted"]), 68),
                              ("fill", hex_rgb(pal["accent"]), 240)):
        bar = np.zeros((7, 16, 4), np.uint8)
        bar[:, :13, :3] = [round(v * 255) for v in tint]
        bar[:, :13, 3] = alpha
        bar[0, :13, 3] = round(alpha * 0.52)
        bar[-1, :13, 3] = round(alpha * 0.72)
        ra.save_png(bar, os.path.join(outdir, "console_meter_" + name + ".png"))
    ra.save_png(ra.hud_ring(S, pal, 0.135, 96, 0.006, 0.0, 0.55, accent_every=8),
                os.path.join(outdir, "hud_outer.png"))
    ra.save_png(ra.hud_ring(S, pal, 0.078, 180, 0.0035, 0.0, 0.30),
                os.path.join(outdir, "hud_inner.png"))
    try:
        import brandart
        ra.save_png(brandart.keyframe_text(S, pal), os.path.join(outdir, "wordmark.png"))
    except Exception as e:  # no Pango: the keyframe simply has no wordmark
        print("gen_plymouth: no wordmark (%s)" % e, file=sys.stderr)
    cap, _pad = ra.capsule(0.30 * S, 0.046 * S, pal)
    ra.save_png(cap, os.path.join(outdir, "capsule.png"))

    # ------------------------------------------------------------------ script header
    d = deck["dropin"]
    rotation = d["rotation"]
    fixed = ""
    choice = act or d["plymouth"]
    if choice in ALL_ACTS:
        fixed = choice
    target = os.path.join(outdir, "boot-metrics")
    if any(name.startswith("verbose") for name in ([fixed] if fixed else rotation)):
        shutil.copyfile(os.path.join(HERE, "boot-metrics"), target)
        os.chmod(target, 0o755)
    elif os.path.isfile(target):
        os.unlink(target)
    hdr = ["# --- generated by gen_plymouth.py (deck %s, %dx%d) ---" % (deck["name"], W, H)]
    hdr.append("cfg.ref_S = %d;" % S)
    hdr.append("cfg.ring_r = %.6f;" % ra.RING_R)
    hdr.append("cfg.big_r = %.6f;" % ra.BIG_R)
    hdr.append("cfg.key_bloom = %.3f;" % ra.KEY_BLOOM)
    hdr.append("cfg.n_pieces = %d;" % ra.N_PIECES)
    hdr.append("cfg.n_hues = %d;" % ra.N_HUES)
    font_name, font_file = boot_font(deck["font_family"])
    hdr.append("cfg.font = %s;" % scr_str(font_name))
    mono_name, mono_file = boot_font(deck["mono_family"], mono=True)
    hdr.append("cfg.mono = %s;" % scr_str(mono_name))
    # Plymouth indexes raw bytes. The second bytes of these 64 valid UTF-8
    # characters enumerate the continuation range, which the script uses to wrap.
    hdr.append("cfg.utf8_pairs = %s;" % scr_str("".join(chr(0x400 + i) for i in range(64))))
    title = deck.get("title") or str(deck["name"]).replace("-", " ").title()
    label = " ".join(title.split())[:40]
    hdr.append("cfg.deck_label = %s;" % scr_str(label))
    hdr.append("cfg.console_crt = %d;" % (deck["name"] in ("hackerman", "root-access")))  # root-access: its id before the rename
    for key in ("bg", "fg", "muted", "accent", "accent2", "good", "warn", "bad"):
        r, gg, b = hex_rgb(pal[key])
        hdr.append("cfg.%s_r = %.4f; cfg.%s_g = %.4f; cfg.%s_b = %.4f;" % (key, r, key, gg, key, b))
    for i, a in enumerate(rotation):
        hdr.append("cfg.rotation[%d] = %s;" % (i, scr_str(a)))
    hdr.append("cfg.n_rotation = %d;" % len(rotation))
    hdr.append("cfg.fixed_act = %s;" % scr_str(fixed))
    for h, rgb in enumerate(ra.hue_colors(pal)):
        hdr.append("cfg.hue_r[%d] = %.3f; cfg.hue_g[%d] = %.3f; cfg.hue_b[%d] = %.3f;" % (h, rgb[0], h, rgb[1], h, rgb[2]))
    for k, v in TEXTS.items():
        hdr.append("cfg.%s = %s;" % (k, scr_str(v)))
    for k, p in enumerate(pieces):
        hdr.append("piece_ox[%d] = %d; piece_oy[%d] = %d; pglow_ox[%d] = %d; pglow_oy[%d] = %d;" % (
            k, p["core"]["ox"], k, p["core"]["oy"], k, p["glow"]["ox"], k, p["glow"]["oy"]))
    with open(os.path.join(HERE, "hyprbro.script.in")) as f:
        body = f.read()
    with open(os.path.join(outdir, "hyprbro.script"), "w") as f:
        f.write(body.replace("#@HEADER@", "\n".join(hdr)))

    with open(os.path.join(outdir, "hyprbro.plymouth"), "w") as f:
        f.write("[Plymouth Theme]\nName=HyprBro\nDescription=HyprBro Drop In: the ring draws itself, one of %d acts plays, "
                "and it hands the ring to the greeter.\nModuleName=script\n\n[script]\nImageDir=%s\nScriptFile=%s/hyprbro.script\n"
                "Font=%s 12\nMonospaceFont=%s 12\n" % (len(rotation), install_dir, install_dir, font_name, mono_name))
    meta = {"deck": deck["name"], "size": [W, H], "rotation": rotation, "fixed_act": fixed,
            "mono_font": [mono_name, mono_file, os.path.getsize(mono_file) if mono_file else None],
            "boot_font": [font_name, font_file, os.path.getsize(font_file) if font_file else None],
            "geometry": {k: float(v) for k, v in g.items()}}
    with open(os.path.join(outdir, "dropin-theme.json"), "w") as f:
        json.dump(meta, f, indent=1)
    total = sum(os.path.getsize(os.path.join(outdir, x)) for x in os.listdir(outdir))
    return total


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("outdir")
    ap.add_argument("--deck")
    ap.add_argument("--size")
    ap.add_argument("--install-dir")
    ap.add_argument("--act")
    a = ap.parse_args()
    deck = load_deck(a.deck)
    size = tuple(int(v) for v in a.size.split("x")) if a.size else panel_size()
    install_dir = a.install_dir or os.path.abspath(a.outdir)
    total = build(a.outdir, deck, size, install_dir, a.act)
    print("%s: %d bytes, rotation=%s" % (a.outdir, total, ",".join(deck["dropin"]["rotation"])))


if __name__ == "__main__":
    np.seterr(all="ignore")
    main()
