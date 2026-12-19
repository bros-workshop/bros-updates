#!/usr/bin/python3 -IB
"""CUPS raster filter. Fail closed if user namespaces or bubblewrap are unavailable."""
import os
import pwd
import re
import sys


def command(name, args):
    offline = re.fullmatch(r"[A-Za-z0-9-]{1,50}-local-[a-f0-9]{16}", name)
    if len(args) != 5 or not (offline or re.fullmatch(r"HP-DeskJet-[0-9]{4}-Official-[0-9a-f]{24}", name)):
        raise ValueError
    root = "/usr/share/bros-print/pack" if offline else "/var/lib/bros-official/" + name
    ppd = "/etc/cups/ppd/" + name + ".ppd" if offline else root + "/driver.ppd"
    return ["/usr/bin/bwrap", "--die-with-parent", "--new-session", "--unshare-all",
            "--cap-drop", "ALL", "--clearenv", "--ro-bind", "/usr/lib", "/usr/lib",
            "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib", "/lib64",
            "--dev", "/dev", "--tmpfs", "/tmp", "--ro-bind", root + "/hpcups", "/hpcups",
            "--ro-bind", ppd, "/driver.ppd", "--setenv", "PPD", "/driver.ppd",
            "--setenv", "PRINTER", name, "--", "/hpcups", args[0], "cups", "Document", *args[3:]]


if __name__ == "__main__":
    if os.geteuid() == 0 or os.geteuid() != pwd.getpwnam("cups").pw_uid or len(sys.argv) != 6:
        raise SystemExit(1)
    cmd = command(os.environ["PRINTER"], sys.argv[1:])
    os.execve(cmd[0], cmd, {})
