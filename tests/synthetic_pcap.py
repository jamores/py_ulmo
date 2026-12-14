"""Generate a synthetic NMEA capture where every displayed value changes each second.

One UDP broadcast per second, shaped like the real gateway's packets
(45.0.20.1:2433 -> 45.0.20.255:1433, CRLF-separated sentences), carrying
RMC + VTG + GGA + ZDA + VHW + MWV (apparent, then true). At step i (0-based), each value moves by one unit and
wraps within a range that fits its unit:

    field   unit  range / wrap                       value at step i
    speed   kn    0..99, wraps to 0 at 100           i % 100
    course  deg   0..359, wraps to 0 at 360          i % 360
    time    s     +1 s from 2026-12-31 23:58:00 UTC  crosses midnight + new year at i=120
    sats    -     0..12 (NMEA 0183 GGA range)        i % 13
    fix     -     GGA quality 0..8                   i % 9
    alt     m     -100..999                          starts at 900, wraps at i=100
    lat     deg   -89..+89 (S..N), 30.500 min        -89 + i % 179
    lon     deg   -179..+179 (W..E), 45.250 min      -179 + i % 359
    stw     kn    0.0..29.9, wraps at 300            (i % 300) / 10
    hdg     deg   true heading 0..359                (90 + i) % 360
    hdg_m   deg   magnetic = true - 2                (88 + i) % 360
    awa     deg   apparent wind angle 0..359         (180 + i) % 360
    aws     kn    0..59, sent in knots               i % 60
    twa     deg   true wind angle 0..359             (270 + i) % 360
    tws     kn    0..49, sent in km/h                i % 50

Default length is 720 s (two full course cycles; every wrap occurs at least once).

    python tests/synthetic_pcap.py [out.pcapng] [--seconds N]
"""
import argparse
import calendar
import datetime
import os
from functools import reduce

HERE = os.path.dirname(os.path.realpath(__file__))
DEFAULT_OUT = os.path.join(HERE, 'test_in', 'capture_synthetic.pcapng')
DEFAULT_SECONDS = 720
START = datetime.datetime(2026, 12, 31, 23, 58, 0)
LAT_MIN, LON_MIN = 30.5, 45.25          # fixed minutes part of lat / lon
ALT_MIN, ALT_MAX, ALT_START = -100, 999, 900

SRC_MAC, DST_MAC = '02:00:00:45:20:01', 'ff:ff:ff:ff:ff:ff'
SRC_IP, DST_IP = '45.0.20.1', '45.0.20.255'
SRC_PORT, DST_PORT = 2433, 1433


def values(i):
    """Raw values at step i (see module docstring)."""
    span = ALT_MAX - ALT_MIN + 1
    return {
        'speed': float(i % 100),
        'course': i % 360,
        'time': START + datetime.timedelta(seconds=i),
        'sats': i % 13,
        'fix': i % 9,
        'alt': ALT_MIN + (ALT_START - ALT_MIN + i) % span,
        'lat': -89 + i % 179,
        'lon': -179 + i % 359,
        'stw': (i % 300) / 10.0,
        'hdg': (90 + i) % 360,
        'hdg_m': (88 + i) % 360,
        'awa': (180 + i) % 360,
        'aws': i % 60,
        'twa': (270 + i) % 360,
        'tws': i % 50,
    }


def _checksum(body):
    return '$%s*%02X' % (body, reduce(lambda acc, ch: acc ^ ord(ch), body, 0))


def _coord(deg, minutes, deg_digits, hemis):
    hemi = hemis[0] if deg >= 0 else hemis[1]
    return '%0*d%08.5f' % (deg_digits, abs(deg), minutes), hemi


def sentences(i):
    """NMEA sentences (with checksums) for step i."""
    v = values(i)
    t = v['time']
    hms = t.strftime('%H%M%S')
    lat, ns = _coord(v['lat'], LAT_MIN, 2, 'NS')
    lon, ew = _coord(v['lon'], LON_MIN, 3, 'EW')
    spd, crs = '%.1f' % v['speed'], '%.1f' % v['course']
    return [
        _checksum('GPRMC,%s,A,%s,%s,%s,%s,%s,%s,%s,1.1,E,A'
                  % (hms, lat, ns, lon, ew, spd, crs, t.strftime('%d%m%y'))),
        _checksum('GPVTG,%s,T,,M,%s,N,%.1f,K,A' % (crs, spd, v['speed'] * 1.852)),
        _checksum('GPGGA,%s,%s,%s,%s,%s,%d,%02d,0.90,%.1f,M,51.7,M,,'
                  % (hms, lat, ns, lon, ew, v['fix'], v['sats'], v['alt'])),
        _checksum('GPZDA,%s,%s,%s,%s,,' % (hms, t.strftime('%d'), t.strftime('%m'), t.strftime('%Y'))),
        _checksum('IIVHW,%.1f,T,%.1f,M,%.1f,N,%.2f,K'
                  % (v['hdg'], v['hdg_m'], v['stw'], v['stw'] * 1.852)),
        _checksum('IIMWV,%.1f,R,%.1f,N,A' % (v['awa'], v['aws'])),
        _checksum('IIMWV,%.1f,T,%.3f,K,A' % (v['twa'], v['tws'] * 1.852)),
    ]


def packets(seconds=DEFAULT_SECONDS):
    """scapy packets, one per second, timestamped on the simulated UTC clock."""
    from scapy.layers.inet import IP, UDP
    from scapy.layers.l2 import Ether
    from scapy.packet import Raw

    t0 = calendar.timegm(START.timetuple())
    out = []
    for i in range(seconds):
        payload = ''.join(s + '\r\n' for s in sentences(i)).encode('ascii')
        pkt = (Ether(src=SRC_MAC, dst=DST_MAC) / IP(src=SRC_IP, dst=DST_IP, ttl=255, id=i & 0xFFFF)
               / UDP(sport=SRC_PORT, dport=DST_PORT) / Raw(payload))
        pkt.time = t0 + i
        out.append(pkt)
    return out


def write(path=DEFAULT_OUT, seconds=DEFAULT_SECONDS):
    from scapy.utils import PcapNgWriter
    with PcapNgWriter(path) as writer:
        for pkt in packets(seconds):
            writer.write(pkt)
    return path


def main():
    p = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    p.add_argument('out', nargs='?', default=DEFAULT_OUT)
    p.add_argument('--seconds', type=int, default=DEFAULT_SECONDS)
    args = p.parse_args()
    print('wrote', write(args.out, args.seconds))


if __name__ == '__main__':
    main()
