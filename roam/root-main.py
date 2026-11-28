
# install-root appends this entry point to radio.py under a trusted interpreter.
import subprocess
import sys


def main(argv):
    if len(argv) != 1 or not re.fullmatch(r"[0-9]{1,10}", argv[0]):
        return 2
    device, _, _, candidates = eligible(NM.Client.new(None))
    if uptime() - device.get_last_scan() / 1000 > 30:
        return 1
    address = next((ap.get_bssid() for ap in candidates
                    if ap.get_path() == "/org/freedesktop/NetworkManager/AccessPoint/" + argv[0]), None)
    if not address or not valid_address(address):
        return 1
    result = subprocess.run(["/usr/bin/wpa_cli", "-p", "/run/wpa_supplicant", "-i",
                             device.get_iface(), "roam", address], capture_output=True,
                            timeout=4, env={"PATH": "/usr/bin"}, cwd="/")
    return int(result.returncode != 0 or result.stdout.strip() != b"OK")


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except Exception:
        sys.exit(1)
