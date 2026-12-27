#!/usr/bin/env python3
"""Start the desktop worker and open his renderer beside it, so he is up sooner at login."""
import os
from pathlib import Path
import sys
import time

started = time.monotonic()

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bruddy_settings import paths, read, settings
import figure

config, state = paths()
cfg = settings(config / "bruddy.json")
if cfg["enabled"] == "on" and read(state / "send-desktop.json").get("level") != "locked-in":
    deck = read(Path(os.getenv("HYPRBRO_DECK", state / "deck.json")))
    figure.open_early(figure.costume.hat(cfg.get("hat"), deck))  # while Python loads the rest
import desktop

if __name__ == "__main__":
    desktop.main(started)
