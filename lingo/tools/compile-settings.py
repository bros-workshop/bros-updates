#!/usr/bin/env python3
"""Build the catalog index used by the verb-first settings grammar."""
import argparse
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
os.environ["HYPRBRO_ROOT"] = str(ROOT)
os.environ.pop("LINGO_CATALOG", None)
sys.path.insert(0, str(ROOT / "lingo/lib"))
from lingo import catalog, setting_catalog


def format_index(data):
    """Keep one compiled setting per line for readable diffs."""
    encode = lambda item: json.dumps(item, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    sections = []
    for name, area in sorted(data["areas"].items()):
        rows = [f"      {encode(key)}: {encode(row)}" for key, row in sorted(area["keys"].items())]
        lead = f'  {encode(name)}: {{"aliases":{encode(area["aliases"])},"keys":{{'
        sections.append(lead + "\n" + ",\n".join(rows) + "\n  }}")
    return '{"version":' + str(data["version"]) + ',"areas":{\n' + ",\n".join(sections) + "\n}}\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    path = ROOT / "lingo/catalog" / setting_catalog.INDEX
    data = setting_catalog.compile_index(catalog.load(use_cache=False))
    output = format_index(data)
    if args.check:
        if not path.is_file() or path.read_text() != output:
            sys.exit("Regenerate with lingo/tools/compile-settings.py")
    else:
        path.write_text(output)


if __name__ == "__main__":
    main()
