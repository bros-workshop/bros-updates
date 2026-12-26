"""cputime.py N CMD...: run CMD N times and print the least processor time one run took, in milliseconds.

Speed limits in the tests count this instead of the clock: a computer busy with other work makes a command wait,
but the command still does the same amount of work."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import resource
import subprocess
import sys


def spent():
    r = resource.getrusage(resource.RUSAGE_CHILDREN)
    return r.ru_utime + r.ru_stime


least = None
for _ in range(int(sys.argv[1])):
    before = spent()
    subprocess.run(sys.argv[2:], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    took = spent() - before
    least = took if least is None else min(least, took)
print(round(least * 1000))
