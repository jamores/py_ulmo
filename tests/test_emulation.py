"""EmulationSource and the stdlib pcapng reader it replays captures with."""
import os
import struct
import time

import pytest

from ulmo import pcap
from ulmo.data import EmulationSource, UlmoData, bundled_capture

HERE = os.path.dirname(os.path.realpath(__file__))
SYNTHETIC = os.path.join(HERE, 'test_in', 'capture_synthetic.pcapng')


# --- building pcapng files ---------------------------------------------------
def block(btype, body, bo='<'):
    body += b'\0' * (-len(body) % 4)
    n = len(body) + 12
    return struct.pack(bo + 'II', btype, n) + body + struct.pack(bo + 'I', n)


def shb(bo='<'):
    return block(0x0A0D0D0A, struct.pack(bo + 'IHHq', 0x1A2B3C4D, 1, 0, -1), bo)


def idb(linktype=1, options=b'', bo='<'):
    return block(1, struct.pack(bo + 'HHI', linktype, 0, 0) + options, bo)


def option(code, value, bo='<'):
    return struct.pack(bo + 'HH', code, len(value)) + value + b'\0' * (-len(value) % 4)


def frame(payload, sport=2433, proto=17, ethertype=0x0800, frag=0):
    udp = struct.pack('!HHHH', sport, 1433, 8 + len(payload), 0) + payload
    ip = struct.pack('!BBHHHBBH4s4s', 0x45, 0, 20 + len(udp), 0, frag, 64, proto, 0,
                     bytes(4), bytes(4)) + udp
    return bytes(6) + bytes(6) + struct.pack('!H', ethertype) + ip


def epb(data, ts, iface=0, bo='<'):
    return block(6, struct.pack(bo + 'IIIII', iface, ts >> 32, ts & 0xFFFFFFFF,
                                len(data), len(data)) + data, bo)


def write(tmp_path, data, name='c.pcapng'):
    path = tmp_path / name
    path.write_bytes(data)
    return str(path)


# --- pcap.read_udp ---------------------------------------------------------
def test_read_synthetic_capture():
    packets = pcap.read_udp(SYNTHETIC, 2433)
    assert len(packets) == 720
    assert all(b - a == 1.0 for (a, _), (b, _) in zip(packets, packets[1:]))
    assert packets[0][1].startswith(b'$GPRMC,235800,')


@pytest.mark.parametrize('bo', ['<', '>'])
def test_read_byte_orders_and_filters(tmp_path, bo):
    data = (shb(bo) + idb(bo=bo) + block(5, b'stats', bo)
            + epb(frame(b'a'), 1_000_000, bo=bo)
            + epb(frame(b'b', sport=9), 2_000_000, bo=bo)
            + epb(frame(b'tcp', proto=6), 3_000_000, bo=bo)
            + epb(frame(b'frag', frag=0x2000), 3_000_000, bo=bo)
            + epb(frame(b'ipv6', ethertype=0x86DD), 3_000_000, bo=bo)
            + epb(b'short', 3_000_000, bo=bo)
            + epb(frame(b'')[:36], 3_000_000, bo=bo))  # UDP header truncated
    path = write(tmp_path, data)
    assert pcap.read_udp(path, 2433) == [(1.0, b'a')]
    assert pcap.read_udp(path) == [(1.0, b'a'), (2.0, b'b')]


def test_read_skips_non_ethernet_and_new_sections(tmp_path):
    data = (shb() + idb(linktype=101) + epb(frame(b'raw'), 1)
            + shb() + idb() + epb(frame(b'eth'), 5_000_000))
    assert pcap.read_udp(write(tmp_path, data)) == [(5.0, b'eth')]


@pytest.mark.parametrize('options, ts, expected', [
    (option(2, b'eth0') + option(9, b'\x09') + option(0, b''), 1_500_000_000, 1.5),  # ns
    (option(9, b'\x8a'), 2048, 2.0),                                                 # 2^-10
    (option(9, b''), 3_000_000, 3.0),                                                # empty -> us
    (option(0, b'') + option(9, b'\x00'), 4_000_000, 4.0),                           # after end
])
def test_timestamp_resolution(tmp_path, options, ts, expected):
    data = shb() + idb(options=options) + epb(frame(b'x'), ts)
    assert pcap.read_udp(write(tmp_path, data)) == [(pytest.approx(expected), b'x')]


