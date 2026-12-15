"""core/lib/roles.py over fake pacman local DBs in a temp dir."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
LIB = HERE.parent / "lib"
sys.path.insert(0, str(LIB))
import roles  # noqa: E402

n_ok = n_bad = 0


def check(label, cond):
    global n_ok, n_bad
    if cond:
        n_ok += 1
    else:
        n_bad += 1
        print("FAIL:", label)


def db(root, *pkgs, raw=()):
    d = Path(root) / "var/lib/pacman/local"
    d.mkdir(parents=True, exist_ok=True)
    for name, ver, prov in pkgs:
        p = d / f"{name}-{ver}"
        p.mkdir()
        body = f"%NAME%\n{name}\n\n%VERSION%\n{ver}\n\n"
        if prov:
            body += "%PROVIDES%\n" + "\n".join(prov) + "\n\n"
        body += "%DESC%\nx\n"
        (p / "desc").write_text(body)
    for i, text in enumerate(raw):
        p = d / f"raw{i}"
        p.mkdir()
        if text is not None:
            (p / "desc").write_text(text)


def cli(root, *args):
    r = subprocess.run([sys.executable, "-IB", str(LIB / "roles.py"), "--root", str(root), *args],
                       capture_output=True, text=True)
    return r.returncode, r.stdout, r.stderr


with tempfile.TemporaryDirectory() as td:
    td = Path(td)

    # pure helpers
    check("upstream epoch+pkgrel", roles.upstream("2:0.57.2-2") == "0.57.2")
    check("upstream pkgrel", roles.upstream("0.57.2-2") == "0.57.2")
    check("upstream bare", roles.upstream("0.57.2") == "0.57.2")
    check("upstream dotted pkgrel", roles.upstream("5.6.0-1.9") == "5.6.0")
    check("names stock first", roles.names("compositor") == ("hyprland", "bros-halfpipe"))
    check("names bootloader", roles.names("bootloader") == ("limine", "bros-limine"))
    check("names shell", roles.names("shell") == ("noctalia", "bros-qoopa"))
    check("role_of stock", roles.role_of("hyprland") == "compositor")
    check("role_of house", roles.role_of("bros-halfpipe") == "compositor")
    check("role_of qoopa", roles.role_of("bros-qoopa") == "shell")
    check("role_of unknown", roles.role_of("kitty") is None)
    check("protected_names", {"hyprland", "bros-halfpipe", "limine", "bros-limine", "noctalia", "bros-qoopa"}
          <= roles.protected_names() and "kitty" not in roles.protected_names())
    check("in_inventory house first",
          roles.in_inventory("compositor", {"hyprland": ("1", "x"), "bros-halfpipe": ("2", "x")})[0] == "bros-halfpipe")
    check("in_inventory none", roles.in_inventory("compositor", {"kitty": ("1", "x")}) is None)

    # stock only
    r1 = td / "stock"
    db(r1, ("hyprland", "0.57.2-2", ()), ("kitty", "0.1-1", ()))
    p = roles.provider("compositor", root=r1)
    check("stock found", p == roles.Provider("compositor", "hyprland", "0.57.2-2", "0.57.2-2", False))
    check("stock other role absent", roles.provider("bootloader", root=r1) is None)
    check("cli stock", cli(r1, "provider", "compositor") == (0, "hyprland\t0.57.2-2\t0.57.2-2\n", ""))
    check("cli stock bootloader exit 1", cli(r1, "provider", "bootloader")[:2] == (1, ""))

    # house only, versioned provide
    r2 = td / "house"
    db(r2, ("bros-halfpipe", "0.57.2-1", ("hyprland=0.57.2-2",)))
    p = roles.provider("compositor", root=r2)
    check("house found", p and p.name == "bros-halfpipe" and p.house and p.version == "0.57.2-1"
          and p.provided == "0.57.2-2")
    check("house upstream(provided)", roles.upstream(p.provided) == "0.57.2")
    check("cli house", cli(r2, "provider", "compositor") == (0, "bros-halfpipe\t0.57.2-1\t0.57.2-2\n", ""))

    # house, unversioned provide: falls back to own version; epoch form
    r3 = td / "unver"
    db(r3, ("bros-limine", "1:11.0.1-1.3", ("limine",)))
    p = roles.provider("bootloader", root=r3)
    check("unversioned provide", p and p.provided == "1:11.0.1-1.3" and roles.upstream(p.provided) == "11.0.1")
    r3b = td / "epoch"
    db(r3b, ("bros-halfpipe", "1-1", ("hyprland=1:0.57.2-2",)))
    check("epoch provide", roles.upstream(roles.provider("compositor", root=r3b).provided) == "0.57.2")

    # house that does not provide the role name is not a candidate
    r4 = td / "noprov"
    db(r4, ("bros-halfpipe", "0.57.2-1", ("hyprland-git=9",)))
    check("house without provides ignored", roles.provider("compositor", root=r4) is None)
    # prefix provide must not match
    r4b = td / "prefix"
    db(r4b, ("bros-halfpipe", "0.57.2-1", ("hyprland-extra=1",)))
    check("provides prefix not matched", roles.provider("compositor", root=r4b) is None)

    # unknown provider (AUR) ignored
    r5 = td / "aur"
    db(r5, ("hyprland-git", "0.58.r1-1", ("hyprland=0.58",)))
    check("unknown provider none", roles.provider("compositor", root=r5) is None)
    check("cli unknown provider exit 1", cli(r5, "provider", "compositor")[0] == 1)

    # both: house wins when it provides; stock wins when house does not
    r6 = td / "both"
    db(r6, ("hyprland", "0.57.2-2", ()), ("bros-halfpipe", "0.57.2-1", ("hyprland=0.57.2-2",)))
    check("both: house wins", roles.provider("compositor", root=r6).name == "bros-halfpipe")
    check("cli both", cli(r6, "provider", "compositor")[1].startswith("bros-halfpipe\t"))
    r6b = td / "both_bad"
    db(r6b, ("hyprland", "0.57.2-2", ()), ("bros-halfpipe", "0.57.2-1", ()))
    check("both, house not providing: stock", roles.provider("compositor", root=r6b).name == "hyprland")

    # shell role
    r7 = td / "shell"
    db(r7, ("bros-qoopa", "5.6.0-1.9", ("noctalia=5.6.0-1",)))
    p = roles.provider("shell", root=r7)
    check("qoopa", p and p.name == "bros-qoopa" and roles.upstream(p.provided) == "5.6.0")

    # neither / missing DB
    r8 = td / "neither"
    db(r8, ("kitty", "0.1-1", ()))
    check("neither none", roles.provider("compositor", root=r8) is None)
    check("cli neither", cli(r8, "provider", "compositor")[:2] == (1, ""))
    r9 = td / "nodb"
    r9.mkdir()
    check("missing DB none", roles.provider("compositor", root=r9) is None)
    check("missing DB installed {}", roles.installed(r9) == {})
    check("cli missing DB", cli(r9, "provider", "compositor")[:2] == (1, ""))
    check("nonexistent root", roles.provider("compositor", root=td / "nope") is None)

    # malformed desc entries are skipped; good ones still found
    r10 = td / "bad"
    db(r10, ("hyprland", "0.57.2-2", ()), raw=(None, "", "garbage\n%NAME%\n", "%NAME%\nbros-halfpipe\n",
                                               "%VERSION%\n1-1\n", "%NAME%\na\nb\n%VERSION%\n1-1\n",
                                               "\x00\xff%NAME%\n"))
    check("malformed skipped", roles.provider("compositor", root=r10).name == "hyprland")
    check("malformed not listed", set(roles.installed(r10)) == {"hyprland"})
    r11 = td / "onlybad"
    db(r11, raw=("%NAME%\nhyprland\n", "junk"))
    check("only malformed none", roles.provider("compositor", root=r11) is None)

    # fixture-root override: honored only inside the test sandbox
    saved = {k: os.environ.get(k) for k in ("HYPRBRO_PACMAN_ROOT", "HYPRBRO_TEST_SANDBOX")}
    try:
        sandbox = td / "sandbox"
        (sandbox / "fix").mkdir(parents=True)
        db(sandbox / "fix", ("bros-halfpipe", "0.57.2-1", ("hyprland=0.57.2-2",)))
        os.environ["HYPRBRO_TEST_SANDBOX"] = str(sandbox)
        os.environ["HYPRBRO_PACMAN_ROOT"] = str(sandbox / "fix")
        check("override root honored", roles.default_root() == (sandbox / "fix").resolve())
        p = roles.provider("compositor")
        check("override provider (house only)", p and p.name == "bros-halfpipe" and roles.upstream(p.provided) == "0.57.2")
        check("override: explicit root still wins", roles.provider("compositor", root=r1).name == "hyprland")
        check("override: installed() uses it", set(roles.installed()) == {"bros-halfpipe"})
        os.environ["HYPRBRO_PACMAN_ROOT"] = str(td / "stock")
        check("override outside sandbox ignored", roles.default_root() == Path("/"))
        os.environ["HYPRBRO_PACMAN_ROOT"] = str(sandbox / ".." / "stock")
        check("override with .. escape ignored", roles.default_root() == Path("/"))
        os.environ["HYPRBRO_PACMAN_ROOT"] = str(sandbox / "fix")
        del os.environ["HYPRBRO_TEST_SANDBOX"]
        check("override without sandbox ignored", roles.default_root() == Path("/"))
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    # CLI usage errors
    check("cli bad role", cli(r1, "provider", "nonsense")[0] == 2)
    check("cli no args", cli(r1)[0] == 2)
    check("cli bad verb", cli(r1, "version", "compositor")[0] == 2)

print(f"t_roles: {n_ok} passed, {n_bad} failed")
sys.exit(1 if n_bad else 0)
