import json
import os
from pathlib import Path
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from arguments import build_parser
from preferences import CONFIG, DEFAULT, check, config
from record import (HELPER, STATE, atomic, band, decide, gaming, locked, paused, seamless, state,
                    write_report)

from radio import NM, eligible, uptime
from gi.repository import Gio, GLib

UNIT = "hyprbro-roam.service"


def counters(device):
    root = Path("/sys/class/net") / device.get_iface() / "statistics"
    return sum(int((root / f).read_text()) for f in ("rx_bytes", "tx_bytes"))


def sample(previous, action, expected=None):
    if os.environ.get("HYPRBRO_NO_LIVE") == "1":
        raise ValueError("Live network access is disabled.")
    client = NM.Client.new(None)
    device, ap, profile, others = eligible(client)
    cfg = config()
    scan = device.get_last_scan()
    rows = [dict(id=a.get_path().split("/")[-1], strength=a.get_strength(),
                 band=band(a.get_frequency()), seen=a.get_last_seen()) for a in others]
    best, why = decide(ap.get_strength(), rows, cfg, gaming(), False)
    boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    context = [boot, device.get_active_connection().get_path(), ap.get_path(), client.get_dbus_name_owner()]
    same = previous.get("context") == context
    last = previous.get("attempt", -10000) if previous.get("boot") == boot else -10000
    report = dict(context=context, boot=boot, scan=scan, attempt=last, candidates=rows,
                  current=dict(strength=ap.get_strength(), band=band(ap.get_frequency())),
                  reason=why, count=0, mode="seamless" if seamless() else "reconnect")
    if not best or paused() or not 0 <= uptime() - scan / 1000 <= 30:
        if paused():
            report["reason"] = "Roaming is paused."
        elif best:
            report["reason"] = "Waiting for fresh scan results."
        return report, None
    target = best["id"]
    report.update(target=target, seen=best["seen"], count=1)
    if same and previous.get("target") == target:
        if scan == previous["scan"]:
            report["count"] = previous["count"]
        elif (0 < scan - previous["scan"] <= 360000 and best["seen"] > previous["seen"]):
            report["count"] = min(2, previous["count"] + 1)
    if report["count"] < 2:
        report["reason"] = "Waiting for the same radio to win a second scan."
        return report, None
    if uptime() - last < cfg["cooldown"]:
        report["reason"] = "The last handoff attempt is still cooling down."
        return report, None
    token = (context, target, report["mode"])
    if action == "check" or (expected and expected != token):
        return report, token if action == "check" else None
    first = counters(device)
    start = time.monotonic()
    time.sleep(0.35)
    delta = counters(device) - first
    busy = delta < 0 or delta / (time.monotonic() - start) >= 128 * 1024
    # A call, user profile edit or native roam may race the traffic sample.
    fresh = NM.Client.new(None)
    d, current, saved, candidates = eligible(fresh)
    match = next((a for a in candidates if a.get_path().split("/")[-1] == target), None)
    if (paused() or current.get_path() != ap.get_path() or saved.get_path() != profile.get_path()
            or fresh.get_dbus_name_owner() != context[3] or d.get_active_connection().get_path() != context[1] or match is None
            or d.get_last_scan() != scan or uptime() - scan / 1000 > 30
            or not decide(current.get_strength(), [dict(best, strength=match.get_strength())],
                          config(), gaming(), busy)[0]):
        report["reason"] = "The link changed or became busy. Holding this connection."
        return report, None
    if action == "confirmed" and expected != token:
        return report, None
    report["attempt"] = uptime()
    write_report(report, previous)  # Reserve cooldown before starting a fallible activation.
    if report["mode"] == "seamless":
        result = subprocess.run(["/usr/bin/pkexec", "--disable-internal-agent", HELPER, target],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=12)
        accepted = result.returncode == 0
    else:
        # Same operation as "nmcli con up ... ap ...", without addresses in argv.
        fresh.get_dbus_connection().call_sync(
            fresh.get_dbus_name_owner(), "/org/freedesktop/NetworkManager",
            "org.freedesktop.NetworkManager", "ActivateConnection",
            GLib.Variant("(ooo)", (saved.get_path(), d.get_path(), match.get_path())),
            GLib.VariantType.new("(o)"), Gio.DBusCallFlags.NONE, 8000, None)
        accepted = True
    report["reason"] = ("Handoff request accepted." if accepted else
                        "Handoff request declined. Keeping the cooldown.")
    return report, None


