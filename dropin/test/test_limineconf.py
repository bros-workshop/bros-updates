#!/usr/bin/env python3
"""Tests for lib/limineconf.py: apply/remove round trips, idempotency, refusal cases."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import os
import sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
import limineconf as lc  # noqa: E402

fails = 0


def check(name, cond):
    global fails
    print(("ok   " if cond else "FAIL ") + name)
    fails += 0 if cond else 1


orig = open(os.path.join(HERE, "fixtures", "cachyos-limine.conf")).read()
block = open(sys.argv[1]).read() if len(sys.argv) > 1 else (lc.BEGIN + "\nwallpaper: boot():/hyprbro/w.png\n"
                                                            "backdrop: 0b0d12\ninterface_branding_colour: 38d9de\n"
                                                            "term_background: 600b0d12\n" + lc.END + "\n")
new = lc.apply(orig, block)
lc.verify(orig, new, expect_block=True)
check("apply keeps the entries section byte-identical", lc.split(new)[1] == lc.split(orig)[1])
check("apply comments out replaced globals", lc.MARK + "backdrop: 1a1b26" in new and lc.MARK + "interface_branding_color: 2" in new)
check("apply leaves unrelated globals alone", "\ntimeout: 5\n" in new and "\ndefault_entry: 2\n" in new)
check("exactly one active backdrop", len(lc.active_globals(new)["backdrop"]) == 1)
again = lc.apply(new, block)
check("apply is idempotent", again == new)
back = lc.remove(new)
check("remove restores the original exactly", back == orig)
check("remove on an unmanaged file is a no-op", lc.remove(orig) == orig)
check("entries counted (incl. snapshot tree)", len(lc.entries(orig)) == 6)
try:
    lc.verify(orig, orig.replace("initramfs-linux-cachyos#bbbb", "initramfs-linux-cachyos#XXXX"))
    check("verify refuses a changed entry", False)
except ValueError:
    check("verify refuses a changed entry", True)
try:
    lc.apply(orig, lc.BEGIN + "\nnot_an_option: 1\n" + lc.END + "\n")
    check("apply refuses unknown options", False)
except ValueError:
    check("apply refuses unknown options", True)
try:
    lc.remove(lc.BEGIN + "\nbackdrop: 000000\n" + orig)
    check("refuses a block without end marker", False)
except ValueError:
    check("refuses a block without end marker", True)
# a later limine-entry-tool run rewrites entries: our block must still apply cleanly afterwards
rewritten = new.replace("#bbbb", "#9999").replace("7.3.5-2-cachyos", "7.3.6-1-cachyos")
check("block survives an entry rewrite", lc.managed(rewritten) and lc.remove(rewritten) == orig.replace("#bbbb", "#9999").replace("7.3.5-2-cachyos", "7.3.6-1-cachyos"))
# the startup menu: skipped by default, but a wait typed into the file by hand is kept
sys.path.insert(0, os.path.join(HERE, "..", "limine"))
import gen_limine  # noqa: E402
skip = lc.BEGIN + "\nbackdrop: 0b0d12\n%s\n" + lc.END + "\n"
for wait, choice, active in (("5", None, {"timeout": ["timeout: 5"], "skip_menu": ["skip_menu: yes"]}),
                             ("4", None, {"timeout": ["timeout: 4"], "skip_menu": ["skip_menu: yes"]}),
                             ("12", None, {"timeout": ["timeout: 12"]}), ("no", None, {"timeout": ["timeout: no"]}),
                             ("12", 0, {"timeout": ["timeout: 4"], "skip_menu": ["skip_menu: always"]}),
                             ("5", 10, {"timeout": ["timeout: 10"]}), ("5", -1, {"timeout": ["timeout: no"]})):
    mine = orig.replace("timeout: 5\n", "timeout: %s\n" % wait)
    out = lc.apply(mine, skip % "\n".join(gen_limine.menu_wait(choice)))
    got = lc.active_globals(out)
    check("startup menu: file says %s, setting says %s" % (wait, choice),
          {k: got[k] for k in ("timeout", "skip_menu") if k in got} == active and lc.remove(out) == mine)
# ---------------------------------------------------------------- the real machine's file (round 2 bugs)
import subprocess, tempfile
real = lc.read_text(os.path.join(HERE, "fixtures", "real-cachyos-limine.conf"))
gen_dir = tempfile.mkdtemp(prefix="dropin-t-")
subprocess.run([sys.executable, os.path.join(HERE, "..", "limine", "gen_limine.py"), gen_dir, "--deck", "/nonexistent",
                "--size", "1920x1080"], check=True, capture_output=True)
rblock = lc.read_text(os.path.join(gen_dir, "limine-block.conf")).replace("@WALLPAPER_HASH@", "0" * 128)
rnew = lc.apply(real, rblock)
try:
    lc.verify(real, rnew, expect_block=True)
    check("real file: a global `comment:` and other keys we do not set are accepted", True)
except ValueError as e:
    check("real file: a global `comment:` and other keys we do not set are accepted (%s)" % e, False)
check("real file: entries byte-identical", lc.split(rnew)[1] == lc.split(real)[1])
check("real file: `comment: machine-id=...` still active and right above /+CachyOS",
      "\ncomment: machine-id=0123456789abcdef0123456789abcdef\n/+CachyOS\n" in rnew)
cf = lc.conflicts(real, rblock)
check("real file: third-party theme lines reported as conflicts (%d)" % len(cf),
      "wallpaper: boot():/limine-splash.png" in cf and "interface_branding:" in cf and any(c.startswith("term_palette:") for c in cf))
check("real file: exactly one active wallpaper (ours)", lc.active_globals(rnew)["wallpaper"] == [
      ln for ln in rblock.splitlines() if ln.startswith("wallpaper:")])
check("real file: timeout/default_entry/remember_last_entry untouched",
      all(x in lc.split(rnew)[0] for x in ["timeout: 5\n", "default_entry: 2\n", "remember_last_entry: yes\n"]))
check("real file: remove restores it byte for byte", lc.remove(rnew) == real)
# the drawn menu's pictures: one line per screen size, all of them ours
looks = [ln for ln in rblock.splitlines() if ln.startswith("bros_look: ")]
check("two pictures of the drawn menu, the larger first, both files made", [ln.split("#")[0] for ln in looks] == [
      "bros_look: boot():/hyprbro/look-%s.gz" % size for size in ("1920x1080", "800x600")]
      and all(os.path.isfile(os.path.join(gen_dir, ln.split("#")[0].rsplit("/", 1)[1])) for ln in looks))
check("real file: both stay active", lc.active_globals(rnew)["bros_look"] == looks)
stray = real.replace("timeout: 5\n", "timeout: 5\nbros_look: boot():/other.gz\n")
snew = lc.apply(stray, rblock)
lc.verify(stray, snew, expect_block=True)
check("one from outside is commented out and comes back", lc.active_globals(snew)["bros_look"] == looks and lc.remove(snew) == stray)
try:
    lc.verify(stray, snew.replace(lc.MARK + "bros_look:", "bros_look:"), expect_block=True)
    check("verify refuses one more than our block has", False)
except ValueError:
    check("verify refuses one more than our block has", True)
plain = dict(gen_limine.load_deck("/nonexistent", include_local=False))
for limine in ({"style": "minimal"}, {"wallpaper": False}):
    plain["dropin"] = dict(plain["dropin"], limine=limine)
    plain_dir = tempfile.mkdtemp(prefix="dropin-t-")
    _, files = gen_limine.build(plain_dir, plain, (800, 600), "boot():/hyprbro/w.png", "boot():/hyprbro/f.bin")
    check("%s: the text menu" % limine, not any(f.startswith("look-") for f in files)
          and "bros_look" not in lc.read_text(os.path.join(plain_dir, "limine-block.conf")))
crlf = real.replace("\n", "\r\n")
cnew = lc.apply(crlf, rblock)
lc.verify(crlf, cnew, expect_block=True)
check("CRLF file stays CRLF everywhere", "\n" not in cnew.replace("\r\n", "") and lc.remove(cnew) == crlf)
dup = real.replace("wallpaper: boot():/limine-splash.png\n", "wallpaper: boot():/limine-splash.png\nwallpaper: boot():/other.png\n")
dnew = lc.apply(dup, rblock)
lc.verify(dup, dnew, expect_block=True)
check("two pre-existing wallpapers: both commented out, ours is the only active one",
      len(lc.active_globals(dnew)["wallpaper"]) == 1 and lc.remove(dnew) == dup)
fut = real.replace("timeout: 5\n", "timeout: 5\nsome_future_option: yes\n")
lc.verify(fut, lc.apply(fut, rblock), expect_block=True)
check("an unknown (future) global option already in the file is left alone", True)
bad = real.replace("# CachyOS Limine theme", "# CachyOS Limine th\udce9me")
bnew = lc.apply(bad, rblock)
check("a non-UTF-8 byte in a comment survives apply + remove", lc.remove(bnew) == bad)
# file I/O through the CLI exactly as install-root calls it
src = os.path.join(gen_dir, "limine.conf"); out = os.path.join(gen_dir, "limine.conf.new"); back = os.path.join(gen_dir, "back.conf")
with open(src, "wb") as f:
    f.write(crlf.encode("utf-8", "surrogateescape"))
bf = os.path.join(gen_dir, "block.conf")
lc.write_text(bf, rblock)
r1 = subprocess.run([sys.executable, os.path.join(HERE, "..", "lib", "limineconf.py"), "apply", src, bf, out], capture_output=True, text=True)
r2 = subprocess.run([sys.executable, os.path.join(HERE, "..", "lib", "limineconf.py"), "remove", out, back], capture_output=True, text=True)
check("CLI apply + remove on a CRLF file under LANG=C round-trips the bytes",
      r1.returncode == 0 and r2.returncode == 0 and open(back, "rb").read() == open(src, "rb").read())
print("%d failure(s)" % fails)
sys.exit(1 if fails else 0)
