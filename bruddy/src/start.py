#!/usr/bin/env python3
"""Start the desktop worker and open his renderer beside it, so he is up sooner at login."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bruddy_settings import paths, read, settings
import figure

config, state = paths()
if settings(config / "bruddy.json")["enabled"] == "on" and read(state / "send-desktop.json").get("level") != "locked-in":
    figure.open_early()  # while Python loads the rest
import desktop

if __name__ == "__main__":
    desktop.main()
