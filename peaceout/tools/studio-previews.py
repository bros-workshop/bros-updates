"""Render the Customize hover choices. Build peaceout/build/hyprbro-peace first."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from PIL import Image


def main():
    component = Path(__file__).resolve().parents[1]
    previews = component / "customize/previews"
    with TemporaryDirectory() as scratch:
        for style in ("dial", "simple"):
            frames = Path(scratch) / style
            subprocess.run([
                component / "build/hyprbro-peace", "render", "--size", "960x540",
                "--out", frames,
            ], check=True, env={"HOME": scratch, "PATH": "/usr/bin", "PEACEOUT_HOVER": style,
                                "LIBGL_ALWAYS_SOFTWARE": "1", "EGL_PLATFORM": "surfaceless"})
            with Image.open(frames / "menu-select-500ms.png") as frame:
                poster = frame.convert("RGB").resize((384, 216), Image.Resampling.LANCZOS)
                poster.save(previews / (style + ".webp"), quality=88, method=6)


if __name__ == "__main__":
    main()
