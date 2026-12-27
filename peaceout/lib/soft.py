"""Peace Out's soft restart, from the sentence or the menu. Never run as root."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from work import freeze

HELPER = Path("/usr/lib/hyprbro/soft-restart/soft_restart.py")


def network_info(*args):
    return subprocess.check_output(args, text=True, timeout=3, env={"PATH": "/usr/bin", "LANG": "C"})


def wifi_problem(profile):
    key = profile.get("802-11-wireless-security.key-mgmt", "")
    if key not in ("", "owe", "sae", "wpa-psk"):
        return "BrOS cannot verify that Wi-Fi can reconnect before sign-in. You may need to reconnect after sign-in."
    if key in ("sae", "wpa-psk"):
        flags = profile.get("802-11-wireless-security.psk-flags", "").split(" ")[0]
        if flags in ("1", "3"):
            return "Your keyring unlocks Wi-Fi after sign-in. Finish online work or switch to a cable first."
        if flags != "0":
            return "Wi-Fi may ask for a password after sign-in. Finish online work or switch to a cable first."
    if profile.get("connection.permissions", "") or profile.get("connection.autoconnect") != "yes":
        return "Wi-Fi cannot reconnect automatically before sign-in. Finish online work or switch to a cable first."
    return ""


def network_problem():
    # Request metadata only. Never fetch a password.
    for line in network_info("nmcli", "-t", "-f", "TYPE,UUID", "connection", "show", "--active").splitlines():
        kind, uuid = line.split(":", 1)
        if kind in ("loopback", "802-3-ethernet", "ethernet"):
            continue
        if kind not in ("802-11-wireless", "wifi"):
            return "A VPN or another special connection is active. You may need to reconnect it."
        fields = "connection.permissions,connection.autoconnect,802-11-wireless-security.key-mgmt,802-11-wireless-security.psk-flags"
        data = network_info("nmcli", "-t", "-m", "multiline", "-f", fields, "connection", "show", "uuid", uuid)
        problem = wifi_problem(dict(row.split(":", 1) for row in data.splitlines()))
        if problem:
            return problem
    return ""


def clients(notices=None):
    rows = json.loads(subprocess.check_output(["hyprctl", "-j", "clients"], timeout=2))
    if not isinstance(rows, list):
        raise ValueError("Cannot check open windows. Stay signed in and try again.")
    addresses = []
    rules = json.loads(Path(__file__).with_name("soft-warnings.json").read_text()) if notices is not None else {}
    for row in rows:
        if row.get("mapped", True) is False:
            continue
        if not re.fullmatch("0x[0-9a-fA-F]+", row["address"]):
            raise ValueError("Cannot identify an open window. Close it and try again.")
        if notices is not None:
            for name in (row.get("class"), row.get("initialClass")):
                note = rules.get((name or "").lower())
                if note and note not in notices:
                    notices.append(note)
        addresses.append(row["address"])
    return addresses


def close_apps():
    for address in clients():
        reply = subprocess.check_output(
            ["hyprctl", "dispatch", f'hl.dsp.window.close({{ window = "address:{address}" }})'],
            text=True, timeout=2)
        if "error" in reply.lower():
            raise ValueError("Could not close an app. Save your work and close it first.")
    deadline = time.monotonic() + 5
    while clients():
        if time.monotonic() >= deadline:
            raise ValueError("An app stayed open. Save your work and close it before restarting.")
        time.sleep(.2)


def preview():
    # The user can read the installed package metadata. The administrator
    # repeats this check under the update locks before closing any windows.
    sys.path.insert(0, str(HELPER.parent))
    import soft_restart
    if soft_restart.pending_kernel():
        return "kernel"
    lines = ["ready"]
    clients(lines)
    return " ".join(lines)


def warnings():
    lines = []
    clients(lines)
    lines.append("Your open apps will close.")
    try:
        network = network_problem()
    except (OSError, ValueError, subprocess.SubprocessError):
        network = ""
    lines.append(network or "Wi-Fi drops for a few seconds.")
    lines.append("If sign-in fails, BrOS will restart fully.")
    return " ".join(lines)


def prepare():
    clients()
    # Ask first. If approval fails or the machine needs a full restart,
    # leave every window exactly where it was. A closed pipe means cancel.
    with subprocess.Popen(["/usr/bin/pkexec", "--disable-internal-agent", HELPER, "request"],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as helper:
        line = helper.stdout.readline()
        if line != b"ready\n":
            if helper.wait(timeout=2) == 126:
                return
            message = line.decode(errors="replace").strip()
            raise ValueError(message if message.startswith("Soft Reset") else
                             "Administrator approval was unavailable. Try again from your desktop.")
        freeze(True)
        try:
            try:
                close_apps()
                helper.stdin.write(b"Y")
                helper.stdin.flush()
            finally:
                helper.stdin.close()
            if helper.wait(timeout=205):
                raise ValueError(helper.stdout.read().decode(errors="replace").strip()
                                 or "Soft Reset was canceled. Check system status.")
        except BaseException:
            freeze(False)
            raise


def main(args):
    if (os.getuid() < 1000 or os.environ.get("HYPRBRO_NO_LIVE") == "1" or
            any(k in os.environ for k in ("HYPRBRO_TEST", "HYPRBRO_TEST_SANDBOX", "PEACEOUT_TEST")) or
            not os.environ.get("HYPRLAND_INSTANCE_SIGNATURE")):
        sys.exit("Soft Reset needs your local BrOS desktop.")
    if not HELPER.is_file():
        sys.exit("Soft Reset needs the BrOS system update. Choose Restart instead.")
    if args == ["menu"]:
        print(preview())
        return
    try:
        warning = warnings()
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError):
        sys.exit("Cannot check the desktop. Save your work and try again.")
    if not args:
        print(warning, flush=True)
        # The terminal itself is a window to close. Finish the request in
        # the existing user manager, independent of that terminal's lifetime.
        os.execlp("systemd-run", "systemd-run", "--user", "--collect", "--wait", "--quiet",
                  "--unit=bros-prepare-soft", "--setenv=HYPRLAND_INSTANCE_SIGNATURE",
                  "--setenv=WAYLAND_DISPLAY", "/usr/bin/python3", "-IB", __file__, "prepare")
    if args != ["prepare"]:
        sys.exit("Use bro soft reset.")
    try:
        subprocess.run(["notify-send", "--app-name=BrOS", "--urgency=critical", "--expire-time=15000", "--",
                        "Save your work before approving Soft Reset", warning], check=True, timeout=5)
        prepare()
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError) as exc:
        reason = str(exc) if isinstance(exc, ValueError) else "Check open apps and try again."
        subprocess.run(["notify-send", "--app-name=BrOS", "--", "Soft Reset stopped", reason], check=False)
        sys.exit(reason)


if __name__ == "__main__":
    main(sys.argv[1:])
