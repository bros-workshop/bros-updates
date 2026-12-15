"""Compare the owner interface to the watcher's config reader without running a locker."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

zone = Path(__file__).resolve().parents[1]
with TemporaryDirectory() as scratch:
    tmp = Path(scratch)
    path = tmp / "zone.toml"
    marker = tmp / "locker-ran"
    default = "bro lock -d || loginctl lock-session"
    env = dict(HOME=scratch, PATH="/usr/bin", ZONE_CONFIG=str(path), HYPRBRO_NO_LIVE="1")
    # Compile only the config reader. Neither the watcher nor its lock path is linked.
    harness = tmp / "config.c"
    harness.write_text('#include "zconf.h"\n#include <stdio.h>\n'
                       'const char *bro_config_dir(void) { return "."; }\n'
                       'int main(int argc,char **argv) { struct zconf z; zconf_load(&z,argv[1]); puts(z.lock_cmd); }\n')
    subprocess.run(["cc", "-I"+str(zone/"src/common"), "-I"+str(zone/"src/zone"),
                    harness, zone/"src/zone/conf.c", "-o", tmp/"config"], check=True)

    def call(*args, ok=True):
        result = subprocess.run([zone/"bin/bro-zone", *args], env=env, capture_output=True, text=True)
        assert (result.returncode == 0) == ok, (args, result.stderr)
        return result.stdout.removesuffix("\n")

    def check(expected):
        native = subprocess.check_output([tmp/"config", path], text=True).removesuffix("\n")
        assert native == call("locker", "get") == json.loads(call("settings"))["zone.lock"] == expected
        current, = [item["value"] for item in json.loads(call("locker", "list")) if item["current"]]
        assert current == expected and not marker.exists()

    check(default)
    call("locker", "reset")
    assert not path.exists()
    custom = f'touch "{marker}"; printf \'#%s\' "$HOME"'
    path.write_text(f'lock = "first"\n[zone]\nlock = "{custom}" # keep\n[ac]\nidle = 31\n')
    check(custom)
    call("reset")
    check(custom)
    # Use an empty executable search directory apart from the owner script's tools.
    tools = tmp/"bin"
    tools.mkdir()
    for name in ("bash", "readlink", "dirname", "python3"):
        (tools/name).symlink_to(Path("/usr/bin")/name)
    env["PATH"] = str(tools)
    assert "hyprlock" not in [item["value"] for item in json.loads(call("locker", "list"))]
    call("locker", "set", "hyprlock", ok=False)
    check(custom)
    (tools/"hyprlock").write_text(f'#!/bin/sh\ntouch {marker}\n')
    (tools/"hyprlock").chmod(0o755)
    call("locker", "set", "hyprlock")
    check("hyprlock")
    (tools/"hyprlock").unlink()
    check("hyprlock")
    edge = "x" + "é"*255
    call("locker", "set", edge)
    check(edge)
    before = path.read_bytes()
    for invalid in ("", "   ", "a\nb", edge+"x", "(", "echo 'odd\"#quote'"):
        call("locker", "set", invalid, ok=False)
        assert path.read_bytes() == before
    call("locker", "set", custom)
    check(custom)
    # Native fgets consumes at most 599 bytes, even when a physical line is longer.
    path.write_bytes(b"[zone]\nlock = \"yes\"\n"+b" "*599+b'lock = "tail"\nlock = "'+b"x"*512+b'"\n')
    check("tail")
    call("locker", "reset")
    check(default)
    assert not marker.exists()
print("Zone locker settings and native handoff readback passed")
