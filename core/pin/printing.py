"""Install private printing policy from the authenticated root generation."""
import hashlib
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

TEMPLATES = Path("/usr/share/bros-print")
STATE = Path("/var/lib/hyprbro/backup/core/printing")
UNITS = Path("/etc/systemd/system")
CUPS = Path("/etc/cups")
SOCKET = UNITS / "sockets.target.wants/cups.socket"
SEARCH = UNITS / "sockets.target.wants/bros-printer-search.socket"


# For the printing services that run as root.
LIMITS = b"""NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
ProtectClock=yes
ProtectControlGroups=yes
ProtectHostname=yes
ProtectKernelLogs=yes
ProtectKernelModules=yes
ProtectKernelTunables=yes
ProtectProc=invisible
RestrictNamespaces=yes
RestrictRealtime=yes
RestrictSUIDSGID=yes
LockPersonality=yes
SystemCallArchitectures=native
SystemCallFilter=@system-service
"""


def run(*command):
    subprocess.run(command, check=True)


def replace(path, data, mode=0o644):
    if path.resolve() != path:
        raise ValueError(f"Unexpected link at {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp.write(data)
        os.fchmod(tmp.fileno(), mode)
    os.replace(tmp.name, path)


def managed(path, body, mode=0o644, *, ours=False):
    """Never replace an administrator's edits or a deleted managed configuration.

    Undo restores the marks but not everything outside its own folders. A file that already
    says the right thing, or a program that only BrOS writes, is never taken for an edit.
    """
    mark = STATE / path.relative_to("/")
    if path.is_symlink() or path.resolve() != path:
        raise ValueError(f"Unexpected printing configuration link at {path}")
    if mark.exists():
        now = path.read_bytes() if path.is_file() else None
        if ours or now is not None and (now == body or hashlib.sha256(now).digest() == mark.read_bytes()):
            if body is None:
                path.unlink(missing_ok=True)
                mark.unlink()
                return
        else:
            print(f"Kept local changes to {path}. Check printing settings before use.", file=sys.stderr)
            return
    elif body is None or path.exists() and not ours:
        return
    replace(path, body, mode)
    replace(mark, hashlib.sha256(body).digest(), 0o600)


def policy(text):
    # Keep upstream authentication and job privacy limits intact.
    clean = re.sub(r"(?im)^\s*(Listen|Port|Browsing|BrowseLocalProtocols|WebInterface|LogLevel|"
                   r"IdleExitTimeout|DefaultShared|PreserveJobFiles|ErrorPolicy)\s+[^\n]*", "", text)
    return """Listen /run/cups/cups.sock
Browsing No
BrowseLocalProtocols none
DefaultShared No
WebInterface No
LogLevel none
IdleExitTimeout 30
PreserveJobFiles No
ErrorPolicy abort-job
JobRetryInterval 30
JobRetryLimit 2880
""" + clean


def install(remove=False):
    if remove and not STATE.exists():
        return
    STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    if remove:
        discovery(True)
    descriptor = Path(__file__).resolve().parents[2] / "hardware/print/bros.portal"
    managed(Path("/usr/local/share/xdg-desktop-portal/portals/bros.portal"),
            None if remove else descriptor.read_bytes())
    if not remove and (TEMPLATES / "etc/cups").exists():
        run("systemd-sysusers", "cups.conf")
        run("systemd-tmpfiles", "--create", "bros-print.conf")
    marker = STATE / "socket"
    if remove and marker.exists() and SOCKET.is_symlink() and os.readlink(SOCKET) == marker.read_text():
        run("systemctl", "stop", "cups.socket", "cups.service")
        SOCKET.unlink()
        marker.unlink()
    # Mutable jobs, queues, certificates and printer choices belong to CUPS.
    for item in ("etc/pam.d/cups", "etc/logrotate.d/cups", "etc/papersize", "etc/paperspecs",
                 "etc/cups/cupsd.conf.default", "etc/cups/cups-files.conf.default",
                 "etc/cups/snmp.conf.default", "etc/cups/snmp.conf"):
        src = TEMPLATES / item
        if remove or src.exists():
            managed(Path("/") / item, None if remove else src.read_bytes(), 0o640 if "/cups/" in item else 0o644)
    for unit in ("cups.service", "cups.socket", "system-cups.slice"):
        src = TEMPLATES / "usr/lib/systemd/system" / unit
        if remove or src.exists():
            managed(UNITS / unit, None if remove else src.read_bytes())
    if not remove:
        config = policy((CUPS / "cupsd.conf.default").read_text()).encode()
        files = re.sub(rb"(?m)^(AccessLog|ErrorLog|PageLog) .*", rb'\1 ""',
                       (CUPS / "cups-files.conf.default").read_bytes())
    managed(CUPS / "bros.conf", None if remove else config, 0o640)
    managed(CUPS / "bros-files.conf", None if remove else files, 0o640)
    managed(UNITS / "cups.service.d/50-bros.conf", None if remove else b"""[Service]
ExecStart=
ExecStart=/usr/bin/cupsd -l -c /etc/cups/bros.conf -s /etc/cups/bros-files.conf
""")
    managed(Path("/etc/bros-print/ipp-usb.conf"), None if remove else b"""[network]
interface = loopback
dns-sd = disable
[logging]
device-log = error
main-log = error
console-log = error
""")
    # Let udev own the links and remove them on unplug. The kernel sends "bind" right after "add",
    # and udev drops a link that the later event doesn't name again. No device modes
    # change here. Include the same vendor-specific interface as ipp-usb.
    managed(Path("/etc/udev/rules.d/72-bros-printers.rules"), None if remove else b"""ACTION!="remove", SUBSYSTEM=="usb", ENV{DEVTYPE}=="usb_device", ENV{ID_USB_INTERFACES}=="*:070104:*", SYMLINK+="bros-printers/ipp-%k"
ACTION!="remove", SUBSYSTEM=="usb", ENV{DEVTYPE}=="usb_device", ENV{ID_USB_INTERFACES}=="*:0701??:*", ENV{ID_USB_INTERFACES}!="*:070104:*", SYMLINK+="bros-printers/usb-%k"
ACTION!="remove", SUBSYSTEM=="usb", ENV{DEVTYPE}=="usb_device", ENV{ID_VENDOR_ID}=="03f0", ENV{ID_USB_INTERFACES}=="*:ff0901:*", SYMLINK+="bros-printers/ipp-%k"
""")
    managed(Path("/etc/NetworkManager/dispatcher.d/90-bros-printers"), None if remove else b"""#!/bin/sh
case "$2" in
    up|down|vpn-up|vpn-down|connectivity-change) : > /run/bros-print/network ;;
esac
""", 0o755)
    # udev starts this unit only for IPP devices. Do not pull in Avahi.
    managed(UNITS / "ipp-usb.service", None if remove else b"""[Unit]
Description=Local USB printer
[Service]
ExecStart=/usr/bin/ipp-usb udev -path-conf-files-srch /etc/bros-print
""" + LIMITS + b"""# It needs USB devices, its own two folders and this PC's own programs. libusb hears of plugging over netlink.
SystemCallErrorNumber=EPERM
CapabilityBoundingSet=
DevicePolicy=closed
DeviceAllow=char-usb_device rw
LogsDirectory=ipp-usb
ReadWritePaths=-/var/ipp-usb
RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6 AF_NETLINK
IPAddressAllow=localhost
IPAddressDeny=any
MemoryDenyWriteExecute=yes
""")
    if not remove:
        Path("/var/ipp-usb").mkdir(mode=0o755, exist_ok=True)  # ipp-usb can't make its own folder under these limits
    local = Path("/usr/local/lib/hyprbro/print")
    # Network discovery runs only while a printer search holds this socket open.
    managed(UNITS / "bros-printer-search.socket", None if remove else b"""[Unit]
Description=Printer search requests
[Socket]
ListenStream=/run/bros-print/search.sock
SocketMode=0666
DirectoryMode=0755
[Install]
WantedBy=sockets.target
""")
    managed(UNITS / "bros-printer-search.service", None if remove else b"""[Unit]
Description=Network discovery for one printer search
[Service]
ExecStart=/usr/bin/python3 -I /usr/local/lib/hyprbro/print/search
""" + LIMITS + b"""# It only asks systemd to start and stop Avahi, over systemd's own socket.
CapabilityBoundingSet=
PrivateDevices=yes
PrivateNetwork=yes
RestrictAddressFamilies=AF_UNIX
MemoryDenyWriteExecute=yes
""")
    for target, script in ((local / "official", "print_official.py"), (local / "search", "print_search.py"),
                           *((Path("/usr/lib/cups/filter") / name, "print_filter.py")
                             for name in ("bros-hp", "bros-brlaser", "bros-epson"))):
        managed(target, None if remove else Path(__file__).with_name(script).read_bytes(), 0o755, ours=True)
    for path in ("driver/gutenprint.5.3", "filter/rastertogutenprint.5.3"):
        program = TEMPLATES / "pack/usr/lib/cups" / path
        if program.exists() or remove:
            managed(Path("/usr/lib/cups") / path, None if remove else f"""#!/bin/sh
export LD_LIBRARY_PATH=/usr/share/bros-print/pack/usr/lib
export STP_MODULE_PATH=$LD_LIBRARY_PATH/gutenprint/5.3/modules
export STP_DATA_PATH=/usr/share/bros-print/pack/usr/share/gutenprint/5.3/xml
exec {program} "$@"
""".encode(), 0o755)
    backend = Path("/usr/lib/cups/backend")
    for scheme in ("brosipp", "brosipps"):
        managed(backend / scheme, None if remove else Path(__file__).with_name("print_backend.py").read_bytes(), 0o755, ours=True)
    for part in sorted(Path(__file__).with_name("engine").glob("*.py")):
        managed(local / "engine" / part.name, None if remove else part.read_bytes())
    managed(local / "ipp", None if remove else (backend / "ipp").read_bytes(), 0o755)
    managed(local / "printer-info.test", None if remove else Path(__file__).with_name("printer-info.test").read_bytes())
    managed(Path("/etc/tmpfiles.d/bros-print-jobs.conf"), None if remove else
            b"d /var/lib/bros-print 0711 cups cups -\nd /run/bros-print 0755 root root -\n"
            b"f /run/bros-print/network 0644 root root -\n"
            b"f /run/bros-print/changed 0644 cups cups -\n")
    if not remove:
        run("systemd-tmpfiles", "--create", "bros-print-jobs.conf")
        run("cupsd", "-t", "-c", str(CUPS / "bros.conf"), "-s", str(CUPS / "bros-files.conf"))
    run("systemctl", "daemon-reload")
    if not remove and not SOCKET.is_symlink() and not marker.exists():
        run("systemctl", "enable", "cups.socket")
        replace(marker, os.readlink(SOCKET).encode(), 0o600)
    if not remove and SOCKET.is_symlink() and Path("/run/systemd/system").is_dir():
        run("systemctl", "start", "cups.socket")
    if not remove:
        discovery(False)


def enabled(unit):
    return subprocess.run(["systemctl", "is-enabled", "--quiet", unit]).returncode == 0


def discovery(remove):
    """Keep avahi-daemon off by default. Searches start it through bros-printer-search.socket."""
    live = Path("/run/systemd/system").is_dir()
    marker = STATE / "avahi-was-enabled"
    if remove:
        if SEARCH.is_symlink():
            run("systemctl", "disable", *(["--now"] if live else []), "bros-printer-search.socket")
        if marker.exists():
            units = marker.read_text().split()
            marker.unlink()
            run("systemctl", "enable", *units)
        return
    # Turn off the inherited always-on default once, and remember it so removal restores it.
    if not marker.exists():
        units = [unit for unit in ("avahi-daemon.service", "avahi-daemon.socket") if enabled(unit)]
        if units:
            replace(marker, " ".join(units).encode(), 0o600)
            run("systemctl", "disable", *(["--now"] if live else []), *units)
    if not SEARCH.is_symlink():
        run("systemctl", "enable", "bros-printer-search.socket")
    if live:
        run("systemctl", "start", "bros-printer-search.socket")


if __name__ == "__main__":
    if os.geteuid() or sys.argv[1:] not in ([], ["--uninstall"]):
        raise SystemExit(2)
    os.umask(0o022)  # The cups account must be able to read what this installs.
    install(bool(sys.argv[1:]))
