#!/usr/bin/env python3
"""Check Steam rules on a disposable Hyprland/XWayland output (1920x1080 at 1.25x)."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time


def ctl(*args):
    return subprocess.check_output(["hyprctl", "-j", *args], text=True, timeout=5)


def check_window(exe, clients, app_id, title, size, hint=None, *, floating=True):
    width, height = size
    command = [exe, app_id, str(width), str(height), title]
    if hint:
        command.append(hint)
    proc = subprocess.Popen(command, stdout=subprocess.PIPE, text=True)
    clients.append(proc)
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        windows = json.loads(ctl("clients"))
        window = next((window for window in windows if window["pid"] == proc.pid), None)
        if window:
            break
        if proc.poll() is not None:
            raise RuntimeError(f"{title} exited before mapping")
        time.sleep(0.05)
    else:
        raise RuntimeError(f"{title} did not map")
    assert window["title"] == title and window["xwayland"], window
    assert window["workspace"]["name"] == "gaming", window
    assert window["floating"] == floating, window
    assert window["fullscreen"] == (0 if floating else 2), window
    if floating:
        logical = (round(width / 1.25), round(height / 1.25))
        assert tuple(window["size"]) == logical, window
        assert tuple(window["at"]) == ((1536 - logical[0]) // 2, (864 - logical[1]) // 2), window
    else:
        assert window["at"] == [0, 0] and window["size"] == [1536, 864], window
    print(f"{title}: fullscreen={window['fullscreen']}, at={window['at']}, size={window['size']}", flush=True)
    return proc.stdout.readline().strip()


def main():
    scratch = Path(os.environ["STEAM_TEST_SCRATCH"]).resolve()
    runtime = Path(os.environ["XDG_RUNTIME_DIR"]).resolve()
    if scratch == runtime or not runtime.is_relative_to(scratch):
        raise SystemExit("Use a disposable Hyprland with its runtime directory under STEAM_TEST_SCRATCH.")
    monitors = json.loads(ctl("monitors"))
    assert len(monitors) == 1 and monitors[0]["hardwareDetails"]["backend"] == "headless", monitors
    assert [monitors[0][key] for key in ("width", "height", "scale")] == [1920, 1080, 1.25], monitors
    assert not subprocess.check_output(["hyprctl", "configerrors"], text=True, timeout=5).strip()
    with tempfile.TemporaryDirectory(dir=scratch, prefix="steam-windows-") as tmp:
        exe = Path(tmp) / "steam-window"
        source = Path(__file__).with_name("steam-window.c")
        subprocess.run(["cc", "-Wall", "-Wextra", source, "-lX11", "-o", exe], check=True)
        clients = []
        try:
            check_window(exe, clients, "steam_app_42", "Setup", (420, 300), "dialog")
            check_window(exe, clients, "steam_app_43", "Options", (420, 300), "fixed")
            check_window(exe, clients, "steam_app_489830", "Skyrim Special Edition Launcher", (600, 400))
            game = check_window(exe, clients, "steam_app_489830", "Skyrim Special Edition",
                                (1280, 720), floating=False)
            check_window(exe, clients, "steam_app_489830", "Transient", (420, 300), game)
            main_game = next(window for window in json.loads(ctl("clients")) if window["title"] == "Skyrim Special Edition")
            assert main_game["fullscreen"] == 2, main_game
        finally:
            for proc in reversed(clients):
                if proc.poll() is None:
                    proc.terminate()
                proc.communicate(timeout=5)


if __name__ == "__main__":
    main()
