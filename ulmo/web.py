"""ULMO web display: a small static-file + JSON server (stdlib only).

The pages in ``www/`` render everything client-side; the server only serves
them from memory and answers ``/api/fields`` and ``/api/data``.
"""
import argparse
import collections
import gzip
import hashlib
import json
import os
import signal
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from ulmo import __about__
from ulmo.data import UlmoData

WWW_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'www')

_CTYPES = {
    '.html': 'text/html; charset=utf-8',
    '.js': 'application/javascript; charset=utf-8',
    '.css': 'text/css; charset=utf-8',
    '.json': 'application/json',
}

# URL path -> file in WWW_DIR. Only these are served (no filesystem lookups).
ROUTES = {
    '/': 'index.html',
    '/config': 'config.html',
    '/static/ulmo.css': 'ulmo.css',
    '/static/common.js': 'common.js',
    '/static/view.js': 'view.js',
    '/static/config.js': 'config.js',
}

Asset = collections.namedtuple('Asset', 'body gzbody etag ctype')


def make_asset(body, ctype):
    """Prepare a response body: precompressed copy and ETag."""
    etag = '"%s"' % hashlib.sha1(body).hexdigest()[:16]
    return Asset(body, gzip.compress(body, 9, mtime=0), etag, ctype)


def load_assets(www_dir=WWW_DIR, routes=ROUTES):
    """Read every routed file once; returns {url path: Asset}."""
    assets = {}
    for path, fname in routes.items():
        with open(os.path.join(www_dir, fname), 'rb') as fp:
            body = fp.read()
        assets[path] = make_asset(body, _CTYPES[os.path.splitext(fname)[1]])
    return assets


class UlmoHandler(BaseHTTPRequestHandler):
    server_version = 'ulmo/' + __about__.__version__
    protocol_version = 'HTTP/1.1'  # keep-alive: polling reuses one connection

    def log_message(self, format, *args):
        """Silence per-request logging (saves CPU and SD-card writes)."""

    def do_GET(self):
        path = self.path.split('?', 1)[0]
        if path == '/api/data':
            body = json.dumps({'t': round(time.time(), 1),
                               'v': self.server.source.getAll()},
                              separators=(',', ':')).encode()
            self._send(200, body, _CTYPES['.json'], cache='no-store')
            return
        asset = self.server.assets.get(path)
        if asset is None:
            self._send(404, b'not found', 'text/plain; charset=utf-8', cache='no-store')
            return
        if self.headers.get('If-None-Match') == asset.etag:
            self.send_response(304)
            self.send_header('ETag', asset.etag)
            self.send_header('Content-Length', '0')
            self.end_headers()
            return
        gz = 'gzip' in (self.headers.get('Accept-Encoding') or '')
        self._send(200, asset.gzbody if gz else asset.body, asset.ctype,
                   cache='no-cache', etag=asset.etag, gzipped=gz)

    def _send(self, code, body, ctype, cache, etag=None, gzipped=False):
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', cache)
        if etag:
            self.send_header('ETag', etag)
            self.send_header('Vary', 'Accept-Encoding')
        if gzipped:
            self.send_header('Content-Encoding', 'gzip')
        self.end_headers()
        self.wfile.write(body)


class UlmoServer(ThreadingHTTPServer):
    """HTTP server for the display.

    source: any object with fields() and getAll() (e.g. UlmoData).
    """
    daemon_threads = True

    def __init__(self, address, source, assets=None):
        self.source = source
        self.assets = dict(load_assets() if assets is None else assets)
        fields = json.dumps(source.fields(), separators=(',', ':')).encode()
        self.assets['/api/fields'] = make_asset(fields, _CTYPES['.json'])
        super().__init__(address, UlmoHandler)


def parse_args(argv=None):
    p = argparse.ArgumentParser(prog='ulmo', description=__about__.__brief__)
    p.add_argument('--host', default='0.0.0.0', help='HTTP listen address (default: %(default)s)')
    p.add_argument('--http-port', type=int, default=8080, help='HTTP port (default: %(default)s)')
    p.add_argument('--nmea-ip', default='0.0.0.0', help='UDP address NMEA data arrives on (default: %(default)s)')
    p.add_argument('--nmea-port', type=int, default=UlmoData.SERVER_PORT,
                   help='UDP port NMEA data arrives on (default: %(default)s)')
    return p.parse_args(argv)


def _on_sigterm(signum, frame):
    raise KeyboardInterrupt


def main(argv=None):
    """Run the NMEA listener and the web server until SIGINT/SIGTERM."""
    args = parse_args(argv)
    data = UlmoData(args.nmea_ip, args.nmea_port)
    data.start()
    try:
        server = UlmoServer((args.host, args.http_port), data)
    except BaseException:
        data.stop()
        raise
    prev = signal.signal(signal.SIGTERM, _on_sigterm)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        signal.signal(signal.SIGTERM, prev)
        server.server_close()
        data.stop()
    return 0
