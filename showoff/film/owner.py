"""The other end of Studio's try-on line (studio/README.md) inside the film: owner.py SPOTS.json

Studio in the film is the real one, on a stage whose settings nobody may write. The director changes the desktop on the
beat, so this only agrees, and tells the Top Shelf page where the parts of the bar are, as topshelf/lib/tryon.py does.
"""
import json
import sys

with open(sys.argv[1]) as f:
    SPOTS = json.load(f)
for line in sys.stdin:
    (word, _what), = json.loads(line).items()
    reply = {"ok": True, "spots": SPOTS}
    if word == "hello":
        reply["live"] = True
    elif word == "keep":
        reply["receipt"] = {}
    print(json.dumps(reply), flush=True)
