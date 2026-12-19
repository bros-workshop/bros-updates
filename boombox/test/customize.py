"""Exercise installed page data and the argv substitutions from Customize contract 1."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

import json
import subprocess
from pathlib import Path

TOP = Path(__file__).resolve().parents[2]
HOME = Path.home()
PAGE = HOME / "data/hyprbro/customize/boombox.json"


def run(argv):
    assert argv[0] == "bro" and argv[1] == "boombox"
    return subprocess.check_output([str(TOP / "bin/bro"), *argv[1:]], text=True, timeout=6)


def fill(argv, key, value):
    return [arg.replace("{key}", key).replace("{value}", value) for arg in argv]


def main():
    page = json.loads(PAGE.read_text())
    assert (page["contract"], page["id"], page["title"]) == (1, "boombox", "Sounds")
    view = Path(page["store"]["local"])
    assert view.is_relative_to(HOME)
    assert json.loads(view.read_text())["pack"] == "off"
    options = {opt["key"]: opt for section in page["sections"] for opt in section["options"]}
    assert set(opt["type"] for opt in options.values()) <= {"choice", "toggle", "number", "slider", "action", "text"}
    choices = options["pack"]["choices_from"]
    entries = json.loads(run(choices["argv"]))
    assert [entry["value"] for entry in entries if entry[choices["badge"]]] == ["glass"]
    assert [entry["value"] for entry in entries if entry[choices["current"]]] == ["off"]
    assert all(Path(entry[choices["image_field"]]).is_file() for entry in entries)

    change = page["store"]["set"]
    for recorded in ("voice-bro", "voice-neutral", "schwomp"):
        assert recorded in {entry["value"] for entry in entries}
        run(fill(page["try"], "pack", recorded))
        assert json.loads(view.read_text())["pack"] == "off"
        run(fill(change, "pack", recorded))
        assert json.loads(view.read_text())["pack"] == recorded
        run(fill(change, "pack", "off"))
    run(fill(change, "pack", "arcade"))
    run(fill(change, "enabled", "false"))
    assert json.loads(view.read_text())["pack"] == "off"
    run(fill(change, "enabled", "true"))
    assert json.loads(view.read_text())["pack"] == "arcade"
    run(fill(change, "volume", "37"))
    for key, opt in options.items():
        if opt["type"] == "toggle" and key != "enabled":
            run(fill(change, key, "false"))
            assert json.loads(view.read_text())[key] is False
            run(fill(page["store"]["unset"], key, ""))
            assert json.loads(view.read_text())[key] == opt["default"]
    run(fill(page["try"], "pack", "glass"))
    for key, opt in options.items():
        if opt["type"] == "choice" and key != "pack" and "choices_from" not in opt:
            # Fixed-value settings such as bruddy-level list their values inline.
            chosen = opt["choices"][-1]["value"]
            run(fill(change, key, chosen))
            assert json.loads(view.read_text())[key] == chosen
            run(fill(page["try"], key, chosen))
            run(fill(page["store"]["unset"], key, ""))
            assert json.loads(view.read_text())[key] == opt["default"]
        elif opt["type"] == "choice" and key != "pack":
            entries = json.loads(run(opt["choices_from"]["argv"]))
            assert entries[0]["value"] == "pack"
            chosen = entries[-1]["value"]
            run(fill(change, key, chosen))
            assert json.loads(view.read_text())[key] == chosen
            run(fill(page["try"], key, chosen))
            run(fill(page["store"]["unset"], key, ""))
            assert json.loads(view.read_text())[key] == "pack"
    test_wav = TOP / "boombox/packs/glass/lock.wav"
    run(fill(change, "custom-lock", str(test_wav)))
    assert json.loads(view.read_text())["sound-lock"] == "custom"
    run(fill(page["try"], "sound-lock", "custom"))
    run(fill(page["store"]["unset"], "custom-lock", ""))
    assert json.loads(view.read_text())["volume"] == 37
    custom = HOME / "sample-pack"
    custom.mkdir()
    (custom / "pack.toml").write_text('name = "sample-pack"\n')
    (custom / "welcome.wav").write_bytes((TOP / "boombox/packs/glass/welcome.wav").read_bytes())
    run(fill(options["import-directory"]["set"], "import-directory", "~/sample-pack"))
    assert "sample-pack" in [item["value"] for item in json.loads(run(choices["argv"]))]
    print("Customize contract 1: pack tiles, Glass star, auditions, volume, switches, defaults and folder import passed.")


if __name__ == "__main__":
    main()
