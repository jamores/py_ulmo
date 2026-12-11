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


class NmeaData(object):
    TARGET_MSGS = {'RMC'}
    DATA_KEYS = {'course', 'speed'}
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

    def _field(self, msg_type, field):
        msg = self._last_msg[msg_type]
        return 0.0 if msg is None else getattr(msg, field)

    @property
    def course(self):
        return self._field('RMC', 'true_course')

    @property
    def speed(self):
        return self._field('RMC', 'spd_over_grnd')

    def isDataFresh(self, msg='RMC', now=None):
        """True if `msg` was received within FRESH_DATA_SECONDS of `now`.

        `now` defaults to the current time.
        """
        t = self._last_msg_t.get(msg)
        if t is None:
            return False
        if now is None:
            now = time.time()
        return abs(now - t) <= self.FRESH_DATA_SECONDS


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
        """Return the value of `key` (e.g. 'speed', 'course'), or None if unknown."""
        if key in self._nmeadata.DATA_KEYS:
            return getattr(self._nmeadata, key)
        return None
