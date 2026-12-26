"""Prime the real renderers without opening a display or starting any services.

bro-session starts this once per login at idle CPU and disk priority. With a
warm cache each step only loads saved programs; a driver or BrOS update makes
the next login rebuild them here instead of on the first effect.
"""
import ctypes as C
import os
from pathlib import Path
import subprocess
import sys
import time
import zlib

ROOT = Path(__file__).resolve().parents[2]
LIB = Path(os.environ.get("HYPRBRO_LIB", Path.home() / ".local/lib/hyprbro"))
DATA = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "hyprbro"
SETTLE = 20          # seconds: let the bar, wallpaper and first windows start first
UNUSED = 30 * 86400  # gl_program.h refreshes a used file's mtime weekly
LOW_BATTERY = 20     # percent, while discharging
MIN_FREE = 128 << 20


def cache_disabled(env=os.environ):
    """The drivers' own switches, as core/lib/gl_program.h reads them."""
    if env.get("__GL_SHADER_DISK_CACHE") == "0":
        return True
    return any(env.get(name, "").lower() in ("1", "true", "y", "yes")
               for name in ("MESA_SHADER_CACHE_DISABLE", "MESA_GLSL_CACHE_DISABLE"))


def cache_dirs(env=os.environ):
    """Every folder gl_program.h can choose: NVIDIA's or Mesa's cache path, else XDG."""
    xdg = env.get("XDG_CACHE_HOME", "")
    if not xdg.startswith("/"):
        xdg = str(Path.home() / ".cache")
    bases = [env.get("__GL_SHADER_DISK_CACHE_PATH", ""), env.get("MESA_SHADER_CACHE_DIR", ""), xdg]
    return list(dict.fromkeys(Path(b) / "hyprbro/programs-v2" for b in bases if b.startswith("/")))


def prune(env=os.environ, now=None):
    """Drop programs from older drivers and sources, half-written files, and the
    first Drip-only cache."""
    now = time.time() if now is None else now
    xdg = env.get("XDG_CACHE_HOME", "")
    old = Path(xdg if xdg.startswith("/") else Path.home() / ".cache") / "hyprbro/drip/programs-v1"
    for folder, keep in [(d, None) for d in cache_dirs(env)] + [(old, 0)]:
        try:
            entries = list(os.scandir(folder))
        except OSError:
            continue
        for entry in entries:
            try:
                if not entry.is_file(follow_symlinks=False):
                    continue
                limit = UNUSED if entry.name.endswith(".bin") else 86400
                if keep == 0 or now - entry.stat(follow_symlinks=False).st_mtime >= limit:
                    os.unlink(entry.path)
            except OSError:
                pass
        if keep == 0:
            try:
                folder.rmdir()
            except OSError:
                pass


def low_battery(root=Path("/sys/class/power_supply")):
    try:
        supplies = list(root.iterdir())
    except OSError:
        return False
    for supply in supplies:
        try:
            if ((supply / "type").read_text().strip() == "Battery" and
                    (supply / "status").read_text().strip() == "Discharging" and
                    int((supply / "capacity").read_text()) < LOW_BATTERY):
                return True
        except (OSError, ValueError):
            continue
    return False


def disk_low(env=os.environ):
    for folder in cache_dirs(env)[-1:]:
        probe = folder
        while not probe.exists() and probe != probe.parent:
            probe = probe.parent
        try:
            disk = os.statvfs(probe)
        except OSError:
            return True
        return disk.f_bavail * disk.f_frsize < MIN_FREE
    return True


def figure():
    sys.path.insert(0, str(ROOT / "bruddy/src"))
    from figure import Renderer, evaluate

    worker = Renderer()
    worker.open()
    try:
        pose = evaluate(0., "stand", 0, 1.)
        view = (C.c_float * 6)(32, 48, 1, 0, 0, 0)
        wear = (C.c_float * 96)()  # no costume
        pixels = (C.c_uint32 * (64 * 64))()

        def draw():
            return worker.gl.figure_draw(worker.handle, pose, view, wear, 64, 64, pixels, None)
        failed = not draw()
        if not failed:  # in his top hat he has a program of his own, and a Deck can bring the hat at any time
            worker.close()
            worker.hat = True
            worker.open()
            failed = not draw()
        # Drawing leaves this kind of context current, and it's the kind Studio has.
        return failed or glass("glass") or glass("neon")
    finally:
        worker.close()


