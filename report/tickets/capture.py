"""Use Qoopa's capture tools with a private destination and no normal outputs."""
import json
import os
import re
import subprocess
import time

from store import MAX_BYTES, png_header, validate_png


ADDRESS = re.compile(r"0x[0-9a-fA-F]{1,16}")


def desktop_command(*args):
    if os.environ.get("HYPRBRO_NO_LIVE") == "1":
        raise ValueError("Screenshot capture is disabled in this test session.")
    try:
        return subprocess.run(args, check=True, capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        raise ValueError("The screenshot selector could not open. Try a region.") from None


def windows():
    clients = json.loads(desktop_command("hyprctl", "clients", "-j"))
    return [{"address": row["address"], "label": row.get("title") or row.get("class") or "Untitled window"}
            for row in clients if row.get("mapped") and not row.get("hidden")
            and ADDRESS.fullmatch(row.get("address", ""))][:40]


def region_active():
    layers = json.loads(desktop_command("hyprctl", "layers", "-j"))
    return any(layer.get("namespace") == "noctalia-screenshot-region"
               for output in layers.values() for stack in output.get("levels", {}).values() for layer in stack)


def screenshot(kind, directory, address=""):
    if kind not in {"region", "window"}:
        raise ValueError("Unknown screenshot type.")
    if kind == "window":
        if not ADDRESS.fullmatch(address):
            raise ValueError("Choose a window to capture.")
        desktop_command("hyprctl", "dispatch", f'hl.dsp.focus({{ window = "address:{address}" }})')
        active = json.loads(desktop_command("hyprctl", "activewindow", "-j"))
        if active.get("address") != address:
            raise ValueError("That window is no longer available.")
    source = directory / "capture.png"
    source.unlink(missing_ok=True)
    args = ["noctalia", "msg", f"screenshot-{kind}", "--format", "png", "--save-to-file",
            "--no-copy-to-clipboard", "--no-pipe-to-command", "--no-annotate", "--no-show-cursor",
            "--no-remember-last-region", "--no-freeze-screen", "--confirm-region", "--no-append-mode-suffix",
            "--filename-pattern", "capture", "--directory", str(directory)]
    try:
        if desktop_command(*args).lstrip().startswith("error:"):
            raise ValueError("The screenshot selector could not open. Try a region.")
        until = time.monotonic() + (60 if kind == "region" else 6)
        previous = 0
        opened = time.monotonic()
        inactive = 0
        while time.monotonic() < until:
            if source.is_file():
                size = source.stat().st_size
                if size and previous == size:
                    break
                previous = size
            elif kind == "region" and time.monotonic() - opened > .5:
                inactive = 0 if region_active() else inactive + 1
                if inactive >= 5:
                    return None
            time.sleep(0.15)
        else:
            return None
        with source.open("rb") as handle:
            png_header(handle.read(33))
        if source.stat().st_size > 48 * 1024 * 1024:
            raise ValueError("The screenshot is too large. Try a smaller region.")
        output = directory / "normalized.png"
        subprocess.run(
            ["magick", "-limit", "memory", "160MiB", "-limit", "map", "0", "-limit", "disk", "0",
             "PNG:" + str(source), "-strip", "-resize", "1920x1920>", "-colorspace", "sRGB",
             "-background", "black", "-alpha", "remove", "-depth", "8",
             "-define", "png:exclude-chunks=all", "PNG24:" + str(output)],
            check=True, capture_output=True, timeout=12,
        )
        with output.open("rb") as handle:
            image = handle.read(MAX_BYTES + 1)
        if len(image) > MAX_BYTES:
            raise ValueError("The screenshot is too large. Try a smaller region.")
        validate_png(image)
        return image
    except (OSError, subprocess.SubprocessError):
        raise ValueError("The screenshot could not be prepared. Try a smaller region.") from None
    finally:
        source.unlink(missing_ok=True)
        (directory / "normalized.png").unlink(missing_ok=True)
