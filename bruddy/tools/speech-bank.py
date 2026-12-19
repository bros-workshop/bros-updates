#!/usr/bin/env python3
"""Turn the lines bank (SPEECH-LINES.md, a design document) into the data file the engine reads.

    python3 tools/speech-bank.py            write bruddy/speech/lines.json
    python3 tools/speech-bank.py --check    fail if the file is stale relative to the bank

It copies every word byte for byte and never edits the bank. Rows the owner marked cut are left out, and the
opt-in bro jokes are included only with an `opt_in` flag, and the HELD rows are not shipped. The output is deterministic: bank order, sorted keys.
"""
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import speech

BANK = ROOT / "SPEECH-LINES.md"
# Integrator ruling, 2026-12-05: these rows must not ship, even once parsed, because the owner has not seen the tag
# judgments behind them. They stay in the bank. T01-T24, T42, T43, T49, T51 are template rows; B24 and B26 are
# opt-in bro jokes. Remove an ID here only when the owner has reviewed it.
HELD = frozenset({*(f"T{n:02d}" for n in range(1, 25)), "T42", "T43", "T49", "T51", "B24", "B26"})
OUT = ROOT / "speech" / "lines.json"


def build():
    bank = speech.Bank.parse_markdown(BANK)
    data = speech.Bank.to_data([r for r in bank.rows if r.id not in HELD], bank.tag_groups)
    return json.dumps(data, indent=1, sort_keys=True, ensure_ascii=False) + "\n"


def main():
    text = build()
    if "--check" in sys.argv:
        if not OUT.is_file() or OUT.read_text(encoding="utf-8") != text:
            raise SystemExit("bruddy/speech/lines.json is stale: run python3 bruddy/tools/speech-bank.py")
        return
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(text, encoding="utf-8")
    rows = json.loads(text)["rows"]
    opt = sum(1 for r in rows if r.get("opt_in"))
    template = sum(1 for r in rows if r.get("template"))
    print(f"{len(rows)} rows: {len(rows)-opt-template} ordinary, {template} template, {opt} opt-in; "
          f"{len(HELD)} held out; {len(json.loads(text).get('tag_groups', {}))} tag groups")


if __name__ == "__main__":
    main()
