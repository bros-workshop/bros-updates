#!/usr/bin/env python3
"""What Studio's Boot page draws with (customize/*Stage.qml): the boot screens' own parts, made for the Deck in use as
`bro boot apply` makes them. They are kept in the cache until the Deck's colors or the maker change.

usage: studio_stage.py splash     prints {"dir", "sizes": {PICTURE: [W, H]}, "rotation"}, then {"lines": [[SECONDS, WHAT, TEXT]]}
       studio_stage.py entrance   prints {"bg", "fg", "rainbow", "wordmark", "wordmark_ref"}
       studio_stage.py signin     prints {"dir", "config"}: the sign-in screen's theme
       studio_stage.py menu       reads {"style", "branding", "wallpaper", "wordmark"} lines, prints {"image"} for each
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

LIB = Path(__file__).resolve().parent
COMP = LIB.parent
sys.path[:0] = [str(LIB), str(COMP / "plymouth"), str(COMP / "greeter"), str(COMP / "limine")]

from dropin_common import load_deck  # noqa: E402

SIZE = (1280, 720)
# The menu's letters grow in whole steps, so it is drawn for a usual screen.
MENU = (1920, 1080)


def cache() -> Path:
    home = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "hyprbro/boot-stage"
    home.mkdir(parents=True, exist_ok=True)
    return home


def made(kind: str, key, make) -> Path:
    """The directory `make` filled for this key. The one it replaces goes."""
    home = cache()
    where = home / (kind + "-" + hashlib.sha256(json.dumps(key, sort_keys=True).encode()).hexdigest()[:16])
    if not where.is_dir():
        with tempfile.TemporaryDirectory(dir=home) as fresh:
            make(Path(fresh) / "new")
            for old in home.glob(kind + "-*"):
                shutil.rmtree(old, ignore_errors=True)
            (Path(fresh) / "new").rename(where)
    return where


def png_size(path: Path) -> list:
    with path.open("rb") as f:
        head = f.read(24)
    return [int.from_bytes(head[at:at + 4], "big") for at in (16, 20)]


def boot_lines() -> list:
    """What a start says: the units of a usual one, and this computer's own readings."""
    said = re.findall(r"'([\d.]+):(status|root-mounted|progress)(?::([^']*))?'", (COMP / "tools/plyshot/boot-status.sh").read_text())
    lines = [[float(at), what, text] for at, what, text in said if "sys-devices" not in text]
    at = iter((1.8, 3.4, 5.0, 6.6))
    for row in subprocess.run(["bash", str(COMP / "plymouth/boot-metrics"), "--preview"], capture_output=True, text=True,
                              timeout=20).stdout.splitlines():
        when = 1.8 if row.startswith("hyprbro:gpu ") else next(at, None)
        if when:
            lines.append([when, "status", row])
    return sorted(lines, key=lambda line: line[0])


def about(deck, *parts) -> list:
    """What a cached picture depends on: the Deck, and the files that draw it."""
    return [{k: deck.get(k) for k in ("name", "title", "palette", "mono_family", "font_family")},
            *(hashlib.sha256(part.read_bytes()).hexdigest() for part in (*parts, LIB / "ringart.py", LIB / "brandart.py"))]


def splash() -> dict:
    deck = load_deck()

    def make(where):
        import gen_plymouth
        gen_plymouth.build(str(where), deck, SIZE, str(where), "shuffle")
    where = made("splash", about(deck, COMP / "plymouth/gen_plymouth.py", COMP / "plymouth/hyprbro.script.in"), make)
    return {"dir": str(where), "sizes": {p.name: png_size(p) for p in where.glob("*.png")}, "rotation": deck["dropin"]["rotation"]}


def entrance() -> dict:
    deck = load_deck()

    def make(where):
        import brandart
        import numpy as np
        from PIL import Image
        where.mkdir()
        Image.fromarray(brandart.keyframe_text(1080, deck["palette"])[..., 3].astype(np.uint8), "L").save(where / "wordmark.png")
    where = made("entrance", about(deck), make)
    return {**{k: deck["palette"][k] for k in ("bg", "fg", "rainbow")}, "wordmark": str(where / "wordmark.png"),
            "wordmark_ref": 1080}


