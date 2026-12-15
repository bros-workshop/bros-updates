"""Long lifecycle check, launched by perf.sh in its private nested display."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
import os
from pathlib import Path
import runpy
import signal
import subprocess
import sys
import time


def ctl(*args):
    return subprocess.check_output(["hyprctl", *args], text=True, timeout=5).strip()


def command(*args):
    reply = ctl(*args)
    if reply != "ok":
        raise RuntimeError(f"{args}: {reply}")


def dispatch(expression):
    command("dispatch", expression)


def until(predicate, what, seconds=4):
    deadline = time.monotonic() + seconds
    while True:
        value = predicate()
        if value:
            return value
        if time.monotonic() >= deadline:
            raise RuntimeError(f"Timed out waiting for {what}")
        time.sleep(0.08)


def has_effect():
    return any(layer["namespace"] == "cursor-fluid" for monitor in json.loads(ctl("layers", "-j")).values()
               for layers in monitor["levels"].values() for layer in layers)


def client_for(pid):
    return next((w for w in json.loads(ctl("clients", "-j")) if w["pid"] == pid and w["mapped"]), None)


def capture(name, mode):
    shot = Path("shot.ppm")
    shot.unlink(missing_ok=True)
    command("eval", f"hl.plugin.outlinecapture.{mode}()")
    until(shot.is_file, f"{mode} capture")
    return shot.rename(name + ".ppm")


def run():
    from PIL import Image, ImageChops

    if os.environ.get("HYPRBRO_NO_LIVE") != "1" or not Path("monitors.json").is_file():
        raise RuntimeError("Use soak.sh to launch the private nested display")
    compositor, build, defaults = sys.argv[1:]
    compositor = int(compositor)
    build = Path(build)
    main_effect = os.environ["OUTLINE_SOAK_EFFECT"]
    seconds = float(os.environ["OUTLINE_SOAK_SECONDS"])
    if seconds <= 0:
        raise ValueError("Soak duration must be positive")
    perf = runpy.run_path(str(Path(__file__).with_name("perf.py")))
    move = perf["move"]
    verify_output = perf["verify_output"]
    lifetime = Path(__file__).with_name("child.sh")
    config = Path(os.environ["XDG_CONFIG_HOME"]) / "cursor-fluid/config"
    plugin = str(build / "hypr-outline.so")
    children = []
    alternate = {"adhd": "hellfire", "hellfire": "zalgo", "zalgo": "adhd"}[main_effect]
    client = None

    def log(message):
        print(f"{main_effect}: {message}", flush=True)

    def write_config(effect, extra=""):
        tmp = config.with_suffix(".next")
        tmp.write_text(Path(defaults).read_text() + f"\neffect = {effect}\nidle_seconds = 2.5\nglass_updates = held\n" + extra)
        tmp.replace(config)

    def start(*argv, **kwargs):
        child = subprocess.Popen([lifetime, str(os.getpid()), *argv], **kwargs)
        children.append(child)
        return child

    def start_fluid():
        with Path("fluid.log").open("ab") as output:
            return start(build / "cursor-fluid", stdout=output, stderr=output,
                         env=os.environ | {"CF_DEBUG": "1", "OUTLINE_CHILD_SIGNAL": "KILL"})

    def fluid_log():
        return Path("fluid.log").read_text()

    def swipe(duration=0.34):
        start_time = time.monotonic()
        index = 0
        while time.monotonic() - start_time < duration:
            phase = (index % 32) / 16
            move(round(280 + 640 * (1 - abs(phase - 1))), 325 + index % 16)
            index += 1
            time.sleep(0.012)

    def switch(effect, extra=""):
        offset = len(fluid_log())
        write_config(effect, extra)
        client.send_signal(signal.SIGHUP)
        swipe(0.55)
        until(lambda: f"effect {effect} " in fluid_log()[offset:], f"{effect} frames after reload")

    def assert_alive():
        os.kill(compositor, 0)
        if client.poll() is not None:
            raise RuntimeError(f"cursor-fluid exited with {client.returncode}")
        if "hypr-outline:" in Path("compositor.log").read_text():
            raise RuntimeError("Outline's exception guard fired")

    def scale(logical_scale, mode):
        command("eval", f'hl.monitor({{ output = "WLC", mode = "{mode}@60", position = "0x0", scale = {logical_scale} }})')
        until(lambda: any(m["name"] == "WLC" and m["scale"] == logical_scale for m in json.loads(ctl("monitors", "-j"))),
              f"scale {logical_scale}")

    def exercise(round_number):
        log("opening a tile, toggling floating and fullscreen, and crossing workspaces")
        peer = start(build / "perf-window", "normal")
        tile = until(lambda: client_for(peer.pid), "new mapped tile")
        address = tile["address"]
        target = f'window = "address:{address}"'
        swipe()
        move(tile["at"][0] + tile["size"][0] // 2, tile["at"][1] + tile["size"][1] // 2)
        dispatch(f'hl.dsp.window.float({{ action = "set", {target} }})')
        until(lambda: client_for(peer.pid)["floating"], "floating window")
        move(580, 330)
        for x in (125, 245, 365, 510):
            dispatch(f'hl.dsp.window.move({{ x = {x}, y = 160, {target} }})')
            time.sleep(0.04)
        dispatch(f'hl.dsp.window.fullscreen({{ action = "set", {target} }})')
        until(lambda: client_for(peer.pid)["fullscreen"] == 2, "fullscreen window")
        swipe()
        dispatch(f'hl.dsp.window.fullscreen({{ action = "unset", {target} }})')
        dispatch(f'hl.dsp.window.move({{ workspace = "2", follow = true, {target} }})')
        until(lambda: client_for(peer.pid)["workspace"]["id"] == 2, "second workspace")
        swipe()
        dispatch(f'hl.dsp.window.move({{ workspace = "special", {target} }})')
        until(lambda: client_for(peer.pid)["workspace"]["type"] == "special", "window on special workspace")
        dispatch('hl.dsp.workspace.toggle_special()')
        swipe()
        until(lambda: client_for(peer.pid)["visible"], "visible special workspace")
        dispatch(f'hl.dsp.window.close({{ {target} }})')
        peer.wait(timeout=5)
        dispatch('hl.dsp.focus({ workspace = 1 })')

        # Also close each other kind in place, without moving it through the special workspace first.
        kind = ("tiled", "floating", "fullscreen")[(round_number - 1) % 3]
        peer = start(build / "perf-window", "fullscreen" if kind == "fullscreen" else "normal")
        address = until(lambda: client_for(peer.pid), f"second {kind} window")["address"]
        target = f'window = "address:{address}"'
        if kind == "floating":
            dispatch(f'hl.dsp.window.float({{ action = "set", {target} }})')
            until(lambda: client_for(peer.pid)["floating"], "second window floating")
        if kind == "fullscreen":
            until(lambda: client_for(peer.pid)["fullscreen"] == 2, "second window fullscreen")
        swipe()
        dispatch(f'hl.dsp.window.close({{ {target} }})')
        peer.wait(timeout=5)

    def check_glass(name, window=None):
        with Image.open(capture(name, "partial")) as partial, Image.open(capture(name + "-full", "full")) as full:
            if window:
                # Workspace moves can also leave rounding artifacts along the changed tile borders.
                # Read the glass inside the new tile, converting to the capture's bottom-up coordinates.
                x, y = window["at"]
                w, h = window["size"]
                box = (round(1.5 * (x + 16)), partial.height - round(1.5 * (y + h - 16)),
                       round(1.5 * (x + w - 16)), partial.height - round(1.5 * (y + 16)))
                partial, full = partial.crop(box), full.crop(box)
            stale = ImageChops.difference(partial, full).getbbox()
        if stale:
            raise RuntimeError(f"Cached glass is stale after {name}")
        log(f"cached glass matches a full repaint after {name}")

    def check_glass_policy():
        overlay = config.with_suffix(".effect")
        level = config.with_suffix(".level")
        record = Path(os.environ["XDG_RUNTIME_DIR"]) / "hyprbro" / f'fx-pass.{os.environ["HYPRLAND_INSTANCE_SIGNATURE"]}'
        try:
            for chill in (False, True):
                level.write_text("send_level = chill\ncovered_fps = 20\n" if chill else "send_level = full-send\n")
                for policy in ("auto", "every", "paced", "held"):
                    quiet = 500 if policy == "held" else 350
                    override = "glass_quiet_seconds = 0.5\n" if policy == "held" else ""
                    overlay.write_text(f"glass_updates = {policy}\n" + override)
                    client.send_signal(signal.SIGHUP)
                    held = int(policy == "held" or (policy == "auto" and chill))
                    rate = 0 if policy == "every" else 20 if chill else 30
                    fields = {f"blur_hold {held}", f"blur_fps {rate}", f"blur_quiet_ms {quiet}"}
                    until(lambda: record.exists() and fields <= set(record.read_text().splitlines()),
                          f"{policy} at {'chill' if chill else 'full send'}")
        finally:
            overlay.unlink(missing_ok=True)
            level.unlink(missing_ok=True)
        log("config.effect policies and quiet interval reach Outline at both Send levels")

    def idle_transitions():
        nonlocal client
        if main_effect not in ("hellfire", "zalgo"):
            return
        settings = {
            "hellfire": "hellfire.scorch = off\nhellfire.wake = 0\nhellfire.pilot = 0\n",
            "zalgo": "zalgo.reduce_flashing = on\nzalgo.bursts = 0\nzalgo.drag = 0\n",
        }[main_effect]
        record = Path(os.environ["XDG_RUNTIME_DIR"]) / "hyprbro" / f'fx-pass.{os.environ["HYPRLAND_INSTANCE_SIGNATURE"]}'

        def rebuilds():
            return Path("compositor.log").read_bytes().count(b"perf blur rebuilt\n")

        def await_idle():
            until(lambda: record.exists() and "blur_idle_fps 2" in record.read_text().splitlines(), "idle glass hint", 10)
            time.sleep(.35)

        switch(main_effect, settings)
        await_idle()
        count = rebuilds()
        time.sleep(1)
        if rebuilds() != count:
            raise RuntimeError("The held idle is still rebuilding the cache")
        swipe(.6)
        if rebuilds() <= count:
            raise RuntimeError("The cache did not refresh on wake during motion")
        await_idle()
        log("idle glass holds after entry and refreshes on wake")

        peer = start(build / "perf-window", "normal")
        try:
            window = until(lambda: client_for(peer.pid), "new idle glass consumer")
            target = f'window = "address:{window["address"]}"'
            dispatch(f'hl.dsp.window.move({{ workspace = "2", {target} }})')
            time.sleep(.8)
            swipe()
            await_idle()
            time.sleep(.4)
            client.send_signal(signal.SIGSTOP)
            dispatch(f'hl.dsp.window.move({{ workspace = "1", {target} }})')
            until(lambda: client_for(peer.pid)["visible"], "visible idle glass consumer")
            time.sleep(.75)
            check_glass("window entered held idle", client_for(peer.pid))
        finally:
            client.send_signal(signal.SIGCONT)
            peer.terminate()
            peer.wait(timeout=5)

        write_config("none")
        client.send_signal(signal.SIGHUP)
        until(lambda: not has_effect(), "effect switched off while idle")
        time.sleep(1.3)
        check_glass("effect switched off while idle")

        switch(main_effect, settings)
        await_idle()
        client.kill()
        client.wait(timeout=5)
        until(lambda: not has_effect(), "daemon died while idle")
        time.sleep(1.3)
        check_glass("daemon died while idle")
        write_config(main_effect, settings)
        client = start_fluid()
        time.sleep(.35)
        swipe()
        await_idle()
        if main_effect == "hellfire":
            write_config(main_effect, settings + "hellfire.torch = off\n")
            client.send_signal(signal.SIGHUP)
            until(lambda: not has_effect(), "held torch settled", 12)
            time.sleep(1.3)
            check_glass("held torch settled")
        switch(main_effect)

    def held_transitions():
        stable = "zalgo.reduce_flashing = on\nzalgo.bursts = 0\nzalgo.drag = 0\n" if main_effect == "zalgo" else ""
        options = "idle_seconds = 9\n" + stable
        # Keep enough headroom to distinguish early invalidation from the quiet timeout.
        switch(main_effect, options + "glass_quiet_seconds = 2.4\n")
        # Freeze the daemon before the pointer exits so the test checks the cache of its last submitted frame.
        command("output", "create", "headless", "SOAK-LEAVE")
        command("eval", 'hl.monitor({ output = "SOAK-LEAVE", mode = "1280x720@60", position = "1280x0", scale = 1 })')
        until(lambda: any(m["name"] == "SOAK-LEAVE" for m in json.loads(ctl("monitors", "-j"))), "second output")
        swipe()
        client.send_signal(signal.SIGSTOP)
        try:
            move(1450, 360)
            time.sleep(.45)
            check_glass("pointer left output")
            move(640, 360)
        finally:
            client.send_signal(signal.SIGCONT)
            command("output", "remove", "SOAK-LEAVE")
        peer = start(build / "perf-window", "normal")
        try:
            window = until(lambda: client_for(peer.pid), "new cached blur consumer")
            target = f'window = "address:{window["address"]}"'
            dispatch(f'hl.dsp.window.move({{ workspace = "2", {target} }})')
            swipe()
            client.send_signal(signal.SIGSTOP)
            dispatch(f'hl.dsp.window.move({{ workspace = "1", {target} }})')
            until(lambda: client_for(peer.pid)["visible"], "visible cached blur consumer")
            time.sleep(.75)
            check_glass("window exposed held damage", client_for(peer.pid))
        finally:
            client.send_signal(signal.SIGCONT)
            peer.terminate()
            peer.wait(timeout=5)
        switch(main_effect, options)
        swipe()
        client.send_signal(signal.SIGSTOP)
        try:
            time.sleep(.75)
            check_glass("held cache settled without further commits")
        finally:
            client.send_signal(signal.SIGCONT)
        swipe()
        write_config("none")
        client.send_signal(signal.SIGHUP)
        until(lambda: not has_effect(), "effect switched off while held")
        time.sleep(1.3)
        check_glass("effect switched off while held")
        switch(main_effect)

    try:
        move(640, 360)
        time.sleep(1)
        baseline = capture("fresh", "full")
        write_config(main_effect)
        client = start_fluid()
        time.sleep(0.4)
        if main_effect == "adhd":
            check_glass_policy()
        held_transitions()
        idle_transitions()
        start_time = time.monotonic()
        rounds = resting = 0
        while time.monotonic() - start_time < seconds:
            rounds += 1
            swipe()
            until(has_effect, "mapped effect")
            exercise(rounds)
            log("resizing the output while keeping its logical geometry")
            scale(1, "1280x720")
            swipe()
            scale(1.5, "1920x1080")
            swipe()
            switch(alternate)
            switch(main_effect)
            assert_alive()
            log("unloading and reloading Outline with a live effect")
            ctl("plugin", "unload", plugin)
            if "hypr-outline" in ctl("plugin", "list"):
                raise RuntimeError("Outline did not unload")
            swipe()
            ctl("plugin", "load", plugin)
            until(lambda: "hypr-outline" in ctl("plugin", "list"), "Outline reload")
            swipe()
            assert_alive()
            log("killing and restarting cursor-fluid after an active swipe")
            client.kill()
            client.wait(timeout=5)
            until(lambda: not has_effect(), "layer removal after SIGKILL")
            time.sleep(1.3)
            check_glass(f"daemon exit {rounds}")
            client = start_fluid()
            time.sleep(0.35)
            swipe()
            assert_alive()
            if seconds >= 120 and resting < 2:
                rest = {"adhd": "", "hellfire": "hellfire.torch = off\nhellfire.scorch = off\n",
                        "zalgo": "zalgo.wind_down = 0\nzalgo.shimmer = one\n"}[main_effect]
                switch(main_effect, rest)
                log("letting the effect settle")
                until(lambda: not has_effect(), "settled effect", 75 if main_effect == "zalgo" else 18)
                time.sleep(1.3)
                check_glass(f"{main_effect} settled in held mode")
                swipe()
                until(has_effect, "effect waking")
                resting += 1
                switch(main_effect)
        verify = "zalgo.reduce_flashing = on\nzalgo.bursts = 0\nzalgo.drag = 0\n" if main_effect == "zalgo" else ""
        # The final live repaint check requires both captures to use the current cache.
        switch(main_effect, verify + "glass_updates = every\n")
        verify_output(client, "post-soak-effect")
        write_config("none")
        client.send_signal(signal.SIGHUP)
        until(lambda: not has_effect(), "effect removal")
        move(640, 360)
        time.sleep(1.3)  # The layer can still animate after its Wayland resource has disappeared.
        assert_alive()
        after = capture("after", "partial")
        if after.read_bytes() != baseline.read_bytes():
            if after.read_bytes() != capture("after-full", "full").read_bytes():
                raise RuntimeError("The final idle scene changes on a full redraw")
            # Output mode changes can shift final window-edge rounding by one channel level.
            # Keep the partial versus full comparison exact so it still catches stale glass.
            with Image.open(baseline) as before, Image.open(after) as final:
                if before.size != final.size or any(high > 1 for _, high in ImageChops.difference(before, final).getextrema()):
                    raise RuntimeError("The final idle scene differs from the fresh compositor")
            log("final scene differs from the fresh capture by at most one channel level")
        log(f"passed {rounds} lifecycle rounds and {resting} settle/wake cycles in {time.monotonic() - start_time:.0f}s")
    finally:
        for child in reversed(children):
            if child.poll() is None:
                child.kill()
                child.wait(timeout=5)


if __name__ == "__main__":
    run()
