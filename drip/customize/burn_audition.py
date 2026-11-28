"""Audition the saved Burn cue and gain without changing Drip settings."""
import subprocess
import sys
from pathlib import Path

DRIP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DRIP))
from settings import env, resolved


def audition_burn():
    settings = resolved()
    gain = settings["sound_volume"]
    if gain <= 0:
        raise ValueError("Burn sound level is zero")
    value = settings["sound_file"]
    personal = Path.home() / ".local/share/hyprbro/drip/fwoosh.wav"
    installed = env.xdg("XDG_DATA_HOME", ".local/share") / "hyprbro/drip/fwoosh-default.wav"
    bundled = DRIP / "assets/fwoosh-default.wav"
    if value:
        cue = Path(value).expanduser()
    elif personal.is_file():
        cue = personal
    else:
        cue = installed if installed.is_file() else bundled
    return subprocess.run(["pw-play", "--volume", f"{gain:.2f}", str(cue)]).returncode


if __name__ == "__main__":
    try:
        sys.exit(audition_burn())
    except (ValueError, OSError) as error:
        sys.exit(str(error))
