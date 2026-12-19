#!/usr/bin/env python3
"""judge.py — compare what a quiet-proof run attempted with core/test/quiet/allowed.json.

Every name looked up and every connection made is attributed to the phase it happened in (phases.txt: "<epoch> <name>")
and to a host (the looked-up name, the TLS server name, the HTTP Host, or the literal address). A host is allowed only
if allowed.json lists it for this scope and the phase matches one of its phase prefixes. Prints one line per host and
exits 1 if anything was attempted that the list does not allow.
"""
import argparse
import json
import re
import sys

SINK = "10.255.0.2"


def load_phases(path):
    phases = []
    if path:
        for line in open(path, encoding="utf-8"):
            t, _, name = line.strip().partition(" ")
            if t:
                phases.append((float(t), name))
    return phases


def phase_at(phases, t):
    current = "before-start"
    for start, name in phases:
        if start <= t:
            current = name
        else:
            break
    return current


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--record", required=True)
    ap.add_argument("--allowed", required=True)
    ap.add_argument("--scope", required=True)
    ap.add_argument("--phases")
    ap.add_argument("--nft")
    a = ap.parse_args()

    phases = load_phases(a.phases)
    allowed = [e for e in json.load(open(a.allowed, encoding="utf-8"))["allowed"] if a.scope in e["scopes"]]
    rows = [json.loads(line) for line in open(a.record, encoding="utf-8") if line.strip()]

    seen = {}   # host -> {"phases": [..], "kinds": set, "count": n}
    for r in rows:
        if r["kind"] == "dns":
            host = r["name"].rstrip(".").lower()
        elif r["kind"] == "tcp":
            host = (r.get("sni") or r.get("host") or r.get("dst") or "?").split(":")[0].lower()
            if host == SINK:
                host = f"(unnamed connection to the resolved sink, port {r.get('port')})"
        elif r["kind"] == "udp":
            host = "(udp datagram; destinations in nft-seen.txt)"
        else:
            continue
        p = phase_at(phases, r["t"])
        e = seen.setdefault(host, {"phases": [], "kinds": set(), "count": 0})
        e["count"] += 1
        e["kinds"].add(r["kind"])
        if p not in e["phases"]:
            e["phases"].append(p)

    direct = []
    if a.nft:
        for m in re.finditer(r"([0-9a-f:.]+) \. (tcp|udp) \. (\d+)", open(a.nft, encoding="utf-8").read()):
            addr, proto, port = m.groups()
            if addr != SINK:
                direct.append(f"{addr} {proto}/{port}")

    def allowed_for(host, phase):
        for e in allowed:
            if re.fullmatch(e["host"], host) and any(phase.startswith(pp) for pp in e["phases"]):
                return e
        return None

    # nft can observe a packet even when the userspace recorder receives no bytes.
    # Named exceptions never authorize direct connections to literal addresses.
    bad = len(direct)
    if not any(row.get("kind") == "ready" for row in rows):
        print("FAIL: no recorder startup marker")
        bad += 1
    print(f"quiet proof, scope '{a.scope}': {len(rows)} records, {len(seen)} distinct hosts, "
          f"{len(direct)} direct-address destinations")
    for host in sorted(seen):
        e = seen[host]
        verdicts = []
        for p in e["phases"]:
            ok = allowed_for(host, p)
            verdicts.append(f"{p}={'allowed: ' + ok['why'] if ok else 'NOT ALLOWED'}")
            bad += 0 if ok else 1
        print(f"  {host}  [{'/'.join(sorted(e['kinds']))} x{e['count']}]  " + "; ".join(verdicts))
    for d in direct:
        print(f"  direct address {d} (no name was looked up for it)")
    if not seen and not direct:
        print("  nothing was attempted")
    print("RESULT: " + ("PASS" if bad == 0 else f"FAIL ({bad} unexpected contacts or missing evidence)"))
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
