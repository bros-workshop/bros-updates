"""Check inherited snapshot paths, shell setup, and persisted Lingo paths."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import tempfile

REPO = Path(__file__).resolve().parents[2]


def output(argv, env):
    return subprocess.run(argv, env=env, text=True, capture_output=True, check=True).stdout.strip()


def check():
    with tempfile.TemporaryDirectory(prefix="shell-root-") as directory:
        base = Path(directory)
        home = base / "home"
        home.mkdir()
        release = home / ".local/lib/hyprbro/release"
        old = release / "0123456789ab"
        new = release / "tree-fedcba987654"
        current = release / "current"
        standalone = base / "fixture/release/111111111111"
        for label, root in (("old", old), ("new", new), ("standalone", standalone)):
            (root / "bin").mkdir(parents=True)
            (root / "core/lib").mkdir(parents=True)
            shutil.copy2(REPO / "bin/bro", root / "bin/bro")
            shutil.copy2(REPO / "core/lib/release-path.sh", root / "core/lib/release-path.sh")
            (root / "lingo").symlink_to(REPO / "lingo", target_is_directory=True)
            (root / "VERSION").write_text(f"{label}\n")
        current.symlink_to(old.name, target_is_directory=True)
        launcher = home / ".local/bin"
        launcher.mkdir(parents=True)
        (launcher / "bro").symlink_to(current / "bin/bro")
        env = {"HOME": str(home), "PATH": f"{launcher}:/usr/bin:/bin", "LANG": "C.UTF-8",
               "TERM": "dumb", "HYPRBRO_NO_LIVE": "1"}
        for name, path in (("CONFIG_HOME", ".config"), ("DATA_HOME", ".local/share"),
                           ("STATE_HOME", ".local/state"), ("CACHE_HOME", ".cache"), ("RUNTIME_DIR", ".run")):
            env[f"XDG_{name}"] = str(home / path)
            (home / path).mkdir(parents=True, exist_ok=True, mode=0o700)

        assert output(["bro", "--root-path"], env) == str(current)
        assert "BrOS old" in output(["bro", "--version"], env | {"HYPRBRO_ROOT": str(old)})
        current.unlink()
        current.symlink_to(new.name, target_is_directory=True)
        inherited = env | {"HYPRBRO_ROOT": str(old)}
        assert "BrOS new" in output(["bro", "--version"], inherited)
        assert output(["bro", "--root-path"], env | {"HYPRBRO_ROOT": str(new)}) == str(current)
        assert output(["bro", "--root-path"], env | {"HYPRBRO_ROOT": str(REPO)}) == str(REPO)
        assert output(["bro", "--root-path"], env | {"HYPRBRO_ROOT": str(standalone)}) == str(standalone)
        stage = inherited | {"HYPRBRO_STAGED_UPDATE": "1", "HYPRBRO_INSTALL_LOCKED": "1"}
        assert "BrOS old" in output(["bro", "--version"], stage)
        assert output(["bro", "--root-path"], inherited | {"HYPRBRO_INSTALL_LOCKED": "1"}) == str(current)

        py = ["python3", "-I", "-S", "-c",
              f"import sys; sys.path.insert(0, {str(REPO / 'lingo/lib')!r}); "
              "from lingo import env, brot; print(env.ROOT); print(brot.kitty_conf()); "
              "print(brot.launch_command('/bin/zsh'))"]
        profile = output(py, stage)
        assert profile.splitlines()[0] == str(old)
        assert f"env HYPRBRO_ROOT={current}" in profile
        assert f"watcher {current}/lingo/term/kitty_watcher.py" in profile
        assert f"ZDOTDIR={current}/lingo/shell/zsh/term" in profile
        assert str(old) not in "\n".join(profile.splitlines()[1:])

        shutil.rmtree(old)
        assert output(["bro", "--root-path"], inherited) == str(current)
        snippet_dir = REPO / "lingo/shell"
        cases = {
            "bash": (["--noprofile", "--norc", "-ic"], snippet_dir / "bash/bro.bash"),
            "fish": (["--no-config", "-ic"], snippet_dir / "fish/hyprbro-lingo.fish"),
            "zsh": (["-f", "-ic"], snippet_dir / "zsh/bro.zsh"),
        }
        for shell, (flags, snippet) in cases.items():
            if not shutil.which(shell, path=env["PATH"]):
                continue
            command = f'source {shlex.quote(str(snippet))}; printf "%s\\n" "$HYPRBRO_ROOT"'
            if shell == "fish":
                # Ordinary Fish repairs an inherited stale path. Opt in to test the terminal setup too.
                assert output([shell, *flags, command], inherited) == str(current)
                command = "set -g hyprbro_lingo_everywhere 1; " + command
            for requested, expected in ((None, current), (old, current), (new, current), (REPO, REPO)):
                shell_env = env if requested is None else env | {"HYPRBRO_ROOT": str(requested)}
                assert output([shell, *flags, command], shell_env) == str(expected), (shell, requested)

            generated = base / shell
            generated.write_text(output([str(REPO / "bin/bro"), "lingo", "gen", shell],
                                        env | {"HYPRBRO_ROOT": str(REPO)}) + "\n")
            command = f"source {shlex.quote(str(generated))}; _bro_root"
            if shell == "fish":
                command = f"source {shlex.quote(str(generated))}; __bro_root"
            elif shell == "zsh":
                command = "compdef() { :; }; " + command
            assert output([shell, *flags, command], inherited) == str(current), shell
        echo_root = 'printf "%s\\n" "$HYPRBRO_ROOT"'
        assert output(["bash", "--rcfile", str(snippet_dir / "bash/term.bashrc"), "-ic", echo_root],
                      inherited) == str(current)
        if shutil.which("zsh", path=env["PATH"]):
            assert output(["zsh", "-ic", echo_root],
                          inherited | {"ZDOTDIR": str(snippet_dir / "zsh/term")}) == str(current)
        current.unlink()
        current.symlink_to("ffffffffffff", target_is_directory=True)
        assert output([str(new / "bin/bro"), "--root-path"], env | {"HYPRBRO_ROOT": str(new)}) == str(new)
    print("stable release roots: dispatch, pinned staging, generated paths, interactive shells and completions passed")


if __name__ == "__main__":
    check()
