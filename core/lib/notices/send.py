"""Send a notice to the receiver for this Hyprland session."""
import argparse
import socket

if __package__:
    from .model import Event, LEVELS, PACKET_LIMIT, socket_path
else:
    from model import Event, LEVELS, PACKET_LIMIT, socket_path


def deliver(event):
    try:
        packet = event.packet()
        if len(packet) > PACKET_LIMIT:
            return False
        with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as client:
            client.settimeout(.65)
            client.connect(str(socket_path()))
            client.sendall(packet)
            return client.recv(8) == b"ok"
    except (OSError, ValueError):
        return False


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source")
    parser.add_argument("severity", choices=LEVELS)
    parser.add_argument("raw")
    args = parser.parse_args()
    return 0 if deliver(Event(args.source, args.severity, args.raw)) else 1
