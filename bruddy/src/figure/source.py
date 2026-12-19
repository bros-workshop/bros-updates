"""Assemble the shared GLSL without loading the desktop worker or Cairo."""
from pathlib import Path


def shader():
    root = Path(__file__).parent
    source = (root / "bro.frag").read_bytes()
    for name in ("sky", "torso", "motion", "props"):
        part = (root / (name + ".glsl")).read_bytes()
        if name == "props":
            part += (root / "bag.glsl").read_bytes()
        source = source.replace(b"// " + name.upper().encode(), part)
    for name in ("materials", "inferno", "disco", "eclipse", "tracking", "audio"):
        part = (root / "heads" / (name + ".glsl")).read_bytes()
        source = source.replace(b"// " + name.upper().encode(), part)
    return source
