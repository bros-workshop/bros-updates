"""Entry point: python3 -I welcome/lib/welcome/__main__.py ARGS (bin/bro-welcome runs this)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from welcome import env, state  # noqa: E402

# Every login asks this. Answer the usual "no" before loading the rest of Welcome.
if sys.argv[1:] == ["--first-login"] and env.sane()[0] and not state.should_autostart():
    sys.exit(0)

from welcome.cli import main  # noqa: E402

sys.exit(main())