def panel_status():
    """Read the current panel hint without scanning, writing state, or starting a handoff."""
    if os.environ.get("HYPRBRO_NO_LIVE") == "1" or paused():
        return {}
    try:
        report = state()
        scan = report["scan"]
        age_ms = uptime() * 1000 - scan
        if not 0 <= age_ms < 30_000:
            return {}
        client = NM.Client.new(None)
        device, ap, _, candidates = eligible(client)
        active = device.get_active_connection()
        if active is None:
            return {}
        boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
        context = [boot, active.get_path(), ap.get_path(), client.get_dbus_name_owner()]
        if report.get("context") != context or device.get_last_scan() != scan or paused():
            return {}
        reason = report["reason"]
        target = report.get("target")
        observed = {row["id"] for row in report["candidates"]}
        rows = [dict(id=radio.get_path().split("/")[-1], strength=radio.get_strength(),
                     band=band(radio.get_frequency())) for radio in candidates]
        cfg = config()
        best, current_reason = decide(ap.get_strength(), rows, cfg, gaming(), False)
        stronger = bool(report["count"] >= 2 and best and best["id"] == target and target in observed)
        cooling = uptime() - report["attempt"] < cfg["cooldown"]
        if cooling:
            reason = "The last handoff attempt is still cooling down."
        elif not best:
            reason = current_reason
        fresh_ms = int(30_000 - (uptime() * 1000 - scan))
        if fresh_ms <= 0:
            return {}
        return dict(bssid=ap.get_bssid(), token=[context, target, "seamless" if seamless() else "reconnect"],
                    fresh_ms=fresh_ms,
                    stronger=stronger, can_hop=stronger and not cooling and "busy" not in reason,
                    reason=reason)
    except (KeyError, TypeError, ValueError, GLib.Error, OSError):
        return {}


def evaluate(action, expected=None):
    with locked():
        prev = state()
        try:
            report, token = sample(prev, action, expected)
        except (ValueError, GLib.Error, OSError, subprocess.TimeoutExpired) as exc:
            reason = str(exc) if type(exc) is ValueError else "Network information or handoff unavailable."
            reserved = state()
            report = {k: reserved[k] for k in ("boot", "attempt") if k in reserved}
            report["reason"] = reason
            token = None
        write_report(report, prev)
        return report["reason"], token


def main():
    args = build_parser().parse_args()
    action = args.action or "status"
    if action == "set":
        with locked():
            cfg = config()
            cfg[args.key] = args.value if args.key == "bands" else int(args.value)
            check(cfg)
            atomic(CONFIG, "".join(f"{k} = {json.dumps(v)}\n" for k, v in cfg.items()))
    elif action in ("on", "off"):
        with locked():
            marker = STATE / "roam.off"
            if action == "off":
                atomic(marker, "")
            else:
                marker.unlink(missing_ok=True)
        if os.environ.get("HYPRBRO_NO_LIVE") != "1":
            subprocess.run(["systemctl", "--user", "stop" if paused() else "start", UNIT], check=True)
    elif action == "why":
        print("\n".join(state().get("history", ["Waiting for the first roaming decision."])))
    elif action == "now":
        why, token = evaluate("check")
        print(why)
        expected = os.environ.get("HYPRBRO_ROAM_PANEL_TOKEN")
        if expected and (not token or json.loads(expected) != list(token)):
            print("The Wi-Fi link or candidate changed. Keeping the current connection.")
            return
        if token and (token[2] == "seamless" or (sys.stdin.isatty() and
                input("Reconnect to the stronger radio? Traffic may briefly stop. [y/N] ").lower() == "y")):
            print(evaluate("confirmed", token)[0])
    else:
        print("Mode:", "seamless" if seamless() else "reconnect", "(paused)" if paused() else "")
        if os.environ.get("HYPRBRO_NO_LIVE") == "1":
            return
        client = NM.Client.new(None)
        try:
            _, ap, _, others = eligible(client)
            rows = [("Current", ap)] + [("Candidate", a) for a in others]
        except ValueError as exc:
            print(str(exc))
            rows = [("Current", d.get_active_access_point()) for d in client.get_devices()
                    if isinstance(d, NM.DeviceWifi) and d.get_active_access_point()]
        for label, radio in rows:
            ssid = radio.get_ssid()
            name = (repr(ssid.get_data() if ssid else b"") + " " + radio.get_bssid()
                    if getattr(args, "show_names", False) else "")
            print(label, f"{radio.get_strength()}% at {band(radio.get_frequency())} GHz", name)



if __name__ == "__main__":
    try:
        if sys.argv[1:] == ["@panel"]:
            print(json.dumps(panel_status()))
        elif sys.argv[1:] == ["@evaluate"]:
            evaluate("auto")
        else:
            main()
    except (OSError, GLib.Error, subprocess.SubprocessError):
        sys.exit("Roam could not reach a required local service.")
    except ValueError as exc:
        sys.exit(str(exc))
