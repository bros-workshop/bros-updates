#!/usr/bin/python3 -IB
"""CUPS raster filter. Fail closed if user namespaces or bubblewrap are unavailable.

Installed once under each name below. The driver sees its own programs, the printer's description and the page, and nothing else.
"""
import os
from pathlib import Path
import pwd
import re
import sys

PROGRAMS = {"bros-hp": "/hpcups", "bros-brlaser": "/filters/rastertobrlaser", "bros-epson": "/filters/epson-escpr-wrapper"}


def command(name, args, driver="bros-hp"):
    offline = re.fullmatch(r"[A-Za-z0-9-]{1,50}-local-[a-f0-9]{16}", name)
    if len(args) != 5 or not (offline or driver == "bros-hp" and re.fullmatch(r"HP-DeskJet-[0-9]{4}-Official-[0-9a-f]{24}", name)):
        raise ValueError
    root = "/usr/share/bros-print/pack" if offline else "/var/lib/bros-official/" + name
    ppd = "/etc/cups/ppd/" + name + ".ppd" if offline else root + "/driver.ppd"
    program = PROGRAMS[driver]
    shown = "/" + program.split("/")[1]
    # Epson's program asks CUPS for the description by the queue's name, which it reads from its own, and starts its second half in a shell.
    extra = ["--ro-bind", ppd, f"/etc/cups/ppd/{name}.ppd", "--ro-bind", "/usr/bin/sh", "/bin/sh",
             "--argv0", name] if driver == "bros-epson" else []
    return ["/usr/bin/bwrap", "--die-with-parent", "--new-session", "--unshare-all",
            "--hostname", "localhost", "--cap-drop", "ALL", "--clearenv", "--ro-bind", "/usr/lib", "/usr/lib",
            "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib", "/lib64",
            "--dev", "/dev", "--tmpfs", "/tmp", "--ro-bind", root + shown, shown,
            "--ro-bind", ppd, "/driver.ppd", "--setenv", "PPD", "/driver.ppd",
            "--setenv", "PRINTER", name, *extra, "--", program, args[0], "cups", "Document", *args[3:]]


if __name__ == "__main__":
    if os.geteuid() == 0 or os.geteuid() != pwd.getpwnam("cups").pw_uid or len(sys.argv) != 6:
        raise SystemExit(1)
    cmd = command(os.environ["PRINTER"], sys.argv[1:], Path(sys.argv[0]).name)
    os.execve(cmd[0], cmd, {})
