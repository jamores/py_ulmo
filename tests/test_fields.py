"""Displayable fields: NmeaData.value() / getAll() / fields()."""
from functools import reduce

import pytest

from ulmo.data import FIELDS, NmeaData

# real sentences from tests/test_in captures
RMC = "$GPRMC,105746,A,4106.48159,N,00115.12580,E,0.0,310.2,271122,1.1,E,A*16"
GGA = "$GPGGA,105747,4106.48159,N,00115.12580,E,1,10,0.90,3.1,M,51.7,M,,*72"
VTG = "$GPVTG,310.2,T,309.1,M,0.0,N,,*20"
ZDA = "$GPZDA,105747,27,11,2022,,*4F"


def nmea(body):
    return "$%s*%02X" % (body, reduce(lambda acc, ch: acc ^ ord(ch), body, 0))


def fed(*items):
    d = NmeaData()
    for t, s in items:
        assert d.feed_msg(t, s) is True
    return d


def test_fields_description():
    fields = NmeaData.fields()
    assert [f['key'] for f in fields] == [f.key for f in FIELDS]
    assert {'key': 'speed', 'label': 'SPEED', 'unit': 'kn'} in fields
    assert set(f['key'] for f in fields) == NmeaData.DATA_KEYS


def test_target_messages():
    assert NmeaData.TARGET_MSGS == {'RMC', 'GGA', 'VTG', 'ZDA'}


def test_get_all_without_data():
    d = NmeaData()
    assert d.getAll(now=0) == {f.key: [None, False] for f in FIELDS}
    assert d.getAll() == d.getAll(now=0)


def test_get_all_from_capture_sentences():
    d = fed((100.0, RMC), (100.0, GGA), (100.0, VTG), (100.0, ZDA))
    assert d.getAll(now=101.0) == {
        'speed': ['0.0', True],
        'course': ['310', True],
        'time': ['10:57:47', True],          # ZDA preferred on a tie
        'sats': ['10', True],
        'fix': ['GPS', True],
        'alt': ['3.1', True],
        'lat': ["41°06.482'N", True],
        'lon': ["001°15.126'E", True],
    }


def test_vtg_fallback_and_most_recent_source_wins():
    d = fed((1.0, nmea("GPVTG,12.6,T,,M,5.4,N,10.0,K,A")))
    assert d.value('speed') == 5.4
    assert d.getAll(now=1.0)['course'] == ['013', True]
    d.feed_msg(2.0, RMC)
    assert d.value('course') == 310.2
    d.feed_msg(3.0, nmea("GPVTG,359.7,T,,M,7.25,N,10.0,K,A"))
    assert d.getAll(now=3.0)['course'] == ['000', True]
    assert d.getAll(now=3.0)['speed'] == ['7.2', True]


def test_freshness_is_per_source_sentence():
    d = fed((90.0, GGA), (100.0, RMC))
    state = d.getAll(now=100.0)
    assert state['speed'] == ['0.0', True]
    assert state['sats'] == ['10', False]
    assert state['time'] == ['10:57:46', True]   # from RMC, no ZDA yet


def test_southern_western_hemisphere():
    d = fed((1.0, nmea("GPRMC,105746,A,3355.12345,S,07030.50000,W,0.0,0.0,271122,,,A")))
    state = d.getAll(now=1.0)
    assert state['lat'] == ["33°55.123'S", True]
    assert state['lon'] == ["070°30.500'W", True]


def test_empty_fields_have_no_value():
    d = fed((1.0, nmea("GPRMC,105746,V,,,,,,,271122,,,N")))
    state = d.getAll(now=1.0)
    for key in ('speed', 'course', 'lat', 'lon'):
        assert state[key] == [None, False]
    assert d.value('course') is None
    assert state['time'] == ['10:57:46', True]


@pytest.mark.parametrize("gga,key", [
    ("GPGGA,105747,41AB.48159,N,00115.12580,E,1,10,0.90,3.1,M,51.7,M,,", 'lat'),   # getter fails
    ("GPGGA,105747,4106.48159,N,00115.12580,E,1,10,0.90,abc,M,51.7,M,,", 'alt'),   # formatter fails
    ("GPGGA,105747,4106.48159,N,00115.12580,E,1,xx,0.90,3.1,M,51.7,M,,", 'sats'),  # formatter fails
])
def test_invalid_values_have_no_value(gga, key):
    d = fed((1.0, nmea(gga)))
    assert d.getAll(now=1.0)[key] == [None, False]


@pytest.mark.parametrize("qual,text", [(0, 'NO FIX'), (2, 'DGPS'), (3, '3')])
def test_fix_names(qual, text):
    d = fed((1.0, nmea("GPGGA,105747,4106.48159,N,00115.12580,E,%d,10,0.90,3.1,M,51.7,M,," % qual)))
    assert d.getAll(now=1.0)['fix'] == [text, True]


def test_unknown_key():
    with pytest.raises(KeyError):
        NmeaData().value('nope')
