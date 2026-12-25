#!/usr/bin/env python3
"""Validate a built HyprBro-Rainbow theme through the real loaders, without any compositor:
libXcursor (what X11 apps use, with the files cursors/x11.py writes) and libhyprcursor (what Hyprland uses).

  check_cursors.py ICONS_DIR THEME [--frames N] [--stance regular|goofy]

ICONS_DIR is the icons directory that contains THEME (use a throwaway HOME). Exit 0 = all good.
"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import argparse
import ctypes as C
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, "..", "cursors"), os.path.join(HERE, "..", "lib")]


class XcursorImage(C.Structure):
    _fields_ = [("version", C.c_uint32), ("size", C.c_uint32), ("width", C.c_uint32), ("height", C.c_uint32),
                ("xhot", C.c_uint32), ("yhot", C.c_uint32), ("delay", C.c_uint32), ("pixels", C.c_void_p)]


class XcursorImages(C.Structure):
    _fields_ = [("nimage", C.c_int), ("images", C.POINTER(C.POINTER(XcursorImage))), ("name", C.c_char_p)]


class HCImage(C.Structure):
    _fields_ = [("surface", C.c_void_p), ("size", C.c_int), ("delay", C.c_int), ("hotspotX", C.c_int),
                ("hotspotY", C.c_int)]


class HCStyle(C.Structure):
    _fields_ = [("size", C.c_uint)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("icons_dir")
    ap.add_argument("theme")
    ap.add_argument("--frames", type=int, default=None)
    ap.add_argument("--stance", default="regular")
    ap.add_argument("--lean", type=float, default=None)
    ap.add_argument("--style", default="sharp", choices=["sharp", "soft"])
    ap.add_argument("--delay", type=int, default=None, help="expected frame delay in ms (border-locked)")
    a = ap.parse_args()

    icons = os.path.abspath(a.icons_dir)
    home = os.path.dirname(os.path.dirname(os.path.dirname(icons)))  # .../HOME/.local/share/icons
    x_files = tempfile.TemporaryDirectory()
    os.environ["XCURSOR_PATH"] = x_files.name + ":/usr/share/icons"
    os.environ["HOME"] = home
    os.environ["XDG_DATA_HOME"] = os.path.join(home, ".local", "share")

    import shapes as S
    import build
    import naming
    import x11

    have = naming.read_record(os.path.join(icons, a.theme))
    os.mkdir(os.path.join(x_files.name, a.theme))
    x11.write(os.path.join(icons, a.theme), os.path.join(x_files.name, a.theme, "cursors"))
    lean = a.lean if a.lean is not None else S.DEFAULT_LEAN
    shapes = S.make_set(a.style, lean, a.stance == "goofy")
    if a.theme.endswith("-Hand"):
        S.by_name(shapes)["default"].hotspot = (18.5, 8.5) if a.style == "soft" else (18.1, 11.0)

    def check_index(size, x, y):
        # Check the actual loader pixel against the filled silhouette, including
        # the dark outline at the corner of the cap, but excluding glow.
        grab = S.by_name(shapes)["grab"]
        col = size - 1 - x if grab.flipped else x
        if not 0 <= col < size or not 0 <= y < size:
            fails.append(f"{a.theme} @{size}: ({x},{y}) outside cursor")
            return
        if a.theme.startswith("HyprBro-Phosphor-"):
            import render_looks
            step = render_looks.pixel_step(size)
            _, outline, _ = build.shape_masks(grab, size // step, ss=1)
            coverage = outline[y // step, col // step]
        else:
            _, outline, ss = build.shape_masks(grab, size)
            coverage = outline[y * ss:(y + 1) * ss, col * ss:(col + 1) * ss].mean()
        # The index spans roughly x=16..25 in both drawings. Its cap ends
        # at the base of the chamfer or the center of the rounded end.
        cap_bottom = 11.5 if grab.style == "soft" else 13
        if not 16 <= (col + 0.5) * S.U / size <= 25 or y * S.U / size > cap_bottom or coverage < 0.5:
            fails.append(f"{a.theme} @{size}: ({x},{y}) misses the visible index fingertip")

    names = {}
    for sh in shapes:
        names[sh.name] = sh
        for al in sh.aliases:
            names.setdefault(al, sh)
    fails = []

    # ---------------- XCursor through libXcursor
    X = C.CDLL("libXcursor.so.1")
    X.XcursorLibraryLoadImages.restype = C.POINTER(XcursorImages)
    X.XcursorLibraryLoadImages.argtypes = [C.c_char_p, C.c_char_p, C.c_int]
    X.XcursorImagesDestroy.argtypes = [C.POINTER(XcursorImages)]
    checked = 0
    for name, sh in sorted(names.items()):
        # an app that asks for a size between gets the nearest one
        for want, nominal in [(s, s) for s in {*have["moving"], *have["first"]} if s <= 2 * have["size"]] + \
                [(have["size"] + 1, have["size"])]:
            p = X.XcursorLibraryLoadImages(name.encode(), a.theme.encode(), want)
            if not p:
                fails.append("xcursor: %s @%d not found" % (name, want))
                continue
            imgs = p.contents
            im0 = imgs.images[0].contents
            if im0.width != nominal:
                fails.append("xcursor: %s @%d picked %dpx, want %d" % (name, want, im0.width, nominal))
            hx, hy = build.hotspot_px(sh, nominal)
            if (im0.xhot, im0.yhot) != (hx, hy):
                fails.append("xcursor: %s @%d hotspot %s want %s" % (name, want, (im0.xhot, im0.yhot), (hx, hy)))
            if name == "default" and a.theme.endswith("-Hand"):
                check_index(nominal, im0.xhot, im0.yhot)
            if a.delay is not None and imgs.nimage > 1 and im0.delay != a.delay:
                fails.append("xcursor: %s @%d delay %d want %d" % (name, want, im0.delay, a.delay))
            if a.frames and nominal == have["size"] and imgs.nimage != a.frames:
                fails.append("xcursor: %s @%d has %d frames, want %d" % (name, want, imgs.nimage, a.frames))
            X.XcursorImagesDestroy(p)
            checked += 1
    # Qt in an X11 window takes "Inherits=a,b" for one theme called "a:b"
    if "\nInherits=%s\n" % build.naming.X11_THEME not in open(os.path.join(icons, a.theme, "index.theme")).read():
        fails.append("index.theme: Inherits has to be %s alone" % build.naming.X11_THEME)
    # names Adwaita has that we do not ship (would fall back through Inherits=Adwaita)
    adw = "/usr/share/icons/Adwaita/cursors"
    missing = sorted(n for n in (os.listdir(adw) if os.path.isdir(adw) else []) if n not in names)
    print("xcursor: %d lookups, %d failures; Adwaita names we do not ship: %s" % (
        checked, len([f for f in fails if f.startswith("xcursor")]), missing or "none"))

    # ---------------- hyprcursor through libhyprcursor
    H = C.CDLL("libhyprcursor.so.0")
    H.hyprcursor_manager_create.restype = C.c_void_p
    H.hyprcursor_manager_create.argtypes = [C.c_char_p]
    H.hyprcursor_manager_valid.argtypes = [C.c_void_p]
    H.hyprcursor_load_theme_style.argtypes = [C.c_void_p, HCStyle]
    H.hyprcursor_get_cursor_image_data.restype = C.POINTER(C.POINTER(HCImage))
    H.hyprcursor_get_cursor_image_data.argtypes = [C.c_void_p, C.c_char_p, HCStyle, C.POINTER(C.c_int)]
    H.hyprcursor_cursor_image_data_free.argtypes = [C.POINTER(C.POINTER(HCImage)), C.c_int]
    H.hyprcursor_manager_free.argtypes = [C.c_void_p]
    m = H.hyprcursor_manager_create(a.theme.encode())
    hc_checked = 0
    if not m or not H.hyprcursor_manager_valid(m):
        fails.append("hyprcursor: manager for %s not valid" % a.theme)
    else:
        for size in have["moving"] + have["first"]:
            st = HCStyle(size)
            if not H.hyprcursor_load_theme_style(m, st):
                fails.append("hyprcursor: load style %d failed" % size)
                continue
            for name, sh in sorted(names.items()):
                n = C.c_int(0)
                arr = H.hyprcursor_get_cursor_image_data(m, name.encode(), st, C.byref(n))
                if not arr or n.value == 0:
                    fails.append("hyprcursor: %s @%d no images" % (name, size))
                    continue
                im = arr[0].contents
                if name == "default" and a.theme.endswith("-Hand"):
                    check_index(size, im.hotspotX, im.hotspotY)
                if a.delay is not None and n.value > 1 and im.delay != a.delay:
                    fails.append("hyprcursor: %s @%d delay %d want %d" % (name, size, im.delay, a.delay))
                if a.frames and size in have["moving"] and n.value != a.frames:
                    fails.append("hyprcursor: %s @%d %d frames want %d" % (name, size, n.value, a.frames))
                if im.size != size:
                    fails.append("hyprcursor: %s @%d image size %d" % (name, size, im.size))
                x = sh.hotspot[0] if not sh.flipped else S.U - 1 - sh.hotspot[0]
                ex = (round(x / S.U * size), round(sh.hotspot[1] / S.U * size))
                if abs(im.hotspotX - ex[0]) > 1 or abs(im.hotspotY - ex[1]) > 1:
                    fails.append("hyprcursor: %s @%d hotspot %s want ~%s" % (name, size, (im.hotspotX, im.hotspotY), ex))
                H.hyprcursor_cursor_image_data_free(arr, n.value)
                hc_checked += 1
        H.hyprcursor_manager_free(m)
    print("hyprcursor: %d lookups, %d failures" % (hc_checked, len([f for f in fails if f.startswith("hyprcursor")])))
    for f in fails[:40]:
        print("FAIL", f)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
