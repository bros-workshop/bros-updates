"""Copy only the bar strip. Qoopa owns every rectangle, including the cuts inside a rack."""
import base64
import io
import json
import math
import re
import subprocess

import shelfbar as bar


def members(widgets, side=None):
    for widget in widgets:
        lane = widget.get("lane", side)
        if "members" in widget:
            yield from members(widget["members"], lane)
        else:
            yield lane, widget


def rectangles(strip, widgets, lanes):
    """Match config ids and rack source indices, including empty and hidden occurrences."""
    remaining = {lane: list(row) for lane, row in lanes.items()}
    result = {}
    for lane, widget in members(strip["widgets"]):
        name = widget["name"]
        config = widgets.get(name, {})
        if "meters" in config:
            entries = bar.write_down([[name], [], []], widgets, False, "")["left"]
            pieces = [bar.split(entry)[0] for entry in entries]
            boxes = {part["index"]: part for part in widget.get("parts", [])}
            # Two row meters can be drawn in one column. Do not assign that column to either meter.
            if set(boxes) != set(range(len(pieces))):
                boxes = {}
        else:
            key = re.sub(r"^(ts_clock|ts_spaces)_.*", r"\1", name)
            pieces = [bar.OF.get(key, key)]
            boxes = {}
        for index, piece in enumerate(pieces):
            part = next((p for p in remaining.get(lane, []) if p["piece"] == piece), None)
            if not part:
                continue
            remaining[lane].remove(part)
            box = boxes.get(index)
            if not box and (len(pieces) == 1 or widget["state"] != "shown"):
                box = widget
            if box:
                # Empty workspace providers can return a one-pixel placeholder.
                if box["state"] == "shown" and box["width"] < 2 and box["height"] < 2:
                    box = dict(box, state="empty")
                result[piece + str(part["number"])] = box
    return result


def cuts(image, strip, boxes):
    from PIL import Image, ImageChops
    sx, sy = image.width / strip["width"], image.height / strip["height"]
    images = {}
    for key, box in boxes.items():
        if box["state"] != "shown":
            continue
        x, y = box["x"] - strip["x"], box["y"] - strip["y"]
        w, h = box["width"], box["height"]
        if w <= 0 or h <= 0 or x < 0 or y < 0 or x+w > strip["width"] or y+h > strip["height"]:
            continue
        rect = round(x*sx), round(y*sy), round((x+w)*sx), round((y+h)*sy)
        if rect[0] >= rect[2] or rect[1] >= rect[3]:
            continue
        piece = image.crop(rect)
        # A sleeping piece keeps its room on the bar. Cut only what it draws.
        blank = Image.new(piece.mode, piece.size, piece.getpixel((0, piece.height // 2)))
        ink = ImageChops.difference(piece, blank).convert("L").point(lambda v: 255 if v > 14 else 0).getbbox()
        # Keep the hit target in bar units. The picture needs the outer pixels
        # of the antialiased edge, even where a fractional scale splits a pixel.
        left, right = math.floor(x*sx), math.ceil((x+w)*sx)
        if ink and ink[0] > piece.width / 4:
            left = rect[0] + ink[0]
            w = (piece.width - ink[0]) / sx
        piece = image.crop((max(0, left - 1), max(0, math.floor(y*sy) - 1),
                            min(image.width, right + 1),
                            min(image.height, math.ceil((y + h)*sy) + 1)))
        data = io.BytesIO()
        piece.save(data, "PNG", compress_level=2)
        images[key] = dict(width=w, image="data:image/png;base64," + base64.b64encode(data.getvalue()).decode())
    return images


def take(screen, ask, notify, widgets, lanes):
    # Older shells, a missing screen, or a failed capture leave the stock samples in place.
    reply = {"cuts": {}, "states": {}}
    try:
        bars = json.loads(ask("bar-pieces"))["bars"]
        strip = next((b for b in bars if b["screen"] == screen["name"] and b["name"] == "default"), None)
        if not strip or strip.get("state", "shown") != "shown":
            return reply
        x, y, w, h = (strip[k] for k in ("x", "y", "width", "height"))
        if not (0 <= x and 0 <= y and 200 <= w <= 16384 and 1 <= h <= 96
                and x+w <= screen["width"] and y+h <= screen["height"] and all(math.isfinite(n) for n in (x, y, w, h))):
            return reply
        boxes = rectangles(strip, widgets, lanes)
        reply["states"] = {k: "short" if b.get("short") else b["state"] for k, b in boxes.items()}
        if not any(b["state"] == "shown" for b in boxes.values()):
            return reply
        from PIL import Image
        notify()
        rect = f"{int(screen['x'] + x)},{int(screen['y'] + y)} {int(w)}x{int(h)}"
        capture = subprocess.run(["grim", "-t", "ppm", "-g", rect, "-"], stdout=subprocess.PIPE,
                                 stderr=subprocess.DEVNULL, timeout=1, check=True)
        image = Image.open(io.BytesIO(capture.stdout))
        reply["cuts"] = cuts(image, strip, boxes)
        # Let light bars keep their own surface behind the cuts. Sample the clear margin before the first widget.
        margin = min(widget["x"] - x for widget in strip["widgets"] if widget["state"] == "shown")
        if 1 < margin <= w:
            rgb = image.getpixel((int(margin * image.width / w / 2), image.height // 2))
            reply["surface"] = "#%02x%02x%02x" % rgb
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError, AttributeError, ImportError):
        pass
    return reply
