"""Check the installed Studio contract, owner validator, and native config keys agree."""
import json
from pathlib import Path
import runpy
import sys

root = Path(sys.argv[1])
options = json.loads((root / "topshelf/plugin/assets/customize/topshelf.json").read_text())
typeset = next(section["options"] for section in options["sections"] if section["title"] == "Typeset")
generator = runpy.run_path(str(root / "topshelf/tools/gen-noctalia.py"))
techniques = {"auto", "loom", "focus", "fade", "dust", "filament", "weave", "off"}
for role in ("title", "body", "meta", "replacement"):
    key = f"prism_{role}"
    option = next(option for option in typeset if option["key"] == key)
    assert {choice["value"] for choice in option["choices"]} == techniques, key
    for technique in techniques:
        generator["validate_local"](key, technique)
        assert generator["prism_preferences"]({key: technique})[key] == technique, (key, technique)