def test_truncated_last_block_dropped(tmp_path):
    data = shb() + idb() + epb(frame(b'ok'), 0) + epb(frame(b'cut'), 0)[:-10]
    assert pcap.read_udp(write(tmp_path, data)) == [(0.0, b'ok')]


def test_not_pcapng(tmp_path):
    with pytest.raises(ValueError, match='not a pcapng'):
        pcap.read_udp(write(tmp_path, b'\xd4\xc3\xb2\xa1' + bytes(20)))


# --- bundled_capture ---------------------------------------------------------
def test_bundled_capture_in_source_checkout():
    assert bundled_capture() == os.path.normpath(SYNTHETIC)


def test_bundled_capture_first_existing(tmp_path):
    (tmp_path / 'b').write_bytes(b'')
    (tmp_path / 'c').write_bytes(b'')
    cands = [str(tmp_path / n) for n in 'abc']
    assert bundled_capture(cands) == cands[1]
    assert bundled_capture(cands[:1]) is None


# --- EmulationSource ---------------------------------------------------------
class Clock(object):
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


def emulation(tmp_path, monkeypatch, stamps, **kw):
    """Source over packets at `stamps` (s), with a fake clock that sleep() advances."""
    data = shb() + idb() + b''.join(epb(frame(b'%d' % i), int(t * 1e6))
                                    for i, t in enumerate(stamps))
    clock = Clock()
    sleeps = []

    def sleep(s):
        sleeps.append(s)
        clock.t += s
    monkeypatch.setattr(time, 'sleep', sleep)
    src = EmulationSource(write(tmp_path, data), clock=clock, **kw)
    src.open()
    return src, clock, sleeps


def test_replay_timing_and_loop(tmp_path, monkeypatch):
    src, clock, sleeps = emulation(tmp_path, monkeypatch, [10.0, 10.5, 30.0], timeout=1.0)
    assert src.read() == [b'0']                   # first packet at once
    assert src.read() == [b'1'] and sleeps == [0.5]
    # a 19.5 s gap is capped at MAX_GAP_SEC, waited in timeout-sized slices
    got = [src.read() for _ in range(5)]
    assert got == [[], [], [], [], [b'2']]
    assert sleeps[1:] == [1.0] * 5
    # end of capture: LOOP_GAP_SEC pause, then from the start again
    assert src.read() == [b'0'] and sleeps[-1] == EmulationSource.LOOP_GAP_SEC
    assert src.read() == [b'1']


def test_replay_never_waits_for_past_or_disordered_packets(tmp_path, monkeypatch):
    src, clock, sleeps = emulation(tmp_path, monkeypatch, [5.0, 4.0])
    assert src.read() == [b'0']
    assert src.read() == [b'1']
    assert sleeps == []


def test_address_open_close(tmp_path, monkeypatch):
    src, _, _ = emulation(tmp_path, monkeypatch, [0.0])
    assert src.address == src._path
    src.close()
    assert src.address is None
    src.close()


def test_default_path_is_bundled():
    assert EmulationSource()._path == bundled_capture()


@pytest.mark.parametrize('content, msg', [
    (None, 'No such file'),
    (b'garbage!' * 4, 'not a pcapng'),
    (shb() + idb(), 'no UDP packets from port 2433'),
])
def test_open_errors_are_oserror(tmp_path, content, msg):
    path = str(tmp_path / 'x.pcapng')
    if content is not None:
        with open(path, 'wb') as fp:
            fp.write(content)
    src = EmulationSource(path)
    with pytest.raises(OSError, match=msg):
        src.open()
    assert src.address is None


def test_open_without_bundled_capture(monkeypatch):
    monkeypatch.setattr('ulmo.data.bundled_capture', lambda: None)
    with pytest.raises(OSError, match='no capture file bundled'):
        EmulationSource().open()


def test_ulmo_data_replays_synthetic_capture():
    u = UlmoData(EmulationSource(SYNTHETIC, timeout=0.05))
    u.start()
    try:
        deadline = time.time() + 5
        while u.getAll()['course'][0] is None and time.time() < deadline:
            time.sleep(0.01)
        assert u.getAll()['course'][1] is True
        assert u._listener.name == 'ulmo-emulation'
        assert u.address == SYNTHETIC
    finally:
        u.stop(timeout=2)
    assert not u._listener.is_alive()
