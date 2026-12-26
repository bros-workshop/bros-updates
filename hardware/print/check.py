"""Build twice and check installed paths with the real fixed-release reader in an empty root."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import ctypes
from pathlib import Path
import sys
import tempfile
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "core/lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import build
import json
from fixed_release import payload_metadata
from fixed_release_alpm import Transaction, P

inputs, output = map(Path, sys.argv[1:3])
pack = Path(sys.argv[3]) if len(sys.argv) == 4 else None
stock_pins = json.loads(build.PINS.read_text())
rows = build.build(inputs, output, pack)
with tempfile.TemporaryDirectory() as work:
    root = Path(work)
    assert rows == build.build(inputs, root, pack)
    db = root / "db"
    db.mkdir()
    with Transaction(root, db, root / "log", db_only=True) as tx:
        for stock, row in rows.items():
            path = output / row["filename"]
            house = row["origin"] == "bros"
            fields = payload_metadata(path, house=house)
            if house:
                assert fields["provides"] == [stock + "=" + stock_pins[stock]["version"]]
                assert fields["conflict"] == [stock]
            package = P()
            tx.checked(tx.pkg_load, bytes(path), 1, 0, ctypes.byref(package))
            try:
                assert tx.row(package) == {key: row[key] for key in ("name", "version", "arch")}
                paths = tx.check_paths(package, incoming=True, archive=path if house else None)
                print(row["name"], row["size"], len(paths), "paths verified")
            finally:
                tx.pkg_free(package)
