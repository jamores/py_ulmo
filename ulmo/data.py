"""ULMO data acquisition: NMEA 0183 sentences received over UDP, a serial line,
or replayed from a capture file (emulation)."""
import collections
import logging
import os
import socket
import threading
import time

import pynmea2

from ulmo import pcap

_log = logging.getLogger(__name__)


def split_sentences(payload):
    """Split a raw payload into individual '$'-prefixed NMEA sentences.

    A single UDP packet may carry several sentences separated by CR/LF. Any text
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


def _mwv(name):
    """MWV getter: None when the sentence is flagged invalid (status V)."""
    get = _float(name)
    return lambda msg: get(msg) if msg.status == 'A' else None


# MWV wind speed units -> knots: N knots, K km/h, M m/s, S statute mph
_KN_PER_UNIT = {'N': 1.0, 'K': 1 / 1.852, 'M': 3600 / 1852.0, 'S': 1609.344 / 1852}


def _mwv_speed(msg):
    """MWV wind speed in knots, whatever unit the sentence uses."""
    speed = _mwv('wind_speed')(msg)
    factor = _KN_PER_UNIT.get(msg.wind_speed_units)
    return None if speed is None or factor is None else speed * factor


def _vhw_speed(msg):
    """VHW speed through water in knots, from the km/h field if knots is empty."""
    if msg.water_speed_knots is not None:
        return float(msg.water_speed_knots)
    if msg.water_speed_km is not None:
        return float(msg.water_speed_km) / 1.852
    return None


def _fmt_angle(v):
    return '%03d' % (int(round(v)) % 360)


def sentence_key(msg):
    """Storage key of a parsed sentence: its type, talker ignored.

    MWV carries either apparent (reference R) or true (T) wind, and instruments
    usually send both alternately: they are kept apart as MWVR / MWVT.
    """
    msg_type = getattr(msg, 'sentence_type', '').upper()
    if msg_type == 'MWV':
        msg_type += (getattr(msg, 'reference', None) or '').upper()
    return msg_type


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
          _fmt_angle),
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
    Field('stw', 'STW', 'kn', None,
          (('VHW', _vhw_speed),),
          lambda v: '%.1f' % v),
    Field('hdg', 'HDG', '°T', None,
          (('VHW', _float('heading_true')),),
          _fmt_angle),
    Field('hdg_m', 'HDG', '°M', None,
          (('VHW', _float('heading_magnetic')),),
          _fmt_angle),
    Field('awa', 'AWA', '°', None,
          (('MWVR', _mwv('wind_angle')),),
          _fmt_angle),
    Field('aws', 'AWS', 'kn', None,
          (('MWVR', _mwv_speed),),
          lambda v: '%.1f' % v),
    Field('twa', 'TWA', '°', None,
          (('MWVT', _mwv('wind_angle')),),
          _fmt_angle),
    Field('tws', 'TWS', 'kn', None,
          (('MWVT', _mwv_speed),),
          lambda v: '%.1f' % v),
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

        msg_type = sentence_key(msg)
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


class UdpSource(object):
    """NMEA sentences received as UDP datagrams (one datagram = one chunk)."""
    name = 'udp'
    IP = "0.0.0.0"
    PORT = 2433
    BUFF_LEN = 1024
    # Bounds how long stop() waits for the listener to notice the stop request
    TIMEOUT_SEC = 1.0

    def __init__(self, ip=IP, port=PORT, timeout=TIMEOUT_SEC):
        self._ip = ip
        self._port = port
        self._timeout = timeout
        self._socket = None

    @property
    def address(self):
        """(ip, port) the socket is bound to, or None while closed."""
        return self._socket.getsockname() if self._socket is not None else None

    def open(self):
        """Bind the socket. Raises OSError if it cannot be bound."""
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.bind((self._ip, self._port))
        except OSError:
            sock.close()
            raise
        sock.settimeout(self._timeout)
        self._socket = sock

    def read(self):
        """Wait up to `timeout` for one datagram: [bytes], or [] on timeout."""
        try:
            data, _addr = self._socket.recvfrom(self.BUFF_LEN)
        except socket.timeout:
            return []
        return [data]

    def close(self):
        if self._socket is not None:
            self._socket.close()
            self._socket = None


class SerialSource(object):
    """NMEA sentences read from a serial line (e.g. a 3.3 V TTL UART).

    The line is a byte stream, so a sentence may arrive split across reads:
    only complete newline-terminated lines are returned, a trailing partial
    line is kept for the next read.
    """
    name = 'serial'
    DEVICE = "/dev/serial0"
    BAUDRATE = 4800  # NMEA 0183 standard rate
    TIMEOUT_SEC = 1.0
    # NMEA sentences are at most 82 chars; a longer unterminated line is noise
    MAX_LINE = 1024

    def __init__(self, device=DEVICE, baudrate=BAUDRATE, timeout=TIMEOUT_SEC):
        self._device = device
        self._baudrate = baudrate
        self._timeout = timeout
        self._serial = None
        self._buffer = b''

    @property
    def address(self):
        """Device name while open, else None."""
        return self._device if self._serial is not None else None

    def open(self):
        """Open the device (a path or a pyserial URL such as 'loop://').

        Raises OSError (serial.SerialException) if it cannot be opened.
        """
        import serial  # only needed for serial input
        self._serial = serial.serial_for_url(self._device, baudrate=self._baudrate,
                                             timeout=self._timeout)
        self._buffer = b''

    def read(self):
        """Wait up to `timeout` for data: the complete lines received, maybe []."""
        data = self._serial.read(self._serial.in_waiting or 1)
        if not data:
            return []
        lines = (self._buffer + data).split(b'\n')
        self._buffer = lines.pop()
        if len(self._buffer) > self.MAX_LINE:
            _log.debug("dropping %d bytes without line end", len(self._buffer))
            self._buffer = b''
        return [line for line in lines if line.strip()]

    def close(self):
        if self._serial is not None:
            self._serial.close()
            self._serial = None


def bundled_capture(candidates=None):
    """Path of the capture replayed by default in emulation, or None if missing.

    Installed wheels ship it inside the package (see setup.py); a source
    checkout uses the copy under tests/test_in.
    """
    if candidates is None:
        here = os.path.dirname(os.path.abspath(__file__))
        candidates = (os.path.join(here, 'capture', EmulationSource.CAPTURE_NAME),
                      os.path.join(here, os.pardir, 'tests', 'test_in', EmulationSource.CAPTURE_NAME))
    return next((os.path.normpath(c) for c in candidates if os.path.isfile(c)), None)


class EmulationSource(object):
    """NMEA sentences replayed from a pcapng capture, for demos without a GPS.

    The UDP payloads sent from `sport` are returned one per read() with the
    capture's original timing, and the capture is replayed in a loop.
    """
    name = 'emulation'
    CAPTURE_NAME = 'capture_synthetic.pcapng'
    SPORT = 2433
    TIMEOUT_SEC = 1.0
    # pause between the end of the capture and its next replay
    LOOP_GAP_SEC = 1.0
    # longest wait between two packets (bounds idle gaps in a real capture)
    MAX_GAP_SEC = 5.0

    def __init__(self, path=None, sport=SPORT, timeout=TIMEOUT_SEC, clock=time.monotonic):
        self._path = path if path is not None else bundled_capture()
        self._sport = sport
        self._timeout = timeout
        self._clock = clock
        self._packets = None
        self._index = 0
        self._due = 0.0

    @property
    def address(self):
        """Capture file path while open, else None."""
        return self._path if self._packets is not None else None

    def open(self):
        """Load the capture. Raises OSError if it is missing, unreadable or empty."""
        if self._path is None:
            raise FileNotFoundError('no capture file bundled for emulation')
        try:
            packets = pcap.read_udp(self._path, self._sport)
        except ValueError as exc:
            raise OSError(str(exc)) from exc
        if not packets:
            raise OSError('%s: no UDP packets from port %d' % (self._path, self._sport))
        self._packets = packets
        self._index = 0
        self._due = self._clock()

    def read(self):
        """Wait up to `timeout` for the next packet: [bytes], or [] if not due yet."""
        wait = self._due - self._clock()
        if wait > 0:
            time.sleep(min(wait, self._timeout))
            if self._due > self._clock():
                return []
        t, payload = self._packets[self._index]
        self._index += 1
        if self._index < len(self._packets):
            gap = min(max(self._packets[self._index][0] - t, 0.0), self.MAX_GAP_SEC)
        else:
            self._index, gap = 0, self.LOOP_GAP_SEC
        self._due += gap
        return [payload]

    def close(self):
        self._packets = None


class UlmoData(object):
    """Collects NMEA data from a source (UdpSource, SerialSource, EmulationSource) in a thread.

    source: object with open(), read() -> [bytes chunk, ...] (waiting at most
    a short timeout), close() and an `address` property. read() or open()
    raising OSError makes the listener close the source and reopen it every
    `reopen_delay` seconds until it succeeds or stop() is called.
    """
    QUEUE_SIZE = 100
    REOPEN_DELAY_SEC = 2.0

    def __init__(self, source=None, queue_size=QUEUE_SIZE, reopen_delay=REOPEN_DELAY_SEC):
        self._source = source if source is not None else UdpSource()
        self._reopen_delay = reopen_delay
        # Raw (timestamp, payload) chunks; the oldest are dropped when full.
        self._queue = collections.deque(maxlen=queue_size)
        self._nmeadata = NmeaData()
        self._listener = None
        self._listener_event = threading.Event()

    @property
    def source(self):
        return self._source

    @property
    def address(self):
        """Where the source receives data (see its `address`), None when closed."""
        return self._source.address

    def start(self):
        """Open the source and start the listener thread.

        Raises OSError if the source cannot be opened.
        """
        if self._listener is not None and self._listener.is_alive():
            raise RuntimeError("listener already running")
        self._source.open()
        self._listener_event.clear()
        self._listener = threading.Thread(target=self._worker, daemon=True,
                                          name='ulmo-' + self._source.name)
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
                    chunks = self._source.read()
                except OSError as exc:
                    _log.warning("%s input failed: %s; reopening", self._source.name, exc)
                    self._reopen()
                    continue
                for chunk in chunks:
                    self._handle_packet(time.time(), chunk)
        finally:
            self._source.close()

    def _reopen(self):
        """Close the source, then retry opening it until it works or stop()."""
        self._source.close()
        while not self._listener_event.wait(self._reopen_delay):
            try:
                self._source.open()
            except OSError as exc:
                _log.debug("%s reopen failed: %s", self._source.name, exc)
                continue
            _log.warning("%s input reopened", self._source.name)
            return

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
