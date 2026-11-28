"""Render SVG strings with librsvg (in-process, via GObject introspection)."""
import cairo
import gi
import numpy as np

gi.require_version("Rsvg", "2.0")
from gi.repository import Rsvg  # noqa: E402


def svg_surface(svg, size):
    data = svg.encode() if isinstance(svg, str) else svg
    h = Rsvg.Handle.new_from_data(data)
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, size, size)
    cr = cairo.Context(surf)
    vp = Rsvg.Rectangle()
    vp.x, vp.y, vp.width, vp.height = 0, 0, size, size
    h.render_document(cr, vp)
    surf.flush()
    return surf


def svg_to_png(svg, size, path):
    svg_surface(svg, size).write_to_png(path)


def svg_to_pil(svg, size):
    from PIL import Image
    surf = svg_surface(svg, size)
    arr = np.frombuffer(surf.get_data(), np.uint8).reshape(size, surf.get_stride() // 4, 4)[:, :size]
    bgra = arr.astype(np.float32)
    a = bgra[..., 3:4]
    rgb = np.where(a > 0, bgra[..., [2, 1, 0]] * 255.0 / np.maximum(a, 1e-3), 0)
    out = np.dstack([np.clip(rgb, 0, 255), a]).astype(np.uint8)
    return Image.fromarray(out, "RGBA")
