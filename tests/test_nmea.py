import time
from functools import reduce

import pytest

from ulmo.data import NmeaData, split_sentences

RMC_STR = "$GPRMC,105746,A,4106.48159,N,00115.12580,E,0.0,310.2,271122,1.1,E,A*16"
GGA_STR = "$GPGGA,184353.07,1929.045,S,02410.506,E,1,04,2.6,100.00,M,-33.9,M,,0000*6D"


def nmea(body):
    """Build a sentence with a valid checksum from its body (no '$' / '*')."""
    return "$%s*%02X" % (body, reduce(lambda acc, ch: acc ^ ord(ch), body, 0))


def test_no_data():
    d = NmeaData()
    assert d.course == 0.0
    assert d.speed == 0.0
    assert d.isDataFresh() is False
    assert d.isDataFresh('XYZ') is False


def test_rmc_values():
    d = NmeaData()
    assert d.feed_msg(time.time(), RMC_STR) is True
    assert d.course == 310.2
    assert d.speed == 0.0
    assert d.isDataFresh() is True


def test_latest_rmc_wins():
    d = NmeaData()
    d.feed_msg(1.0, RMC_STR)
    d.feed_msg(2.0, nmea("GPRMC,105747,A,4106.48159,N,00115.12580,E,5.4,12.5,271122,1.1,E,A"))
    assert d.course == 12.5
    assert d.speed == 5.4


def test_non_target_sentence_ignored():
    d = NmeaData()
    assert d.feed_msg(1.0, "$GPGLL,4106.48159,N,00115.12580,E,105747,A*23") is False
    assert d.course == 0.0
    assert d.isDataFresh(now=1.0) is False


@pytest.mark.parametrize("bad", [
    "",
    "not nmea at all",
    RMC_STR[:-2] + "00",  # wrong checksum
])
def test_malformed_sentence_ignored(bad):
    d = NmeaData()
    assert d.feed_msg(1.0, bad) is False
    assert d.course == 0.0


def test_freshness_window():
    d = NmeaData()
    d.feed_msg(100.0, RMC_STR)
    limit = NmeaData.FRESH_DATA_SECONDS
    assert d.isDataFresh(now=100.0) is True
    assert d.isDataFresh(now=100.0 + limit) is True
    assert d.isDataFresh(now=100.0 + limit + 0.01) is False
    # a new message makes the data fresh again
    d.feed_msg(200.0, RMC_STR)
    assert d.isDataFresh(now=200.5) is True


def test_stale_with_default_clock():
    d = NmeaData()
    d.feed_msg(time.time() - NmeaData.FRESH_DATA_SECONDS - 1, RMC_STR)
    assert d.isDataFresh() is False


@pytest.mark.parametrize("payload,expected", [
    (RMC_STR, [RMC_STR]),
    (RMC_STR + "\r\n", [RMC_STR]),
    (RMC_STR + "\r\n" + GGA_STR + "\r\n", [RMC_STR, GGA_STR]),
    (RMC_STR + GGA_STR, [RMC_STR, GGA_STR]),
    ("junk" + RMC_STR, [RMC_STR]),
    ("$$", []),
    ("", []),
    ("\r\n", []),
])
def test_split_sentences(payload, expected):
    assert split_sentences(payload) == expected
