#!/usr/bin/python3 -IB
"""An update must check the build even when developer tests cannot run."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

REPO = Path(__file__).resolve().parents[2]


class InstallPaths(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.trace = root / "trace"
        self.env = dict(HOME=str(root), TMPDIR=str(root), HYPRBRO_ROOT=str(root),
                        HYPRBRO_LIB=str(root / "lib"),
                        HYPRBRO_STATE=str(root), HYPRBRO_NO_LIVE="1", TRACE=str(self.trace),
                        PATH=f"{root}/bin:/usr/bin", HYPRLAND_HEADERS=str(root),
                        HYPRLAND_BIN=str(root / "bin/Hyprland"))

        def put(name, text="", script=False):
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(("#!/bin/bash\n" if script else "") + text + "\n")
            if script:
                path.chmod(0o755)

        # Even a swallowed refusal (Show Off fallback, or make -n in Pin) is a bug.
        for guard in ("tools/testguard", "tools/testguard.sh"):
            put(guard, 'echo guard >> "$TRACE"; exit 3', True)
        put("core/lib/hooks.sh", """
bro_say() { :; }
bro_warn() { :; }
bro_die() { echo "$*" >&2; exit 1; }
bro_dry_run() { return 1; }
bro_build_dir() { echo build; }
bro_env_sane() { :; }
bro_installed() { :; }
bro_installed_components() { echo "$HYPRBRO_ROOT/outline"; }
""")
        put("core/pin/versions.lock", "allow 0.57")
        put("outline/component.json", '{"plugin":true}')
        put("core/lib/notices/Makefile", "all:")  # The notice window builds before the plugin installs.
        put("pacer/lib/config.sh")
        put("pacer/install/tested-minors", "0.57")
        put("drip/tools/embed_shaders.py", 'print("source-id")')
        put("src/plugins/PluginAPI.hpp")
        put("bin/Hyprland", """echo '{"version":"0.57.2","commit":"abc"}'""", True)
        put("bin/pkg-config", ":", True)
        put("bin/ldd", ":", True)
        put("bin/readelf", "echo Type: DYN BIND_NOW", True)
        put("bin/nm", """
if [[ $2 == --undefined-only ]]; then
    echo symbols >> "$TRACE"
    if [[ $BROKEN == 1 ]]; then echo U missing_symbol; fi
else
    printf 'pluginAPIVersion\\npluginInit\\npluginExit\\n'
fi""", True)
        put("fluid/build/cursor-fluid", """
echo renderer >> "$TRACE"
printf x > "$2"; truncate -s $((1280*720*4)) "$2" """, True)

        # Use the actual make recipes, including recursive makes and symbol checks.
        # Supply the build products and stop at the first attempt to install.
        put("bin/install", 'echo install >> "$TRACE"; exit 77', True)
        put("bin/make", """
exec /usr/bin/make "$@" MAKE=make BUILD=build CC=false CXX=false HB_CXX=false \\
    -o plugin -o build/check-rules -o build/cursor-fluid -o build/hackerman-glyphs.bin \\
    -o "build/hypr-$PLUGIN.so"
""", True)
        for file in ("kickflip/tools/check_so.sh", "drip/tools/check_so.sh", "drip/plugin/plugin.mk",
                     "outline/hyprland/outline.lua", "notices/hyprland/notices.lua"):
            (root / file).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(REPO / file, root / file)
        # Pacer's checker defaults to /usr/bin/Hyprland. Pass the fake binary explicitly.
        shutil.copy(REPO / "core/lib/check_plugin.sh", root / "core/lib/check_plugin.sh")
        put("bin/pacer-check", 'exec ../core/lib/check_plugin.sh "$1" "$HYPRLAND_BIN" "$HYPRLAND_HEADERS"', True)
        self.env["CHECK"] = "pacer-check"
        self.root = root

    def attempt(self, component, args, **extra):
        self.trace.write_text("")
        run = subprocess.run(args, cwd=component, env=self.env | extra, capture_output=True,
                             text=True, timeout=20)
        return run, self.trace.read_text().splitlines()

    def test_production_paths(self):
        for name in ("outline", "notices", "pacer", "showoff", "drip", "kickflip", "fluid"):
            component = self.root / name
            build = component / "build"
            build.mkdir(parents=True, exist_ok=True)
            shutil.copy(REPO / name / "Makefile", component)
            if name == "fluid":
                paths = [[str(REPO / "fluid/bin/bro-fluid"), "rebuild"]]
            else:
                plugin = "showoff-mixer" if name == "showoff" else name
                self.env["PLUGIN"] = plugin
                (build / f"hypr-{plugin}.so").write_text("HYPRDRIP_BUILDINFO commit=abc tag=0.57.2\nsource-id\n")
                (component / "hooks").mkdir()
                shutil.copy(REPO / name / "hooks/install", component / "hooks")
                paths = [["hooks/install"], ["make", "install", "PREFIX=build/stage"]]
            if name == "outline":
                pin = str(REPO / "core/libexec/bro-pin")
                paths.extend([[pin, "rebuild"], [pin, "rebuild", "--from-hook"]])
            with self.subTest(name=name, target="test"):
                run, events = self.attempt(component, ["make", "test"])
                self.assertNotEqual(run.returncode, 0)
                self.assertEqual(events, ["guard"])
            for args in paths:
                with self.subTest(name=name, args=args):
                    run, events = self.attempt(component, args)
                    self.assertNotIn("guard", events)
                    self.assertEqual(events[-1:], ["install"], run.stderr + run.stdout)
                    self.assertIn("renderer" if name == "fluid" else "symbols", events[:-1])
                    if name != "fluid":
                        _, events = self.attempt(component, args, BROKEN="1")
                        self.assertEqual(set(events), {"symbols"}, "unsafe plugin reached install")


if __name__ == "__main__":
    unittest.main()
