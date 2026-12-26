"""Run LongBoard, the real actor resolver and Arcade on the same resolved Deck, without a pet."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "bruddy/src"), str(ROOT / "longboard/lib")]
import actor
from figure.heads import MATERIALS, resolve
from longboard import deck, env

binary = Path(os.getenv("ARCADE_TEST_BIN") or ROOT / "arcade/build/hyprbro-arcade")
styles = {"glass_ring": "ring", "ring": "ring", "fx_fire": "fire", "fx_code": "code",
          "fx_fog": "fog", "adhd_sun": "sun", "cat_headset": "cats", "mullet": "mullet",
          "zalgo_prism": "prism", "fx_plasma": "ring", "fx_sakura": "cats",
          "fx_silk": "fog", "fx_fairydust": "ring"}


def check(path, resolved, reduced=False):
    if resolved is not None:
        path.write_text(json.dumps(resolved))
    expected = styles[actor.outfit(resolved or {})["style"]]
    result = subprocess.run([binary, "--render", tmp, "--scene", "survivors", "--seed", "8",
                             "--size", "480x270", "--frames", "1", "--warm", "1"],
                            capture_output=True, text=True, check=True, timeout=15)
    assert f"survivors head={expected} reduced={int(reduced)}\n" in result.stderr, result.stderr
    choice = json.loads(pet.read_text()).get("head") if pet.exists() else None
    material = MATERIALS[resolve(choice, resolved or {})].style
    assert f"survivors material={material}\n" in result.stderr, result.stderr
    print("ok", (resolved or {}).get("name", "fallback"), expected, "reduced", reduced)


with tempfile.TemporaryDirectory() as tmp:
    base = Path(tmp)
    os.environ.update(HYPRBRO_ROOT=str(ROOT), HYPRBRO_CONFIG=str(base / "config"),
                      XDG_STATE_HOME=str(base / "state"), HYPRBRO_MOTION="full")
    for var in ("HYPRBRO_STATE", "HYPRBRO_DECK", "ARCADE_CONFIG"):
        os.environ.pop(var, None)
    env.user_decks_dir().mkdir(parents=True)
    env.state_dir().mkdir(parents=True)
    (env.config_dir() / "arcade.conf").write_text("colors = classic\n")
    pet = env.config_dir() / "bruddy.json"
    check(env.deck_file(), deck.resolve("business"))
    # A fixed Studio look must never change the Deck's move or starting world.
    for head in [*MATERIALS, "unknown"]:
        pet.write_text(json.dumps({"head": head}))
        check(env.deck_file(), deck.resolve("hellfire"))
    pet.write_text('{"head":"match"}')
    for name in actor.heads.HEADS["decks"]:
        check(env.deck_file(), deck.resolve(name))
    os.environ["HYPRBRO_STATE"] = str(base)
    check(env.deck_file(), deck.resolve("gamer-girl"))
    os.environ["HYPRBRO_DECK"] = str(base / "active.json")
    (env.user_decks_dir() / "custom.json").write_text('{"extends":"hellfire","motif":"star"}')
    check(env.deck_file(), deck.resolve("custom"))
    for motif in ("grid", "flame", "ring", "star", "blossom"):
        data = deck.resolve("custom", overrides={"decks": {"custom": {"motif": motif}}})
        assert data["motif"] == motif
        check(env.deck_file(), data)
    check(env.deck_file(), deck.resolve("business", overrides={"all": {"motif": "grid"}}))
    pet.write_text('{"enabled":"off","motion":"reduced","head":"match"}')
    check(env.deck_file(), deck.resolve("hellfire"), True)
    env.deck_file().write_text("{")
    check(env.deck_file(), None, True)
    env.deck_file().unlink()
    check(env.deck_file(), None, True)

    # Old Arcade saves emitted sound = off even for an unrelated key change.
    conf = env.config_dir() / "arcade.conf"
    conf.write_text("sound = off\nvolume = 2\nkey.up = Up,W\n")
    def read_sound():
        prefs = json.loads(subprocess.check_output([binary, "--settings-json"]))["arcade"]
        return prefs["sound"], prefs["survivors"]["sound"]
    assert read_sound() == (False, True)
    for key, value, expected in [("sound", "off", (False, False)),
                                 ("survivors.sound", "on", (False, True)),
                                 ("survivors.sound", "off", (False, False))]:
        subprocess.run([ROOT / "arcade/bin/bro-arcade", "set", key, value], check=True,
                       env=dict(os.environ, ARCADE_CONFIG=str(conf), HYPRBRO_NO_LIVE="1"))
        assert read_sound() == expected
        assert "key.up = Up,W" in conf.read_text()

    # The headless settings reader never opens an audio device.
    for music, volume in [(0, 5), (5, 0), (2, 2)]:
        (env.config_dir() / "arcade.conf").write_text(
            f"music = {music}\nvolume = {volume}\nnumbers = off\n")
        prefs = json.loads(subprocess.check_output([binary, "--settings-json"]))["arcade"]
        assert (prefs["music"], prefs["volume"], prefs["numbers"]) == (music, volume, False)

    # The field freezes for a choice. Both gutters must keep raining while
    # the same three cards are on screen, independently of simulation time.
    pet.write_text('{"head":"match","motion":"full"}')
    env.deck_file().write_text(json.dumps(deck.resolve("hellfire")))
    conf.write_text("crt = medium\nshake = on\n")
    subprocess.run([binary, "--scene", "upgrade", "--render", tmp, "--seed", "7",
                    "--warm", "0", "--size", "800x450", "--fps", "2", "--frames", "2"],
                   env=dict(os.environ, ARCADE_SEND="full", HYPRBRO_MOTION="full"),
                   check=True, timeout=45)
    for x in (58, 626):
        frames = [subprocess.check_output(["magick", base / f"{i:04d}.png",
                   "-crop", f"116x290+{x}+80", "-depth", "8", "gray:-"]) for i in range(2)]
        assert len(frames[0]) == len(frames[1]) == 116 * 290
        changed = sum(abs(a-b) > 24 for a, b in zip(*frames))
        assert changed > 280, f"frozen or faint level-up rain at {x}: {changed}"
