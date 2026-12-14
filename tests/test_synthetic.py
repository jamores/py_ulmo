"""The synthetic capture: every displayed value changes each second and wraps per its unit."""
import datetime

import pytest

from ulmo.data import NmeaData, split_sentences

pytest.importorskip("scapy")
from scapy.layers.inet import UDP  # noqa: E402
from scapy.utils import PcapReader  # noqa: E402

import synthetic_pcap  # noqa: E402  (tests/ is on sys.path)

CAPTURE = synthetic_pcap.DEFAULT_OUT
FIX = {0: 'NO FIX', 1: 'GPS', 2: 'DGPS', 4: 'RTK', 5: 'RTK F', 6: 'DR'}


def expected(i):
    """Display text at step i, derived from the spec, not from ulmo's formatters."""
    lat, lon = -89 + i % 179, -179 + i % 359
    t = datetime.datetime(2026, 12, 31, 23, 58) + datetime.timedelta(seconds=i)
    alt = -100 + (1000 + i) % 1100
    return {
        'speed': '%d.0' % (i % 100),
        'course': '%03d' % (i % 360),
        'time': t.strftime('%H:%M:%S'),
        'sats': str(i % 13),
        'fix': FIX.get(i % 9, str(i % 9)),
        'alt': '%.1f' % alt,
        'lat': "%02d°30.500'%s" % (abs(lat), 'N' if lat >= 0 else 'S'),
        'lon': "%03d°45.250'%s" % (abs(lon), 'E' if lon >= 0 else 'W'),
        'stw': '%d.%d' % divmod(i % 300, 10),
        'hdg': '%03d' % ((90 + i) % 360),
        'hdg_m': '%03d' % ((88 + i) % 360),
        'awa': '%03d' % ((180 + i) % 360),
        'aws': '%d.0' % (i % 60),
        'twa': '%03d' % ((270 + i) % 360),
        'tws': '%d.0' % (i % 50),
    }


@pytest.fixture(scope='module')
def states():
    """getAll() after each packet of the committed capture, replayed in order."""
    d, out = NmeaData(), []
    with PcapReader(CAPTURE) as reader:
        for pkt in reader:
            ts = float(pkt.time)
            for s in split_sentences(bytes(pkt[UDP].payload).decode('ascii')):
                assert d.feed_msg(ts, s), s
            out.append(d.getAll(now=ts))
    return out


def test_capture_is_up_to_date(tmp_path):
    with open(CAPTURE, 'rb') as fp:
        committed = fp.read()
    with open(synthetic_pcap.write(str(tmp_path / 'regen.pcapng')), 'rb') as fp:
        assert fp.read() == committed, "regenerate with: python tests/synthetic_pcap.py"


def test_one_packet_per_second(states):
    assert len(states) == synthetic_pcap.DEFAULT_SECONDS


def test_every_value_matches_spec_and_is_fresh(states):
    for i, state in enumerate(states):
        assert {k: v[0] for k, v in state.items()} == expected(i), i
        assert all(v[1] for v in state.values()), i


def test_every_value_changes_every_second(states):
    for i in range(1, len(states)):
        for key in states[i]:
            assert states[i][key][0] != states[i - 1][key][0], (i, key)


@pytest.mark.parametrize("i,key,before,after", [
    (100, 'speed', '99.0', '0.0'),
    (360, 'course', '359', '000'),
    (120, 'time', '23:59:59', '00:00:00'),
    (13, 'sats', '12', '0'),
    (9, 'fix', '8', 'NO FIX'),
    (100, 'alt', '999.0', '-100.0'),
    (179, 'lat', "89°30.500'N", "89°30.500'S"),
    (359, 'lon', "179°45.250'E", "179°45.250'W"),
    (300, 'stw', '29.9', '0.0'),
    (270, 'hdg', '359', '000'),
    (272, 'hdg_m', '359', '000'),
    (180, 'awa', '359', '000'),
    (60, 'aws', '59.0', '0.0'),
    (90, 'twa', '359', '000'),
    (50, 'tws', '49.0', '0.0'),
])
def test_wraps(states, i, key, before, after):
    assert (states[i - 1][key][0], states[i][key][0]) == (before, after)


@pytest.mark.parametrize("i,key,before,after", [
    (89, 'lat', "01°30.500'S", "00°30.500'N"),
    (179, 'lon', "001°45.250'W", "000°45.250'E"),
    (200, 'alt', '-1.0', '0.0'),
])
def test_sign_crossings(states, i, key, before, after):
    assert (states[i - 1][key][0], states[i][key][0]) == (before, after)
