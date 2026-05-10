"""Smoke test: send an OSC message to REAPER and verify it's listening.

Usage:
    python scripts/smoke_play.py                    # /play to 127.0.0.1:8000
    python scripts/smoke_play.py --host 100.64.100.6   # try the Tailscale IP
    python scripts/smoke_play.py --address /stop    # send /stop instead

REAPER must be running with OSC enabled (Preferences -> Control/OSC/web)
and a project loaded with at least one item on a track.
"""

import argparse
import sys

try:
    from pythonosc.udp_client import SimpleUDPClient
except ImportError:
    sys.exit("Missing dependency. Run:  pip install python-osc")


def main() -> None:
    p = argparse.ArgumentParser(description="Send a single OSC message to REAPER.")
    p.add_argument("--host", default="127.0.0.1", help="REAPER host (default: 127.0.0.1)")
    p.add_argument("--port", type=int, default=8000, help="REAPER OSC port (default: 8000)")
    p.add_argument("--address", default="/play", help="OSC address (default: /play)")
    p.add_argument("--value", type=float, default=1.0, help="OSC value (default: 1.0)")
    args = p.parse_args()

    client = SimpleUDPClient(args.host, args.port)
    print(f"Sending {args.address} {args.value} -> {args.host}:{args.port}")
    client.send_message(args.address, args.value)
    print("Packet sent. Check REAPER.")


if __name__ == "__main__":
    main()
