"""UlmoData recovering from a source that fails while running."""
import logging
import time

from ulmo.data import UlmoData

RMC_STR = "$GPRMC,105746,A,4106.48159,N,00115.12580,E,0.0,310.2,271122,1.1,E,A*16"
DELAY = 0.01


def wait_for(cond, timeout=2.0):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.01)
    return cond()


class FlakySource(object):
    """Scripted source: each open()/read() takes the next scripted result.

    An exception in a script is raised; read() returns [] once its script is
    exhausted, open() then uses `open_default`.
    """
    name = 'fake'
    address = None

    def __init__(self, reads=(), opens=(), open_default=None):
        self.reads = list(reads)
        self.opens = list(opens)
        self.open_default = open_default
        self.open_calls = 0
        self.close_calls = 0

    def open(self):
        self.open_calls += 1
        result = self.opens.pop(0) if self.opens else self.open_default
        if isinstance(result, Exception):
            raise result

    def read(self):
        if not self.reads:
            time.sleep(DELAY)
            return []
        result = self.reads.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    def close(self):
        self.close_calls += 1


def test_read_error_reopens_and_resumes(caplog):
    src = FlakySource(reads=[[b"first"], OSError("unplugged"), [RMC_STR.encode()]],
                      opens=[None, OSError("not yet"), None])
    u = UlmoData(src, reopen_delay=DELAY)
    with caplog.at_level(logging.WARNING, logger='ulmo.data'):
        u.start()
        try:
            assert wait_for(lambda: u.getDataValue('course') == 310.2)
        finally:
            u.stop(timeout=2)
    assert [p for _, p in u._queue] == ["first", RMC_STR]
    assert src.open_calls == 3          # start, failed retry, good retry
    assert src.close_calls == 2         # on the read error, on stop
    assert 'fake input failed: unplugged' in caplog.text
    assert 'fake input reopened' in caplog.text
    assert u._listener.name == 'ulmo-fake'


def test_stop_while_reopening():
    src = FlakySource(reads=[OSError("gone")], opens=[None], open_default=OSError("still gone"))
    u = UlmoData(src, reopen_delay=DELAY)
    u.start()
    assert wait_for(lambda: src.open_calls >= 3)
    u.stop(timeout=2)
    assert not u._listener.is_alive()
