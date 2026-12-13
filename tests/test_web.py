import gzip
import http.client
import json
import os
import re
import runpy
import signal
import socket
import sys
import threading
import time

import pytest

from ulmo import web
from ulmo.data import EmulationSource, SerialSource, UdpSource, bundled_capture

FIELDS = [{'key': 'speed', 'label': 'SPEED', 'unit': 'kn'},
          {'key': 'course', 'label': 'COURSE', 'unit': '°'}]


class FakeSource(object):
    def __init__(self):
        self.values = {'speed': ['5.4', True], 'course': [None, False]}

    def fields(self):
        return FIELDS

    def getAll(self):
        return self.values


@pytest.fixture
def server():
    srv = web.UlmoServer(('127.0.0.1', 0), FakeSource())
    t = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    t.start()
    yield srv
    srv.shutdown()
    srv.server_close()
    t.join(2)


def request(srv, path, headers=None, conn=None):
    c = conn or http.client.HTTPConnection(*srv.server_address, timeout=5)
    c.request('GET', path, headers=headers or {})
    r = c.getresponse()
    body = r.read()
    if conn is None:
        c.close()
    return r, body


@pytest.mark.parametrize("path,fname,ctype", [
    ('/', 'index.html', 'text/html'),
    ('/config', 'config.html', 'text/html'),
    ('/static/ulmo.css', 'ulmo.css', 'text/css'),
    ('/static/common.js', 'common.js', 'application/javascript'),
    ('/static/view.js', 'view.js', 'application/javascript'),
    ('/static/config.js', 'config.js', 'application/javascript'),
])
def test_static_routes(server, path, fname, ctype):
    r, body = request(server, path)
    assert r.status == 200
    assert r.getheader('Content-Type').startswith(ctype)
    assert r.getheader('Cache-Control') == 'no-cache'
    assert r.getheader('ETag')
    assert r.getheader('Content-Encoding') is None
    with open(os.path.join(web.WWW_DIR, fname), 'rb') as fp:
        assert body == fp.read()


def test_pages_reference_only_routed_files():
    for page in ('index.html', 'config.html'):
        with open(os.path.join(web.WWW_DIR, page)) as fp:
            refs = re.findall(r'(?:src|href)="(/[^"]*)"', fp.read())
        assert '/static/common.js' in refs
        assert all(ref in web.ROUTES for ref in refs), refs
    # every file shipped in www/ is reachable
    assert set(web.ROUTES.values()) == set(os.listdir(web.WWW_DIR))


def test_gzip(server):
    r, body = request(server, '/static/view.js', {'Accept-Encoding': 'gzip, deflate'})
    assert r.getheader('Content-Encoding') == 'gzip'
    assert r.getheader('Vary') == 'Accept-Encoding'
    plain = server.assets['/static/view.js'].body
    assert gzip.decompress(body) == plain
    assert len(body) < len(plain)


def test_etag_not_modified(server):
    r, _ = request(server, '/')
    r2, body = request(server, '/', {'If-None-Match': r.getheader('ETag')})
    assert r2.status == 304
    assert body == b''
    r3, _ = request(server, '/', {'If-None-Match': '"other"'})
    assert r3.status == 200


def test_query_string_ignored(server):
    r, _ = request(server, '/?nocache=1')
    assert r.status == 200


def test_api_fields(server):
    r, body = request(server, '/api/fields')
    assert r.status == 200
    assert r.getheader('Content-Type') == 'application/json'
    assert json.loads(body) == FIELDS


def test_api_data(server):
    before = time.time()
    r, body = request(server, '/api/data')
    assert r.status == 200
    assert r.getheader('Cache-Control') == 'no-store'
    data = json.loads(body)
    assert data['v'] == {'speed': ['5.4', True], 'course': [None, False]}
    assert before - 1 <= data['t'] <= time.time() + 1
    server.source.values = {'speed': ['6.0', True]}
    assert json.loads(request(server, '/api/data')[1])['v'] == {'speed': ['6.0', True]}


@pytest.mark.parametrize("path", ['/nope', '/static/', '/static/../data.py',
                                  '/static/view.js/../../web.py', '/www/index.html', '/api'])
def test_not_found(server, path):
    r, body = request(server, path)
    assert r.status == 404
    assert body == b'not found'


def test_keep_alive(server):
    conn = http.client.HTTPConnection(*server.server_address, timeout=5)
    try:
        for _ in range(3):
            r, _ = request(server, '/api/data', conn=conn)
            assert r.status == 200
        r, _ = request(server, '/', {'If-None-Match': server.assets['/'].etag}, conn=conn)
        assert r.status == 304
        r, _ = request(server, '/api/data', conn=conn)
        assert r.status == 200
    finally:
        conn.close()


def test_custom_assets():
    asset = web.make_asset(b'hello', 'text/plain')
    srv = web.UlmoServer(('127.0.0.1', 0), FakeSource(), assets={'/': asset})
    try:
        assert set(srv.assets) == {'/', '/api/fields'}
    finally:
        srv.server_close()


def test_load_assets(tmp_path):
    (tmp_path / 'a.css').write_bytes(b'body{}')
    assets = web.load_assets(str(tmp_path), {'/x.css': 'a.css'})
    assert assets['/x.css'].body == b'body{}'
    assert assets['/x.css'].ctype.startswith('text/css')
    assert gzip.decompress(assets['/x.css'].gzbody) == b'body{}'


