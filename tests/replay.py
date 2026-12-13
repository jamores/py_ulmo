"""Replay a capture's NMEA UDP payloads to a running ulmo (manual testing).

    python tests/replay.py tests/test_in/capture_02.pcapng --port 2433 --speed 1
"""
import argparse
import socket
import time

from scapy.layers.inet import UDP
from scapy.utils import PcapReader


def main():
    p = argparse.ArgumentParser()
    p.add_argument('capture')
    p.add_argument('--host', default='127.0.0.1')
    p.add_argument('--port', type=int, default=2433)
    p.add_argument('--speed', type=float, default=1.0, help='time scale (2 = twice as fast)')
    p.add_argument('--loop', action='store_true', help='repeat forever')
    args = p.parse_args()

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    while True:
        prev = None
        with PcapReader(args.capture) as reader:
            for pkt in reader:
                if not pkt.haslayer(UDP) or pkt[UDP].sport != 2433:
                    continue
                t = float(pkt.time)
                if prev is not None:
                    time.sleep(max(0.0, (t - prev) / args.speed))
                prev = t
                sock.sendto(bytes(pkt[UDP].payload), (args.host, args.port))
        if not args.loop:
            break


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        pass
