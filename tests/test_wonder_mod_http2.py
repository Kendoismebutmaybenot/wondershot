"""Test real TLS/ALPN and an HTTP/2 redirect with synthetic bytes, without internet access."""
import contextlib
import http.client
import os
from pathlib import Path
import shutil
import socketserver
import ssl
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.request
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "nx2"))
import mod_http


class Http2(unittest.TestCase):
    def test_trust_redirect_and_range(self):
        exe = shutil.which("openssl")
        if not exe and os.name == "nt":
            candidate = Path(os.environ.get("ProgramFiles", "")) / "Git/usr/bin/openssl.exe"
            exe = str(candidate) if candidate.is_file() else None
        if not exe:
            self.skipTest("OpenSSL CLI needed to create a temporary localhost certificate")
        mod_http._client_library()
        from h2.config import H2Configuration
        from h2.connection import H2Connection
        from h2.events import RequestReceived
        hits = []
        checked = []
        payload = b"synthetic range"

        class Handler(socketserver.BaseRequestHandler):
            def handle(self):
                # The untrusted-cert case is deliberately rejected before it can send HTTP.
                with contextlib.suppress(OSError), self.server.ctx.wrap_socket(
                        self.request, server_side=True) as sock:
                    sock.settimeout(5)
                    if sock.selected_alpn_protocol() != "h2":
                        return
                    h = H2Connection(config=H2Configuration(client_side=False, header_encoding="utf-8"))
                    h.initiate_connection()
                    sock.sendall(h.data_to_send())
                    while data := sock.recv(1 << 16):
                        for event in h.receive_data(data):
                            if not isinstance(event, RequestReceived):
                                continue
                            hdr = dict(event.headers)
                            hits.append((hdr[":path"], hdr.get("range"), hdr.get("if-range")))
                            if hdr[":path"] == "/start":
                                h.send_headers(event.stream_id, [(":status", "302"), ("location", "/file")],
                                               end_stream=True)
                            else:
                                h.send_headers(event.stream_id, [
                                    (":status", "206"), ("etag", '"tag"'),
                                    ("content-range", f"bytes 1-{len(payload)}/{1+len(payload)}"),
                                    ("content-length", str(len(payload)))])
                                h.send_data(event.stream_id, payload, end_stream=True)
                        sock.sendall(h.data_to_send())

        class Server(socketserver.ThreadingTCPServer):
            daemon_threads = True

        with tempfile.TemporaryDirectory() as temp:
            cert, key = (str(Path(temp, n)) for n in ("localhost.pem", "localhost.key"))
            subprocess.run([exe, "req", "-x509", "-newkey", "rsa:2048", "-nodes",
                            "-days", "1", "-keyout", key, "-out", cert, "-subj", "/CN=localhost",
                            "-addext", "subjectAltName=IP:127.0.0.1,DNS:localhost"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, check=True)
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ctx.load_cert_chain(cert, key)
            ctx.set_alpn_protocols(["h2"])
            with Server(("127.0.0.1", 0), Handler) as server:
                server.ctx = ctx
                thread = threading.Thread(target=server.serve_forever, daemon=True)
                thread.start()
                base = f"https://127.0.0.1:{server.server_address[1]}"
                def validate(url):
                    self.assertIn(url, [base+"/start", base+"/file"])
                    checked.append(url)
                def request():
                    return mod_http.open_file(base+"/start", {"Range": "bytes=1-", "If-Range": '"tag"'},
                                              4, validate, urllib.request.build_opener())
                try:
                    with patch.dict(os.environ, {"NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1"}):
                        with self.assertRaises(http.client.HTTPException), request():
                            self.fail("untrusted certificate was accepted")
                        self.assertEqual(hits, [])
                        with patch.dict(os.environ, {"SSL_CERT_FILE": cert}), request() as stream:
                            self.assertEqual((stream.status, stream.protocol, stream.geturl()),
                                             (206, "HTTP/2", base+"/file"))
                            self.assertEqual(stream.headers.get("ETag"), '"tag"')
                            self.assertEqual(stream.read(3)+stream.read(), payload)
                        self.assertEqual(hits, [("/start", "bytes=1-", '"tag"'),
                                                ("/file", "bytes=1-", '"tag"')])
                        self.assertIn(base+"/file", checked)
                finally:
                    server.shutdown()
                    thread.join()


if __name__ == "__main__":
    unittest.main()