def signin() -> dict:
    deck = load_deck()
    root = COMP.parent
    lock = next((b for b in (Path(os.environ.get("HYPRBRO_LIB") or Path.home() / ".local/lib/hyprbro") / "bouncer/bouncer",
                             root / "bouncer/build/bouncer") if os.access(b, os.X_OK)), None)

    def make(where):
        import gen_greeter
        where.mkdir()
        kit = where.parent / "kit"
        # The lock screen lends its scene, as it does for the real one.
        if lock:
            subprocess.run([lock, "greeter-kit", "--out", kit, "--size", "%dx%d" % SIZE], stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=30)
        gen_greeter.build(str(where), deck, SIZE, kit_dir=str(kit) if kit.is_dir() else None)
    parts = [COMP / "greeter" / name for name in ("gen_greeter.py", "kit.py", "theme/Main.qml", "theme/Glass.qml", "theme/HexButton.qml")]
    look = [deck.get("motif"), deck.get("wallpaper"), lock.stat().st_mtime_ns if lock else 0]
    where = made("signin", about(deck, *parts) + look, make)
    lines = (where / "theme.conf").read_text().splitlines()[1:]
    return {"dir": str(where), "config": {k: v.strip('"') for k, v in (line.split("=", 1) for line in lines)}}


def menu(deck, font, ask):
    """The boot menu as Limine draws it, with the settings asked about."""
    import gen_limine
    import limlayout
    import limscene
    import numpy as np
    from dropin_common import hex_rgb
    from PIL import Image
    neon, limine = ask["style"] == "neon", deck["dropin"]["limine"]
    limine.update({k: ask[k] for k in ("branding", "wallpaper", "wordmark")})
    says = dict(row.split(": ", 1) for row in gen_limine.block(deck, MENU, "", style=ask["style"]).splitlines() if ": " in row)

    def color(value):
        return tuple(round(c * 255) for c in hex_rgb(value[-6:]))
    back = color(says["term_background"])
    margin = int(says["term_margin"])
    grid = gen_limine.menu_grid(*MENU) if neon else limlayout.Grid(*MENU, sx=2, sy=2, margin=margin)
    if not ask["wallpaper"]:
        canvas = np.full((MENU[1], MENU[0], 3), back, np.uint8)
    elif neon:
        # Only the nameplate follows the title.
        def scene(where):
            where.mkdir()
            regions = limlayout.layout(grid, limlayout.example_tree(), selected=1, branding="BrOS")[1]
            regions.pop("branding")
            Image.fromarray(limscene.dither(limscene.compose(grid, deck["palette"], regions)[0])).save(where / "scene.png")
        parts = [COMP / "limine" / name for name in ("gen_limine.py", "limscene.py", "limlayout.py")]
        canvas = np.asarray(Image.open(made("scene", about(deck, *parts), scene) / "scene.png")) / 255
        limscene.nameplate(canvas, grid, deck["palette"], limlayout.layout(grid, limlayout.example_tree(), selected=1,
                                                                           branding=says["interface_branding"])[1], font)
        canvas = (np.clip(canvas, 0, 1) * 255).round().astype(np.uint8)
    else:
        canvas = limscene.dither(gen_limine.wallpaper(*MENU, deck["palette"], mark=ask["wordmark"]))
        # The text's own background thins out over the margin.
        past = [np.maximum(np.maximum(margin - at, at - (size - margin)), 0) for size in MENU for at in [np.arange(size)]]
        thin = np.clip(1 - np.hypot(past[0][None], past[1][:, None]) / int(says["term_margin_gradient"]), 0, 1)
        thin = (thin * (1 - int(says["term_background"][:2], 16) / 255))[..., None]
        canvas = (canvas * (1 - thin) + np.array(back) * thin).round().astype(np.uint8)
    wait = limine.get("timeout") or 0
    texts, _ = limlayout.layout(grid, limlayout.example_tree(), selected=1, branding=says["interface_branding"],
                                timeout_running=wait > 0, timeout_text=str(wait))
    return Image.fromarray(limlayout.render(canvas, grid, texts, font, {
        "default": color(says["term_foreground"]), "branding": color(says["interface_branding_colour"]),
        "help": color(says["interface_help_colour"]), "help_bright": color(says["interface_help_colour_bright"]),
        "ansi6": color(says["term_palette"].split(";")[6])}))


def menus() -> None:
    import limfont
    deck, font = load_deck(), limfont.build()
    where = cache() / "menu"
    shutil.rmtree(where, ignore_errors=True)
    where.mkdir()
    for line in sys.stdin:
        ask = json.loads(line)
        file = where / (hashlib.sha256(line.encode()).hexdigest()[:16] + ".png")
        if not file.exists():
            menu(deck, font, ask).save(file, compress_level=1)
        print(json.dumps({"image": str(file)}), flush=True)


def main() -> int:
    kind = sys.argv[1] if len(sys.argv) == 2 else ""
    if kind not in ("splash", "entrance", "signin", "menu"):
        print(__doc__, file=sys.stderr)
        return 2
    if kind == "menu":
        menus()
        return 0
    print(json.dumps({"splash": splash, "entrance": entrance, "signin": signin}[kind]()), flush=True)
    if kind == "splash":
        print(json.dumps({"lines": boot_lines()}), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
