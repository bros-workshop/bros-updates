"""Entry point: python3 -I welcome/lib/welcome/__main__.py ARGS (bin/bro-welcome runs this)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from welcome.cli import main  # noqa: E402

sys.exit(main())
