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
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))

import numpy as np  # noqa: E402

import ringart as ra  # noqa: E402
from dropin_common import ALL_ACTS, hex_rgb, load_deck, panel_size  # noqa: E402

TEXTS = {
    "txt_shutdown": "peace out, BrOS.",
    "txt_reboot": "see you in a minute, BrOS.",
    "txt_updates": "installing updates. hang tight, BrOS.",
    "txt_firmware": "updating firmware. don't power off, BrOS.",
    "txt_unlock": "unlock it, BrOS.",
    "handover_msg": "hyprbro:handover",
}


# The "Send Log" act's lines: (status tag, message). Decorative on purpose: no FAILED/ERROR wording, and the
# script never colors a tag red. A few real-looking unit lines keep it plausible.
SEND_LOG = [
    ("OK", "Welcome to BrOS!"),
    ("SENT", "Started Kernel Module Stoke Service (modprobe@rad.service)."),
    ("OK", "Reached target Local File Systems."),
    ("STOKED", "Mounted /home (the crib)."),
    ("SENT", "Started systemd-udevd.service - Rule-based Manager for Device Events."),
    ("DIALED", "Started Network Manager (wifi locked in)."),
    ("CLEAN", "Finished Remount Root and Kernel File Systems."),
    ("RAD", "Waxing the longboard (deck: golden era)..."),
    ("OK", "Reached target Sound Card."),
    ("SENT", "Started PipeWire Multimedia Service (bass boosted)."),
    ("STOKED", "Started Kickflip Cube Engine."),
    ("DIALED", "Started Power Profiles Daemon (full send armed)."),
    ("LOCKED", "Started Bouncer (velvet rope check)."),
    ("OK", "Activated swap /dev/zram0."),
    ("RAD", "Polishing rainbow borders (7 stops)."),
    ("SENT", "Started Bluetooth service (pairing vibes)."),
    ("CLEAN", "Checking tire pressure on /dev/nvme0n1p2... 32 psi."),
    ("STOKED", "Started Drip Daemon (burn-on-close: inferno)."),
    ("OK", "Reached target Network is Online."),
    ("DIALED", "Calibrating glow range to 14 px."),
    ("SENT", "Started User Login Management."),
    ("RAD", "Spawning plasma under the cursor (2 W budget)."),
    ("OK", "Started Accounts Service."),
    ("LOCKED", "Stashing your snacks in /var/cache/snacks."),
    ("STOKED", "Started Top Shelf (meters warming up)."),
    ("CLEAN", "Finished Load/Save OS Random Seed."),
    ("SENT", "Started Spotter (rig: dialed in)."),
    ("DIALED", "Tuning wobble springs (k = 0.42)."),
    ("OK", "Reached target Multi-User System."),
    ("RAD", "Charging the ring (100% stoke)."),
    ("SENT", "Started Fit (icons, fonts, cursor drip)."),
    ("STOKED", "Reached target BrOS Graphical Interface."),
    ("SENT", "Starting the HyprBro desktop..."),
    ("STOKED", "dropping in, BrOS."),
]


BOOT_FONT_MAX = 1_500_000   # bytes; the font file is copied into every initramfs image


def boot_font(family):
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
    for name in [family, "Noto Sans", "DejaVu Sans", "Cantarell", "Liberation Sans", "Sans"]:
        f = resolve(name)
        if f and os.path.getsize(f) <= BOOT_FONT_MAX and not f.endswith((".ttc", ".otc")):
            return name, f
    return "Sans", resolve("Sans")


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
    # verbose act ("Send Log"): LED segments, color sweeps, scanline tile, block cursor
    lh = max(14, int(0.0235 * S))
    for h, rgb in enumerate(ra.hue_colors(pal)):
        ra.save_png(ra.segment(0.0072 * S, 0.0135 * S, rgb), os.path.join(outdir, "seg_%d.png" % h))
        ra.save_png(ra.sweep(0.20 * S, lh, rgb), os.path.join(outdir, "sweep_%d.png" % h))
    ra.save_png(ra.segment(0.0072 * S, 0.0135 * S, hex_rgb(pal["muted"]), alpha=0.22, glow=0.0),
                os.path.join(outdir, "seg_off.png"))
    scan = np.zeros((3, 1, 4), np.uint8)
    scan[2, 0, 3] = 60
    ra.save_png(scan, os.path.join(outdir, "scan.png"))
    cur = np.zeros((max(4, int(0.017 * S)), max(2, int(0.0068 * S)), 4), np.uint8)
    cur[...] = [int(v * 255) for v in hex_rgb(pal["fg"])] + [235]
    ra.save_png(cur, os.path.join(outdir, "cursor.png"))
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
    choice = act or d.get("plymouth", "shuffle")
    if choice in ALL_ACTS:
        fixed = choice
    hdr = ["# --- generated by gen_plymouth.py (deck %s, %dx%d) ---" % (deck["name"], W, H)]
    hdr.append("cfg.ref_S = %d;" % S)
    hdr.append("cfg.ring_r = %.6f;" % ra.RING_R)
    hdr.append("cfg.big_r = %.6f;" % ra.BIG_R)
    hdr.append("cfg.key_bloom = %.3f;" % ra.KEY_BLOOM)
    hdr.append("cfg.n_pieces = %d;" % ra.N_PIECES)
    hdr.append("cfg.n_hues = %d;" % ra.N_HUES)
    font_name, font_file = boot_font(deck["font_family"])
    hdr.append("cfg.font = %s;" % scr_str(font_name))
    for key in ("bg", "fg", "muted", "accent", "warn"):
        r, gg, b = hex_rgb(pal[key])
        hdr.append("cfg.%s_r = %.4f; cfg.%s_g = %.4f; cfg.%s_b = %.4f;" % (key, r, key, gg, key, b))
    for i, a in enumerate(rotation):
        hdr.append("cfg.rotation[%d] = %s;" % (i, scr_str(a)))
    hdr.append("cfg.n_rotation = %d;" % len(rotation))
    hdr.append("cfg.fixed_act = %s;" % scr_str(fixed))
    for h, rgb in enumerate(ra.hue_colors(pal)):
        hdr.append("cfg.hue_r[%d] = %.3f; cfg.hue_g[%d] = %.3f; cfg.hue_b[%d] = %.3f;" % (h, rgb[0], h, rgb[1], h, rgb[2]))
    for i, (tag, msg) in enumerate(SEND_LOG):
        hdr.append("cfg.vb_tag[%d] = %s; cfg.vb_msg[%d] = %s;" % (i, scr_str(tag), i, scr_str(msg)))
    hdr.append("cfg.vb_n = %d;" % len(SEND_LOG))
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
                "Font=%s 12\nMonospaceFont=monospace 12\n" % (len(rotation), install_dir, install_dir, font_name))
    meta = {"deck": deck["name"], "size": [W, H], "rotation": rotation, "fixed_act": fixed,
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
