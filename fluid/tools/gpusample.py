#!/usr/bin/env python3
"""Per-process Intel GPU (render engine) busy % from DRM fdinfo, plus whole-GPU busy from RC6.
usage: gpusample.py SECONDS [label]"""
import os, sys, time, glob

GT = "/sys/class/drm/card1/gt/gt0"

def read(p):
    try:
        with open(p) as f: return f.read()
    except OSError: return ""

def clients():
    """{(pid, client_id): (comm, {engine: ns})} for i915 clients."""
    res = {}
    for pdir in glob.glob("/proc/[0-9]*"):
        pid = int(pdir[6:])
        try: fds = os.listdir(pdir + "/fd")
        except OSError: continue
        seen = set()
        for fd in fds:
            try: tgt = os.readlink(f"{pdir}/fd/{fd}")
            except OSError: continue
            if not tgt.startswith("/dev/dri/"): continue
            info = read(f"{pdir}/fdinfo/{fd}")
            if "drm-driver:\ti915" not in info: continue
            kv = {}
            for line in info.splitlines():
                if ":" in line:
                    k, v = line.split(":", 1); kv[k.strip()] = v.strip()
            cid = kv.get("drm-client-id")
            if cid in seen: continue
            seen.add(cid)
            eng = {k[len("drm-engine-"):]: int(v.split()[0]) for k, v in kv.items()
                   if k.startswith("drm-engine-") and not k.startswith("drm-engine-capacity") and v.split()[0].isdigit()}
            comm = read(f"{pdir}/comm").strip()
            res[(pid, cid)] = (comm, eng)
    return res

RAPL = {"pkg": "/sys/class/powercap/intel-rapl:0", "cpu": "/sys/class/powercap/intel-rapl:0:0", "gpu": "/sys/class/powercap/intel-rapl:0:1"}
def energy():
    out = {}
    for k, d in RAPL.items():
        try: out[k] = (int(read(d + "/energy_uj")), int(read(d + "/max_energy_range_uj")))
        except ValueError: pass
    return out

def cpu_ticks(pid):
    s = read(f"/proc/{pid}/stat")
    if not s: return None
    f = s.rsplit(")", 1)[1].split()
    return int(f[11]) + int(f[12])

def main():
    secs = float(sys.argv[1]) if len(sys.argv) > 1 else 10
    label = sys.argv[2] if len(sys.argv) > 2 else ""
    hz = os.sysconf("SC_CLK_TCK")
    a = clients(); en0 = energy(); rc0 = int(read(GT + "/rc6_residency_ms") or 0); t0 = time.monotonic()
    pids = {p for p, _ in a}
    cpu0 = {p: cpu_ticks(p) for p in pids}
    dl0 = {}
    for pdir in glob.glob("/proc/[0-9]*"):
        if read(pdir + "/comm").strip().startswith("DisplayLinkMana"):
            dl0[int(pdir[6:])] = cpu_ticks(int(pdir[6:]))
    freqs = []
    end = t0 + secs
    while time.monotonic() < end:
        time.sleep(0.25)
        try: freqs.append(int(read(GT + "/rps_act_freq_mhz")))
        except ValueError: pass
    b = clients(); en1 = energy(); rc1 = int(read(GT + "/rc6_residency_ms") or 0); t1 = time.monotonic()
    dt = t1 - t0
    busy = max(0.0, 100.0 * (1 - (rc1 - rc0) / 1000.0 / dt))
    rows = []
    for key, (comm, eng) in b.items():
        if key not in a: continue
        e0 = a[key][1]
        r = (eng.get("render", 0) - e0.get("render", 0)) / 1e9 / dt * 100
        c = (eng.get("copy", 0) - e0.get("copy", 0)) / 1e9 / dt * 100
        v = (eng.get("video", 0) - e0.get("video", 0) + eng.get("video-enhance", 0) - e0.get("video-enhance", 0)) / 1e9 / dt * 100
        rows.append((r, c, v, key[0], comm))
    agg = {}
    for r, c, v, pid, comm in rows:
        x = agg.setdefault((pid, comm), [0, 0, 0]); x[0] += r; x[1] += c; x[2] += v
    watts = {}
    for k in en0:
        if k in en1:
            de = en1[k][0] - en0[k][0]
            if de < 0: de += en0[k][1]
            watts[k] = de / 1e6 / dt
    pw = "  ".join(f"{k} {v:.2f} W" for k, v in watts.items())
    print(f"== {label}  {dt:.1f}s  GPU awake (1-RC6) {busy:.1f}%  avg freq {sum(freqs)/max(1,len(freqs)):.0f} MHz  |  {pw}")
    tot = 0
    for (pid, comm), (r, c, v) in sorted(agg.items(), key=lambda kv: -kv[1][0]):
        tot += r
        if r + c + v < 0.05: continue
        c1 = cpu_ticks(pid); cpu = (c1 - cpu0[pid]) / hz / dt * 100 if c1 is not None and cpu0.get(pid) is not None else float('nan')
        print(f"   {comm:<18} pid {pid:<7} render {r:5.1f}%  copy {c:4.1f}%  video {v:4.1f}%  cpu {cpu:5.1f}%")
    print(f"   sum of render-engine time: {tot:.1f}%")
    for pid, c0 in dl0.items():
        c1 = cpu_ticks(pid)
        if c0 is not None and c1 is not None:
            print(f"   DisplayLinkManager cpu {(c1 - c0) / hz / dt * 100:.1f}%")

main()