def glass(face):
    """The glass behind Studio's, Toggles' and Hardware's pages, plain or with Privacy's neon shield: the driver keeps
    programs by their text, so link the very text Qt takes from the baked files. True when that failed."""
    gl = C.CDLL("libGL.so.1")
    program, linked = gl.glCreateProgram(), C.c_int()
    for kind, name in ((0x8B31, "glass.vert"), (0x8B30, face + ".frag")):  # GL_VERTEX_SHADER, GL_FRAGMENT_SHADER
        baked = zlib.decompress((ROOT / f"studio/ui/adaptive/{name}.qsb").read_bytes()[4:])
        start = baked.index(b"#version 150\n")  # what Qt picks on a desktop driver; its length is in front
        text = C.c_char_p(baked[start:start + int.from_bytes(baked[start - 4:start], "big")])
        shader = gl.glCreateShader(kind)
        gl.glShaderSource(shader, 1, C.byref(text), None)
        gl.glCompileShader(shader)
        gl.glAttachShader(program, shader)
    gl.glBindAttribLocation(program, 0, b"qt_Vertex")
    gl.glBindAttribLocation(program, 1, b"qt_MultiTexCoord0")
    gl.glLinkProgram(program)
    gl.glGetProgramiv(program, 0x8B82, C.byref(linked))  # GL_LINK_STATUS
    gl.glUseProgram(program)
    gl.glDrawArrays(5, 0, 4)  # GL_TRIANGLE_STRIP
    gl.glFinish()
    return not linked.value


def warm():
    # Keep the user's Mesa and NVIDIA cache and GPU selection variables.
    # Serial children bound memory and isolate driver failures. EOF stops the
    # crystal after its alpha check, preserving the first wake of the day.
    env = dict(os.environ, HYPRBRO_ROOT=str(ROOT))
    for key in ("WAYLAND_DISPLAY", "DISPLAY"):
        env.pop(key, None)
    commands = [
        [DATA / "drip/preview-harness", "--warm-shaders"],
        [LIB / "bigbro/crystal"],
        [sys.executable, "-IB", __file__, "--figure"] if (LIB / "bruddy/figure.so").is_file() else [],
        [LIB / "bouncer/bouncer", "render-test", "--size", "320x180", "--scale", "1", "--out", ":warm:"],
    ]
    for name in ("plasma", "starfield", "burnout", "nightmarket", "glitch"):
        commands.append([LIB / "zone/hyprbro-zone", "render", name, "--size", "160x90", "--out", ":warm:"])
    failed = False
    for command in commands:
        if command and os.access(command[0], os.X_OK):
            try:
                result = subprocess.run(command, env=env, check=True, timeout=90, stdin=subprocess.DEVNULL,
                                        stdout=subprocess.PIPE)
                # llvmpipe only saves the second Prism specialization in
                # a fresh process. A second pass uses the linked binaries.
                if result.stdout.startswith(b"llvmpipe") and "render-test" in command:
                    subprocess.run(command, env=env, check=True, timeout=90, stdin=subprocess.DEVNULL,
                                   stdout=subprocess.DEVNULL)
            except (OSError, subprocess.SubprocessError) as exc:
                print(f"Could not warm graphics for {Path(command[0]).name}: {exc}", file=sys.stderr)
                failed = True
    return failed


def main():
    prune()
    if cache_disabled() or disk_low():
        return 0
    time.sleep(SETTLE)
    if low_battery():
        return 0
    return warm()


if __name__ == "__main__":
    sys.exit(figure() if sys.argv[1:] == ["--figure"] else main())
