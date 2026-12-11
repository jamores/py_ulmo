"""ULMO data acquisition: NMEA 0183 sentences received over UDP."""
import collections
import logging
import socket
import threading
import time

import pynmea2

_log = logging.getLogger(__name__)


def split_sentences(payload):
    """Split a raw UDP payload into individual '$'-prefixed NMEA sentences.

    A single packet may carry several sentences separated by CR/LF. Any text
    before the first '$' is not a sentence and is discarded.
    """
    payload = payload.replace('\r', '').replace('\n', '')
    return ['$' + s for s in payload.split('$')[1:] if s]


# ---------------------------------------------------------------------------
# Displayable fields
# ---------------------------------------------------------------------------
def _attr(name):
    return lambda msg: getattr(msg, name)


def _float(name):
    """Numeric getter; VTG fields are Decimal while RMC ones are float."""
    def get(msg):
        value = getattr(msg, name)
        return None if value is None else float(value)
    return get


def _coord(name, raw):
    """lat/lon getter; pynmea2 reports an empty position as 0.0, we want None."""
    return lambda msg: getattr(msg, name) if getattr(msg, raw) else None


def _fmt_dm(value, hemis, deg_digits):
    """Decimal degrees -> degrees and decimal minutes, e.g. 41°06.482'N."""
    hemi = hemis[0] if value >= 0 else hemis[1]
    value = abs(value)
    deg = int(value)
    minutes = (value - deg) * 60
    return "%0*d°%06.3f'%s" % (deg_digits, deg, minutes, hemi)


_FIX_NAMES = {0: 'NO FIX', 1: 'GPS', 2: 'DGPS', 4: 'RTK', 5: 'RTK F', 6: 'DR'}

Field = collections.namedtuple('Field', 'key label unit default sources fmt')
"""A displayable value.

sources: ((sentence_type, extractor), ...) in order of preference; the value is
taken from the most recently received of these sentences.
default: raw value reported before any source sentence was received.
fmt: raw value -> display text.
"""

FIELDS = (
    Field('speed', 'SPEED', 'kn', 0.0,
          (('RMC', _attr('spd_over_grnd')), ('VTG', _float('spd_over_grnd_kts'))),
          lambda v: '%.1f' % v),
    Field('course', 'COURSE', '°', 0.0,
          (('RMC', _attr('true_course')), ('VTG', _float('true_track'))),
          lambda v: '%03d' % (int(round(v)) % 360)),
    Field('time', 'TIME', 'UTC', None,
          (('ZDA', _attr('timestamp')), ('RMC', _attr('timestamp'))),
          lambda v: v.strftime('%H:%M:%S')),
    Field('sats', 'SATS', '', None,
          (('GGA', _attr('num_sats')),),
          lambda v: '%d' % int(v)),
    Field('fix', 'FIX', '', None,
          (('GGA', _attr('gps_qual')),),
          lambda v: _FIX_NAMES.get(int(v), str(v))),
    Field('alt', 'ALT', 'm', None,
          (('GGA', _attr('altitude')),),
          lambda v: '%.1f' % v),
    Field('lat', 'LAT', '', None,
          (('RMC', _coord('latitude', 'lat')), ('GGA', _coord('latitude', 'lat'))),
          lambda v: _fmt_dm(v, 'NS', 2)),
    Field('lon', 'LON', '', None,
          (('RMC', _coord('longitude', 'lon')), ('GGA', _coord('longitude', 'lon'))),
          lambda v: _fmt_dm(v, 'EW', 3)),
)
FIELDS_BY_KEY = {f.key: f for f in FIELDS}

# errors raised by pynmea2's lazy field conversion or by a formatter
_VALUE_ERRORS = (ValueError, TypeError, AttributeError, IndexError)


