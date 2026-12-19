"""Rebuild the shipped bank from the selected Jean takes. Run from the checkout."""
from array import array
import json
import math
from pathlib import Path
import subprocess
import sys

out = Path(__file__).resolve().parent
source = Path(sys.argv[1])
takes = json.loads((source / "clips.json").read_text())
rows = []
for line in json.loads((out / "lines.json").read_text())["lines"]:
    key = line["id"]
    options = [t for t in takes if t["id"] == key and t["words"] == line["words"]]
    take = min(options, key=lambda t: t["seconds"] if line["kind"] == "heard" else t["oddness"])
    path = out / (key + ".opus")
    ffmpeg = ["ffmpeg", "-nostdin", "-loglevel", "error", "-threads", "1"]
    subprocess.run([*ffmpeg, "-i", source / take["clip"], "-c:a", "libopus", "-b:a", "48k",
                    "-application", "voip", "-y", path], check=True)
    samples = array("h", subprocess.check_output([*ffmpeg, "-i", path, "-ar", "24000", "-f", "s16le", "-"]))
    if sys.byteorder != "little":
        samples.byteswap()
    # 40 ms RMS windows. Full motion at twice the bank's target RMS.
    levels = []
    for i in range(0, len(samples), 960):
        frame = samples[i:i+960]
        rms = math.sqrt(sum(v*v for v in frame) / len(frame))
        levels.append(min(1, round(rms / 6554, 2)))
    rows.append(dict(id=key, file=path.name, seconds=len(samples)/24000, loudness=levels))
(out / "clips.json").write_text("[\n" + ",\n".join(json.dumps(r, separators=(",", ":")) for r in rows) + "\n]\n")
credits = (source / "CREDITS.md").read_text().split("Check the terms")[0]
(out / "CREDITS.md").write_text(credits + "Converted to mono Opus at 48 kb/s for distribution. See clips.json for timing and loudness.\n")
