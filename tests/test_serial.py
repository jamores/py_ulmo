import logging
import os
import time

import pytest

from ulmo.data import SerialSource, UlmoData

RMC_STR = "$GPRMC,105746,A,4106.48159,N,00115.12580,E,0.0,310.2,271122,1.1,E,A*16"
GGA_STR = "$GPGGA,184353.07,1929.045,S,02410.506,E,1,04,2.6,100.00,M,-33.9,M,,0000*6D"
RMC = (RMC_STR + "\r\n").encode()
GGA = (GGA_STR + "\r\n").encode()
LOOP = "loop://"
TOUT = 0.05


def wait_for(cond, timeout=2.0):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.01)
    return cond()


@pytest.fixture
def source():
    src = SerialSource(LOOP, timeout=TOUT)
    src.open()
    yield src
    src.close()


@pytest.fixture
def ulmo():
    u = UlmoData(SerialSource(LOOP, timeout=TOUT))
    u.start()
    yield u
    u.stop(timeout=2)
    assert not u._listener.is_alive()


# --- SerialSource on its own ------------------------------------------------
def test_read_complete_lines(source):
    source._serial.write(GGA + RMC)
    assert source.read() == [GGA_STR.encode() + b"\r", RMC_STR.encode() + b"\r"]


def test_partial_line_kept_for_next_read(source):
    source._serial.write(RMC[:30])
    assert source.read() == []
    source._serial.write(RMC[30:])
    assert source.read() == [RMC_STR.encode() + b"\r"]


def test_read_timeout_returns_nothing(source):
    t0 = time.time()
    assert source.read() == []
    assert time.time() - t0 >= TOUT * 0.5


def test_blank_lines_skipped(source):
    source._serial.write(b"\r\n\n\r\n")
    assert source.read() == []


def test_overlong_line_dropped(source):
    source._serial.write(b"x" * (SerialSource.MAX_LINE + 1))
    assert source.read() == []
    assert source._buffer == b""
    source._serial.write(b"tail\n")
    assert source.read() == [b"tail"]


def test_address_and_close():
    src = SerialSource(LOOP, baudrate=9600, timeout=TOUT)
    assert src.address is None
    src.open()
    assert src.address == LOOP
    assert src._serial.baudrate == 9600
    src.close()
    assert src.address is None
    src.close()  # idempotent


def test_reopen_clears_partial_line(source):
    source._serial.write(b"$GPRMC,partial")
    assert source.read() == []
    source.close()
    source.open()
    assert source._buffer == b""


# --- UlmoData reading a serial line -----------------------------------------
def test_receive_over_serial(ulmo):
    ulmo.source._serial.write(GGA + RMC)
    assert wait_for(lambda: ulmo.getDataValue('course') == 310.2)
    assert ulmo.getDataValue('sats') == '04'
    assert ulmo.getAll()['course'] == ['310', True]
    assert ulmo._listener.name == 'ulmo-serial'


def test_sentence_split_across_writes(ulmo):
    ulmo.source._serial.write(RMC[:20])
    time.sleep(TOUT * 3)
    assert len(ulmo._queue) == 0
    ulmo.source._serial.write(RMC[20:])
    assert wait_for(lambda: ulmo.getDataValue('course') == 310.2)
    assert len(ulmo._queue) == 1


def test_bad_lines_do_not_kill_listener(ulmo):
    ulmo.source._serial.write(b"\xff\xfe garbage\r\n$GPRMC,broken*00\r\n")
    ulmo.source._serial.write(RMC)
    assert wait_for(lambda: ulmo.getDataValue('course') == 310.2)
    assert ulmo._listener.is_alive()


def test_open_failure_raises():
    u = UlmoData(SerialSource("/nonexistent/ttyULMO", timeout=TOUT))
    with pytest.raises(OSError):
        u.start()
    assert u.address is None
    assert u._listener is None


def test_real_tty_and_disconnect(caplog):
    # a pseudo-terminal stands in for a UART: we write to the master end
    master, slave = os.openpty()
    try:
        u = UlmoData(SerialSource(os.ttyname(slave), timeout=TOUT), reopen_delay=10)
        u.start()
        try:
            os.write(master, RMC)
            assert wait_for(lambda: u.getDataValue('course') == 310.2)
            # hang up the line: reads fail and the listener starts reopening
            with caplog.at_level(logging.WARNING, logger='ulmo.data'):
                os.close(master)
                master = None
                assert wait_for(lambda: 'serial input failed' in caplog.text)
            assert u._listener.is_alive()
        finally:
            u.stop(timeout=2)
        assert not u._listener.is_alive()
    finally:
        os.close(slave)
        if master is not None:
            os.close(master)
