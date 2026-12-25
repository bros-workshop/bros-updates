"""Studio's helper for trying window settings on: try-on.py windows|drip|kickflip."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
from longboard.tryon import main  # noqa: E402

sys.exit(main(sys.argv[1]))
