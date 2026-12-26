"""Studio's helper for trying settings on: try-on.py windows|drip|kickflip|wallpapers."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
if sys.argv[1] == "wallpapers":
    from longboard.wear import main  # noqa: E402
    sys.exit(main())
from longboard.tryon import main  # noqa: E402

sys.exit(main(sys.argv[1]))
