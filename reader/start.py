"""Start Orca from Read Aloud’s own folder. bros-reader.service runs this."""
import gettext
import os
from pathlib import Path
import runpy
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import kit

if not kit.fits():
    # Outside this service, which it starts again. The name keeps it to one at a time.
    subprocess.run(["systemd-run", "--user", "--quiet", "--collect", "--unit=bros-reader-voice",
                    sys.executable, "-ISB", str(HERE / "reader.py"), "renew"])
    if not kit.works():     # a new Python can’t start the old voice
        sys.exit()

usr = kit.FOLDER / "usr"
os.environ |= {"BROS_READER": str(kit.FOLDER), "SPEECHD_CMD": str(HERE / "voice"), "GSETTINGS_SCHEMA_DIR": str(usr / "share/glib-2.0/schemas")}
sys.path[0] = str(kit.FOLDER / kit.SITE)
# Orca’s own paths all say /usr.
bind = gettext.bindtextdomain
gettext.bindtextdomain = lambda domain, folder=None: bind(domain, usr / "share/locale" if domain == "orca" else folder)
from orca import orca_platform
orca_platform.datadir, orca_platform.mathcat_rules_dir = str(usr / "share"), str(usr / "share/mathcat/Rules")
runpy.run_path(str(usr / "bin/orca"), run_name="__main__")
