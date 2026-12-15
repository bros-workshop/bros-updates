#!/usr/bin/env python3
"""Validate a built HyprBro-Rainbow theme through the real loaders, without any compositor:
libXcursor (what GTK/Qt/X11/XWayland apps use) and libhyprcursor (what Hyprland uses).

  check_cursors.py ICONS_DIR THEME [--frames N] [--stance regular|goofy]

ICONS_DIR is the icons directory that contains THEME (use a throwaway HOME). Exit 0 = all good.
"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import argparse
import ctypes as C
import os
import sys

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
    os.environ["XCURSOR_PATH"] = icons + ":/usr/share/icons"
    os.environ["HOME"] = home
    os.environ["XDG_DATA_HOME"] = os.path.join(home, ".local", "share")

    import shapes as S
    import build

    lean = a.lean if a.lean is not None else S.DEFAULT_LEAN
    shapes = S.make_set(a.style, lean, a.stance == "goofy")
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
        # XCursor carries 24/32/48/64/96 (72 -> 64, 128 -> 96 by nearest size); hyprcursor below has the full ladder
        for want, nominal in ((24, 24), (32, 32), (48, 48), (49, 48), (64, 64), (72, 64), (96, 96), (128, 96)):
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
            if a.delay is not None and imgs.nimage > 1 and im0.delay != a.delay:
                fails.append("xcursor: %s @%d delay %d want %d" % (name, want, im0.delay, a.delay))
            if a.frames and imgs.nimage != a.frames:
                fails.append("xcursor: %s @%d has %d frames, want %d" % (name, want, imgs.nimage, a.frames))
            X.XcursorImagesDestroy(p)
            checked += 1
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
        for size in build.SIZES:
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
                if a.delay is not None and n.value > 1 and im.delay != a.delay:
                    fails.append("hyprcursor: %s @%d delay %d want %d" % (name, size, im.delay, a.delay))
                if a.frames and n.value != a.frames:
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
