"""NetworkManager LastScan is in milliseconds, AP LastSeen in seconds."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
from pathlib import Path
import runpy
from unittest.mock import Mock

snapshot = runpy.run_path(str(Path(__file__).resolve().parents[1] / "plugin/bin/wifi-seen.py"))["snapshot"]
radio, old, new = Mock(), Mock(), Mock()
radio.get_access_points.return_value = [old, new]
old.get_bssid.return_value, old.get_last_seen.return_value = "AA:00:00:00:00:01", 99
new.get_bssid.return_value, new.get_last_seen.return_value = "BB:00:00:00:00:02", 101
radio.get_last_scan.return_value = 99900
assert snapshot([radio], 100.5) == {"done": False, "addresses": {"bb:00:00:00:00:02": True}}
radio.get_last_scan.return_value = 102000
assert snapshot([radio], 100.5)["done"]
assert not snapshot([radio], 103)["addresses"]
print("Only fresh APs appear before and after scan completion.")