class NmeaData(object):
    TARGET_MSGS = {s for f in FIELDS for s, _ in f.sources}
    DATA_KEYS = set(FIELDS_BY_KEY)
    FRESH_DATA_SECONDS = 3

    def __init__(self):
        self._last_msg = dict.fromkeys(self.TARGET_MSGS)
        self._last_msg_t = dict.fromkeys(self.TARGET_MSGS)
        self._lock = threading.Lock()

    def feed_msg(self, msg_timestamp, msg_string):
        """Parse one NMEA sentence and store it if it is a target message.

        Returns True if the sentence was stored. Malformed sentences are
        ignored rather than raised, so one bad sentence cannot stop a reader.
        """
        try:
            msg = pynmea2.parse(msg_string)
        except pynmea2.ParseError as exc:
            _log.debug("ignoring unparsable NMEA sentence %r: %s", msg_string, exc)
            return False

        msg_type = getattr(msg, 'sentence_type', '').upper()
        if msg_type not in self.TARGET_MSGS:
            return False
        with self._lock:
            self._last_msg[msg_type] = msg
            self._last_msg_t[msg_type] = msg_timestamp
        return True

    def _extract(self, field):
        """(raw value, source sentence type) for `field`.

        Uses the most recently received source sentence (ties go to the
        preferred one). Returns (field.default, None) when there is none, and a
        None value when the sentence field is empty or invalid.
        """
        best = None
        with self._lock:
            for msg_type, getter in field.sources:
                msg = self._last_msg[msg_type]
                if msg is None:
                    continue
                t = self._last_msg_t[msg_type]
                if best is None or t > best[0]:
                    best = (t, msg_type, msg, getter)
        if best is None:
            return field.default, None
        _, msg_type, msg, getter = best
        try:
            return getter(msg), msg_type
        except _VALUE_ERRORS:
            return None, msg_type

    def value(self, key):
        """Raw value of field `key` (KeyError if unknown)."""
        return self._extract(FIELDS_BY_KEY[key])[0]

    @property
    def course(self):
        return self.value('course')

    @property
    def speed(self):
        return self.value('speed')

    def isDataFresh(self, msg='RMC', now=None):
        """True if sentence `msg` was received within FRESH_DATA_SECONDS of `now`.

        `now` defaults to the current time.
        """
        t = self._last_msg_t.get(msg)
        if t is None:
            return False
        if now is None:
            now = time.time()
        return abs(now - t) <= self.FRESH_DATA_SECONDS

    @staticmethod
    def fields():
        """Describe the displayable fields: [{'key', 'label', 'unit'}, ...]."""
        return [{'key': f.key, 'label': f.label, 'unit': f.unit} for f in FIELDS]

    def getAll(self, now=None):
        """Display state of every field: {key: [text or None, fresh]}.

        text is None when no valid value is available; fresh is True only for
        a valid value whose source sentence is fresh.
        """
        if now is None:
            now = time.time()
        result = {}
        for field in FIELDS:
            value, msg_type = self._extract(field)
            text = None
            if msg_type is not None and value is not None:
                try:
                    text = field.fmt(value)
                except _VALUE_ERRORS:
                    text = None
            fresh = text is not None and self.isDataFresh(msg_type, now)
            result[field.key] = [text, fresh]
        return result


class UlmoData(object):
    QUEUE_SIZE = 100
    SERVER_IP = "54.0.20.1"
    SERVER_PORT = 2433
    SOCKET_BUFF_LEN = 1024
    # Bounds how long stop() waits for the listener to notice the stop request
    SOCKET_TOUT_SEC = 1.0

    def __init__(self, ip=SERVER_IP, port=SERVER_PORT,
                 sock_timeout=SOCKET_TOUT_SEC, queue_size=QUEUE_SIZE):
        self._server_ip = ip
        self._server_port = port
        self._sock_timeout = sock_timeout
        # Raw (timestamp, payload) packets; the oldest are dropped when full.
        self._queue = collections.deque(maxlen=queue_size)
        self._nmeadata = NmeaData()
        self._listener = None
        self._listener_event = threading.Event()
        self._socket = None

    @property
    def address(self):
        """(ip, port) the listener is bound to, or None before start()."""
        return self._socket.getsockname() if self._socket is not None else None

    def start(self):
        """Bind the UDP socket and start the listener thread.

        Raises OSError if the socket cannot be bound.
        """
        if self._listener is not None and self._listener.is_alive():
            raise RuntimeError("listener already running")
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.bind((self._server_ip, self._server_port))
        except OSError:
            sock.close()
            raise
        sock.settimeout(self._sock_timeout)
        self._socket = sock
        self._listener_event.clear()
        self._listener = threading.Thread(target=self._worker, name='ulmo-udp', daemon=True)
        self._listener.start()

    def stop(self, timeout=None):
        """Stop the listener thread and wait for it to finish."""
        self._listener_event.set()
        if self._listener is not None:
            self._listener.join(timeout)

    def _worker(self):
        try:
            while not self._listener_event.is_set():
                try:
                    data_raw, _addr = self._socket.recvfrom(self.SOCKET_BUFF_LEN)
                except socket.timeout:
                    continue
                self._handle_packet(time.time(), data_raw)
        finally:
            self._socket.close()

    def _handle_packet(self, timestamp, data_raw):
        data = data_raw.decode('ascii', errors='replace')
        self._queue.append((timestamp, data))
        for sentence in split_sentences(data):
            self._nmeadata.feed_msg(timestamp, sentence)

    def getDataKeys(self):
        """Return the set of data keys that getDataValue() accepts."""
        return self._nmeadata.DATA_KEYS

    def getDataValue(self, key):
        """Return the raw value of `key` (e.g. 'speed', 'course'), or None if unknown."""
        if key in self._nmeadata.DATA_KEYS:
            return self._nmeadata.value(key)
        return None

    def fields(self):
        """See NmeaData.fields()."""
        return self._nmeadata.fields()

    def getAll(self, now=None):
        """See NmeaData.getAll()."""
        return self._nmeadata.getAll(now)
