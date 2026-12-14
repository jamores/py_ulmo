import socket
import time

import pytest

from ulmo.data import UdpSource, UlmoData

RMC_STR = "$GPRMC,105746,A,4106.48159,N,00115.12580,E,0.0,310.2,271122,1.1,E,A*16"
GGA_STR = "$GPGGA,184353.07,1929.045,S,02410.506,E,1,04,2.6,100.00,M,-33.9,M,,0000*6D"
LOCALHOST = "127.0.0.1"
TOUT = 0.05


def wait_for(cond, timeout=2.0):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.01)
    return cond()


def udp_data(port=0, **kwargs):
    return UlmoData(UdpSource(LOCALHOST, port, timeout=TOUT), **kwargs)


@pytest.fixture
def ulmo():
    u = udp_data()
    u.start()
    yield u
    u.stop(timeout=2)
    assert not u._listener.is_alive()


@pytest.fixture
def sender():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    yield s
    s.close()


def test_receive_rmc(ulmo, sender):
    for _ in range(10):
        sender.sendto(RMC_STR.encode(), ulmo.address)
    assert wait_for(lambda: len(ulmo._queue) == 10)
    assert ulmo.getDataValue('speed') == 0.0
    assert ulmo.getDataValue('course') == 310.2
    assert ulmo._nmeadata.isDataFresh() is True
    assert ulmo.getAll()['course'] == ['310', True]


def test_multiple_sentences_per_packet(ulmo, sender):
    sender.sendto((GGA_STR + "\r\n" + RMC_STR + "\r\n").encode(), ulmo.address)
    assert wait_for(lambda: ulmo.getDataValue('course') == 310.2)
    assert len(ulmo._queue) == 1


def test_bad_packets_do_not_kill_listener(ulmo, sender):
    sender.sendto(b"\xff\xfe garbage", ulmo.address)
    sender.sendto(b"$GPRMC,broken*00", ulmo.address)
    sender.sendto(RMC_STR.encode(), ulmo.address)
    assert wait_for(lambda: ulmo.getDataValue('course') == 310.2)
    assert ulmo._listener.is_alive()


def test_queue_drops_oldest(sender):
    u = udp_data(queue_size=3)
    u.start()
    try:
        for i in range(5):
            sender.sendto(("%d" % i).encode(), u.address)
        assert wait_for(lambda: len(u._queue) == 3 and u._queue[-1][1] == "4")
        assert [p for _, p in u._queue] == ["2", "3", "4"]
    finally:
        u.stop(timeout=2)


def test_data_keys_and_unknown_key():
    u = udp_data()
    assert {'course', 'speed', 'time', 'sats', 'fix', 'alt', 'lat', 'lon',
            'stw', 'hdg', 'hdg_m', 'awa', 'aws', 'twa', 'tws'} == u.getDataKeys()
    assert [f['key'] for f in u.fields()][:2] == ['speed', 'course']
    assert u.getDataValue('course') == 0.0
    assert u.getDataValue('unknown') is None


def test_timeout_then_clean_stop(ulmo):
    # no traffic: the listener loops on socket timeouts until stopped
    time.sleep(TOUT * 4)
    assert ulmo._listener.is_alive()


def test_address_before_start():
    assert udp_data().address is None


def test_stop_before_start():
    udp_data().stop()


def test_bind_failure_raises():
    busy = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    busy.bind((LOCALHOST, 0))
    try:
        u = udp_data(busy.getsockname()[1])
        with pytest.raises(OSError):
            u.start()
        assert u.address is None
        assert u._listener is None
    finally:
        busy.close()


def test_start_twice_raises(ulmo):
    with pytest.raises(RuntimeError):
        ulmo.start()


def test_restart_after_stop():
    u = udp_data()
    u.start()
    u.stop(timeout=2)
    u.start()
    assert u._listener.is_alive()
    u.stop(timeout=2)
    assert not u._listener.is_alive()


def test_default_source_is_udp():
    u = UlmoData()
    assert isinstance(u.source, UdpSource)
    assert u.source.address is None


def test_address_cleared_after_stop():
    u = udp_data()
    u.start()
    assert u.address[0] == LOCALHOST
    u.stop(timeout=2)
    assert u.address is None
    assert u._listener.name == 'ulmo-udp'
