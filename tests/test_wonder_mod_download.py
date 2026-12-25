"""Loopback regressions for shared Builder mod transfers. No game, CDN or mod assets needed."""
import contextlib
import hashlib
import http.server
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "nx2"))
import mod_gamebanana as gb
from mod_archive import ModError

DATA = bytes(range(256)) * (16 << 10)
MD5 = hashlib.md5(DATA).hexdigest()


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        s = self.server
        if self.path == "/redirect":
            self.send_response(302)
            self.send_header("Location", "https://example.invalid/")
            self.end_headers()
            return
        tag = 'W/"tag"' if s.mode == "weak" else '"tag"'
        requested = self.headers.get("Range")
        if requested and s.mode == "different-resource" and self.path != "/alternate":
            self.send_response(302)
            self.send_header("Location", "/alternate")
            self.end_headers()
            return
        s.hits.append((requested, self.headers.get("If-Range")))
        first = len(s.hits) == 1
        offset = int(requested[6:-1]) if requested else 0
        if requested and s.mode == "416":
            self.send_error(416)
            return
        if requested and s.mode == "ignore":
            offset = 0
        self.send_response(206 if offset else 200)
        if offset:
            a = offset + (s.mode == "bad-start")
            end = len(DATA) - (2 if s.mode == "bad-end" else 1)
            total = len(DATA) + (s.mode == "bad-total")
            self.send_header("Content-Range", f"bytes {a}-{end}/{total}")
        if s.mode != "no-validator":
            self.send_header("ETag", '"changed"' if offset and s.mode == "bad-etag" else tag)
        self.send_header("Content-Length", str(len(DATA) - offset))
        self.end_headers()
        body = DATA[offset:]
        if s.mode == "corrupt" or offset and s.mode == "corrupt-resume":
            body = bytes(len(body))
        with contextlib.suppress(OSError):
            if first and s.mode not in ("ok", "corrupt", "slow"):
                self.wfile.write(body[:len(DATA)//2])
                if s.mode in ("killed", "stall"):
                    s.written.set()
                    s.release.wait(5)
                return
            for start in range(0, len(body), 65536):
                self.wfile.write(body[start:start+65536])
                if s.mode == "slow":
                    s.release.wait(.012)


class Transfers(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        s = self.server
        s.hits, s.mode = [], "ok"
        s.release, s.written = threading.Event(), threading.Event()
        self.addCleanup(s.server_close)
        self.addCleanup(s.shutdown)
        self.addCleanup(s.release.set)
        threading.Thread(target=lambda: s.serve_forever(.01), daemon=True).start()
        self.base = f"http://127.0.0.1:{s.server_port}"
        self.enterContext(patch.dict(os.environ, WONDERSHOT_TEST_API=self.base))
        # Skip retry backoff without altering monotonic progress or the server's test events.
        self.enterContext(patch.object(gb, "time", wraps=time))
        gb.time.monotonic.side_effect = time.monotonic
        gb.time.time.side_effect = time.time
        gb.time.sleep.return_value = None
        self.client = gb.Client(tmp.name)
        self.events = []

    def get(self, name="mod"):
        return self.client.fetch(self.base+"/"+name, "file", len(DATA), MD5,
                                 lambda *a: self.events.append((time.monotonic(), *a)))

    def test_ranges(self):
        for mode in ("resume", "ignore", "416", "bad-start", "bad-end", "bad-total", "bad-etag",
                     "different-resource", "weak", "no-validator"):
            with self.subTest(mode=mode):
                self.server.mode, self.server.hits = mode, []
                path = self.get(mode)
                self.assertEqual(path.read_bytes(), DATA)
                first, second, *others = self.server.hits
                self.assertEqual(first, (None, None))
                if mode in ("weak", "no-validator"):
                    self.assertEqual(second, (None, None))
                else:
                    self.assertEqual(second[1], '"tag"')
                    self.assertRegex(second[0], r"^bytes=[1-9]\d*-$")
                self.assertEqual(others, [] if mode in ("resume", "ignore", "weak", "no-validator") else [(None, None)])
                self.assertFalse(list(path.parent.glob("tmp-mod-*")))

    def test_cache_and_checksums(self):
        path = self.get()
        mtime = time.time() - 8 * 86400
        os.utime(path, (mtime,mtime))
        self.assertEqual(self.get(), path)
        self.assertEqual(len(self.server.hits), 1)
        self.assertGreater(path.stat().st_mtime, mtime + 86400)
        path.write_bytes(bytes(len(DATA)))
        self.assertEqual(self.get().read_bytes(), DATA)
        self.assertEqual(len(self.server.hits), 2)
        self.server.mode = "corrupt"
        with self.assertRaisesRegex(ModError, "checksum"):
            self.get("corrupt")
        self.assertEqual(len(list(self.client.cache.glob("*.bin"))), 1)
        self.assertFalse(list(self.client.cache.glob("tmp-mod-*")))
        self.server.mode, self.server.hits = "corrupt-resume", []
        with self.assertRaisesRegex(ModError, "checksum"):
            self.get("corrupt-resume")
        self.assertEqual(len(self.server.hits), 2)
        self.assertEqual(len(list(self.client.cache.glob("*.bin"))), 1)
        self.assertFalse(list(self.client.cache.glob("tmp-mod-*")))
        with self.assertRaises(ModError):
            self.get("redirect")

    def test_slow_progress(self):
        self.server.mode = "slow"
        self.get()
        t, stage, frac, text = zip(*self.events)
        self.assertTrue(all(s == "download" for s in stage))
        self.assertEqual((frac[0],frac[-1]), (0,1))
        self.assertEqual(tuple(sorted(frac)), frac)
        self.assertIn("verified", text[-1])
        self.assertTrue(any("MiB/s" in msg and "left" in msg for msg in text))
        self.assertLessEqual(len(t), 2 + int((t[-1]-t[0])/.25))

    def test_stall_resumes(self):
        self.server.mode = "stall"
        with patch.object(gb, "TIMEOUT", .3):
            self.assertEqual(self.get().read_bytes(), DATA)
        self.assertEqual(len(self.server.hits), 2)
        self.assertIsNotNone(self.server.hits[1][0])

    def test_killed_process_never_publishes_and_can_resume(self):
        self.server.mode = "killed"
        code = ("import sys;sys.path.insert(0,sys.argv[1]);from mod_gamebanana import Client;"
                "Client(sys.argv[2]).fetch(sys.argv[3],'file',int(sys.argv[4]),sys.argv[5])")
        with subprocess.Popen([sys.executable, "-IBc", code, str(ROOT/"nx2"),
                               str(self.client.cache.parent), self.base+"/mod", str(len(DATA)), MD5]) as p:
            try:
                self.assertTrue(self.server.written.wait(10))
                deadline = time.monotonic()+5
                while not any(t.stat().st_size > 0 for t in self.client.cache.glob("*.part")):
                    self.assertLess(time.monotonic(), deadline)
                    time.sleep(.02)
                self.assertFalse(list(self.client.cache.glob("*.bin")))
            finally:
                p.kill()
                p.wait()
        self.server.release.set()
        self.assertEqual(self.get().read_bytes(), DATA)
        self.assertIsNotNone(self.server.hits[1][0])


if __name__ == "__main__":
    unittest.main()
