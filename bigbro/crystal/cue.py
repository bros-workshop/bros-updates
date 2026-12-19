"""Play the selected crystal cue only when automatic desktop sounds are allowed."""
from pathlib import Path
import os
import sys


def main(kind):
    if (kind not in ("full", "short") or os.getenv("HYPRBRO_TEST_JAIL")
            or os.getenv("HYPRBRO_NO_LIVE") == "1"):
        return
    here = Path(__file__).resolve().parent
    sys.path.insert(0, str(here.parents[1] / "boombox"))
    import desktop
    import settings

    opts = settings.load()
    if settings.inhibited() or opts["pack"] == "off" or not opts["volume"]:
        return
    directory = desktop.compositor()
    if (not directory or desktop.dnd_clear(directory) is not True
            or desktop.noctalia_query(directory, b"config-get audio.enable_sounds") != b"true"):
        return
    bus = desktop.connect_system()
    session = desktop.session_path(bus, directory)
    props = desktop.properties(bus, desktop.LOGIN, session, desktop.SESSION)
    if props.get("LockedHint") is not False:
        return
    clip = here / ("wake.wav" if kind == "full" else "return.wav")
    # Replace this process so closing the view stops the stream too.
    os.execvp("pw-play", settings.play_args(clip, opts["volume"]))


if __name__ == "__main__":
    try:
        main(sys.argv[1])
    except (ImportError, OSError, ValueError, IndexError):
        pass