def test_parse_args():
    a = web.parse_args([])
    assert (a.host, a.http_port, a.source, a.nmea_ip, a.nmea_port) == ('0.0.0.0', 8080, 'udp', '0.0.0.0', 2433)
    assert (a.serial_dev, a.baud, a.pcap_file) == (None, None, None)
    a = web.parse_args(['--host', '127.0.0.1', '--http-port', '81', '--nmea-ip', '1.2.3.4', '--nmea-port', '9'])
    assert (a.host, a.http_port, a.nmea_ip, a.nmea_port) == ('127.0.0.1', 81, '1.2.3.4', 9)


def test_parse_args_serial():
    a = web.parse_args(['--source', 'serial'])
    assert (a.source, a.serial_dev, a.baud) == ('serial', '/dev/serial0', 4800)
    assert (a.nmea_ip, a.nmea_port) == (None, None)
    a = web.parse_args(['--source', 'serial', '--serial-dev', '/dev/ttyUSB0', '--baud', '9600'])
    assert (a.serial_dev, a.baud) == ('/dev/ttyUSB0', 9600)


def test_parse_args_emulation():
    a = web.parse_args(['--source', 'emulation'])
    assert (a.source, a.pcap_file) == ('emulation', bundled_capture())
    assert (a.nmea_ip, a.serial_dev) == (None, None)
    a = web.parse_args(['--source', 'emulation', '--pcap-file', '/tmp/x.pcapng'])
    assert a.pcap_file == '/tmp/x.pcapng'


def test_parse_args_emulation_without_bundled_capture(monkeypatch, capsys):
    monkeypatch.setitem(web._SOURCE_OPTS, 'emulation', {'pcap_file': None})
    with pytest.raises(SystemExit):
        web.parse_args(['--source', 'emulation'])
    assert 'no bundled capture found: give --pcap-file' in capsys.readouterr().err


@pytest.mark.parametrize('argv, bad', [
    (['--serial-dev', '/dev/ttyUSB0'], '--serial-dev only applies to --source serial'),
    (['--baud', '9600'], '--baud only applies to --source serial'),
    (['--source', 'serial', '--nmea-port', '9'], '--nmea-port only applies to --source udp'),
    (['--pcap-file', 'x.pcapng'], '--pcap-file only applies to --source emulation'),
    (['--source', 'emulation', '--baud', '9600'], '--baud only applies to --source serial'),
    (['--source', 'tcp'], "invalid choice: 'tcp'"),
])
def test_parse_args_rejects(argv, bad, capsys):
    with pytest.raises(SystemExit) as exc:
        web.parse_args(argv)
    assert exc.value.code == 2
    assert bad in capsys.readouterr().err


def test_make_source():
    src = web.make_source(web.parse_args(['--nmea-ip', '127.0.0.1', '--nmea-port', '9']))
    assert isinstance(src, UdpSource)
    assert (src._ip, src._port) == ('127.0.0.1', 9)
    src = web.make_source(web.parse_args(['--source', 'serial', '--serial-dev', 'loop://', '--baud', '9600']))
    assert isinstance(src, SerialSource)
    assert (src._device, src._baudrate) == ('loop://', 9600)
    src = web.make_source(web.parse_args(['--source', 'emulation', '--pcap-file', 'x.pcapng']))
    assert isinstance(src, EmulationSource)
    assert src._path == 'x.pcapng'


LOCAL_ARGS = ['--host', '127.0.0.1', '--http-port', '0', '--nmea-ip', '127.0.0.1', '--nmea-port', '0']


SERIAL_ARGS = ['--host', '127.0.0.1', '--http-port', '0', '--source', 'serial', '--serial-dev', 'loop://']


EMULATION_ARGS = ['--host', '127.0.0.1', '--http-port', '0', '--source', 'emulation']


@pytest.mark.parametrize('argv', [LOCAL_ARGS, SERIAL_ARGS, EMULATION_ARGS],
                         ids=['udp', 'serial', 'emulation'])
def test_main_runs_until_sigterm(argv):
    prev = signal.getsignal(signal.SIGTERM)

    def terminate():
        deadline = time.time() + 5
        while signal.getsignal(signal.SIGTERM) is not web._on_sigterm and time.time() < deadline:
            time.sleep(0.01)
        time.sleep(0.1)
        os.kill(os.getpid(), signal.SIGTERM)

    threading.Thread(target=terminate, daemon=True).start()
    assert web.main(argv) == 0
    assert signal.getsignal(signal.SIGTERM) is prev


def test_main_http_port_busy():
    busy = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    busy.bind(('127.0.0.1', 0))
    busy.listen(1)
    try:
        args = list(LOCAL_ARGS)
        args[3] = str(busy.getsockname()[1])
        with pytest.raises(OSError):
            web.main(args)
    finally:
        busy.close()


def test_python_dash_m(monkeypatch, capsys):
    monkeypatch.setattr(sys, 'argv', ['ulmo', '--help'])
    with pytest.raises(SystemExit) as exc:
        runpy.run_module('ulmo', run_name='__main__')
    assert exc.value.code == 0
    out = capsys.readouterr().out
    assert '--http-port' in out
    assert '--serial-dev' in out
    assert '--pcap-file' in out
