"""One USB setup pass per attachment in the unlocked graphical session."""
from hashlib import sha256
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
if not __package__:
    sys.path.insert(0, str(ROOT))
from hardware.lib import print_discovery, print_network, print_pack, printer_setup, printing, ui_printing
from hardware.lib.inventory import _display

LINKS = Path("/dev/bros-printers")


def notify(label, ready):
    # Printer names are untrusted. Pass plain text as a single argument.
    title = _display(label, "USB printer").replace("<", "‹").replace(">", "›")
    args = ["notify-send", "--app-name=Hardware", "--icon=printer", "--transient",
            "--hint=boolean:suppress-sound:true", "--expire-time=7000"]
    if not ready:
        args += ["--action=default=Open printers", "--urgency=low"]
    try:
        result = subprocess.run([*args, "--", title, "Ready to print" if ready else
                                 "Open Hardware to set up this printer."],
                                stdout=subprocess.PIPE, timeout=12, check=True)
    except subprocess.TimeoutExpired:
        return True  # A suppressed action may never receive a close signal.
    if not ready and result.stdout.strip() == b"default":
        subprocess.run(["systemd-run", "--user", "--quiet", "--collect",
                        ROOT / "studio/bin/bro-hardware", "printer"], timeout=5)
    return True


def setup(desk, active, legacy, announce, network=None):
    api = desk._connection
    wizard = printer_setup.PrinterSetup(api, first=printer_setup._default)
    groups = print_discovery.refresh(wizard, active, network=network) or {}

    def report(identity, label, name):
        if not active():
            return
        if name:
            attrs = printing._call(api.getPrinterAttributes, name, requested_attributes=[
                "printer-state", "printer-is-accepting-jobs"])
            if attrs.get("printer-state") != 3 or attrs.get("printer-is-accepting-jobs") is not True:
                return
        if active():
            announce(identity, label, bool(name))

    if groups and active():
        queues = printing._call(api.getPrinters)
        for uid, choices in groups.items():
            _, uri, printer, _ = min(choices, key=lambda row: row[:2])
            suffix = "-bros-" + print_discovery.key(uid)
            for name, row in queues.items():
                if (name.endswith(suffix) and row.get("device-uri") == "bros" + uri
                        and printer.state == "Ready"):
                    report(uid, printer.name, name)
    if legacy and active():
        def packed(uri, row, name):
            report(uri, row.get("device-make-and-model") or row.get("device-info"), name)
        print_pack.connect(api, active, report=packed, fallback=True)
    return len(groups)


def run(links, runtime, state, seat_factory, desk_factory, show, settle=time.sleep):
    # The path unit also sees removal, bridge initialization and unlock.
    # Skip unchanged attachments before opening the scheduler.
    def attached():
        return {link.name: link.lstat().st_ctime_ns for link in links.glob("*") if link.is_symlink()}

    current = attached()
    if not current:
        return
    stamp = runtime / "bros-printer-ready"
    previous = set(stamp.read_text().splitlines()) if stamp.is_file() else set()
    seat = seat_factory()
    try:
        def fingerprints():
            return {f"{seat.path} {name} {created}" for name, created in current.items()}

        if fingerprints() <= previous or not seat():
            return
        def active():
            return bool(seat()) and attached() == current

        # Coalesce device and bridge events without delaying graphical login.
        # A printer that has just been plugged in can miss a question. Ask once more.
        for wait in (2, 5):
            settle(wait)
            current = attached()
            if not current or not active():
                return
            # A late bridge writes its state file after the device link appears.
            # Leave the event pending until its listener can be verified.
            bridges = sum(name.startswith("ipp-") for name in current)
            legacy = any(name.startswith("usb-") and "ipp-" + name[4:] not in current for name in current)
            if discover(desk_factory(), active, state, show, legacy=legacy) >= bridges and active():
                stamp.write_text("\n".join(sorted(fingerprints())))
                return
    finally:
        seat.close()


def discover(desk, active, state, show, *, legacy=False, network=None):
    notices = {}

    def announce(identity, label, ready):
        key = sha256(identity.encode()).hexdigest()
        notices[state / (("ready-" if ready else "setup-") + key)] = label, ready

    found = setup(desk, active, legacy, announce, network)
    for marker, (label, ready) in notices.items():
        if not marker.exists() and active():
            state.mkdir(mode=0o700, parents=True, exist_ok=True)
            if show(label, ready):
                marker.touch(mode=0o600)
    return found


def network_pass(seat, link, *, session=None):
    def active():
        return bool(seat()) and print_network.current() == link

    state = print_network.folder().parent
    print_network.automatic(link, session or seat.path, seat,
                            lambda: discover(printing.PrintDesk.local(), active, state, notify, network=link))


if __name__ == "__main__":
    if os.environ.get("HYPRBRO_TEST_SANDBOX") or os.environ.get("HYPRBRO_NO_LIVE") == "1":
        raise SystemExit
    from gi.repository import GLib
    try:
        if sys.argv[1:] == ["--network"]:
            link = print_network.current()
            if link and link.trusted:
                seat = ui_printing.Seat()
                try:
                    network_pass(seat, link)
                finally:
                    seat.close()
        else:
            run(LINKS, Path(GLib.get_user_runtime_dir()), Path(GLib.get_user_state_dir()) / "bros-print",
                ui_printing.Seat, printing.PrintDesk.local, notify)
    except (OSError, GLib.Error, printing.PrintError, subprocess.SubprocessError):
        pass
