"""Replay real gateway captures through the NMEA parser."""
import os

import pytest

from ulmo.data import NmeaData, split_sentences

pytest.importorskip("scapy")
from scapy.layers.inet import UDP  # noqa: E402
from scapy.utils import PcapReader  # noqa: E402

HERE = os.path.dirname(os.path.realpath(__file__))
NMEA_PORT = 2433


@pytest.mark.parametrize("capture", ["capture_00.pcapng", "capture_01.pcapng", "capture_02.pcapng",
                                     "capture_synthetic.pcapng"])
def test_replay_capture(capture):
    d = NmeaData()
    udp_packets = rmc_seen = rmc_stored = 0
    last_ts = None

    with PcapReader(os.path.join(HERE, "test_in", capture)) as reader:
        for pkt in reader:
            if not pkt.haslayer(UDP) or pkt[UDP].sport != NMEA_PORT:
                continue
            udp_packets += 1
            last_ts = float(pkt.time)
            payload = bytes(pkt[UDP].payload).decode("ascii", errors="replace")
            for sentence in split_sentences(payload):
                if sentence[3:6] == "RMC":
                    rmc_seen += 1
                if d.feed_msg(last_ts, sentence):
                    rmc_stored += 1

    assert udp_packets > 0
    assert rmc_seen > 0
    assert rmc_stored > 0
    assert d.isDataFresh(now=last_ts) is True
    # empty RMC fields (no GPS fix) parse as None
    assert d.course is None or 0.0 <= d.course < 360.0
    assert d.speed is None or d.speed >= 0.0
