"""Assemble the shared GLSL without loading the desktop worker or Cairo."""
from pathlib import Path


def shader(hat=False):
    """The hat's own code slows the first compile after an update, so only its wearer gets it."""
    root = Path(__file__).parent
    source = (root / "bro.frag").read_bytes()
    for name in ("sky", "torso", "costume", "motion", "props"):
        part = (root / (name + ".glsl")).read_bytes()
        if name == "props":
            part = part.replace(b"// MAGIC", (root / "magic.glsl").read_bytes())
            part += (root / "bag.glsl").read_bytes()
        source = source.replace(b"// " + name.upper().encode(), part)
    for name in ("materials", "inferno", "disco", "eclipse", "tracking", "audio", "plasma", "sakura", "silk", "moonshine"):
        part = (root / "heads" / (name + ".glsl")).read_bytes()
        source = source.replace(b"// " + name.upper().encode(), part)
    return source.replace(b"\n", b"\n#define HAT\n", 1) if hat else source
