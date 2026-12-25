"""Time a cold Builder file fetch through JSON-lines IPC, without external requests.
Pass --consumer-ms 2 to simulate a busy UI. Default is a fast reader.
--source-root DIR can point at a previous revision for an A/B comparison.
"""
import argparse
import hashlib
import http.server
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--source-root", type=Path, default=Path(__file__).resolve().parents[1])
parser.add_argument("--size", type=int, default=240760209)
parser.add_argument("--consumer-ms", type=float, default=0)
parser.add_argument("--worker", nargs=3, help=argparse.SUPPRESS)
args = parser.parse_args()
if args.worker:
    cache, url, digest = args.worker
    sys.path.insert(0, str(args.source_root / "nx2"))
    from mod_gamebanana import Client
    def progress(stage, fraction, text):
        print(json.dumps(dict(event="progress", stage=stage, fraction=fraction, text=text)), flush=True)
    start = time.perf_counter()
    path = Client(cache).fetch(url, "file", args.size, digest, progress)
    print(json.dumps(dict(event="done", seconds=time.perf_counter() - start, bytes=path.stat().st_size)))
    sys.exit()

block = bytes(range(256)) * 4096
def blocks():
    whole, tail = divmod(args.size, len(block))
    for _ in range(whole):
        yield block
    if tail:
        yield block[:tail]

class Server(http.server.BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Length", str(args.size))
        self.send_header("ETag", '"fixture"')
        self.end_headers()
        for data in blocks():
            self.wfile.write(data)

digest = hashlib.md5()
for data in blocks():
    digest.update(data)
with tempfile.TemporaryDirectory() as temp, http.server.ThreadingHTTPServer(("127.0.0.1", 0), Server) as server:
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        env = dict(os.environ, WONDERSHOT_TEST_API=base)
        with subprocess.Popen([sys.executable, "-IB", __file__, "--source-root", str(args.source_root),
                               "--size", str(args.size), "--worker", temp, base + "/file", digest.hexdigest()],
                              env=env, stdout=subprocess.PIPE, text=True) as process:
            events, result = 0, {}
            for line in process.stdout:
                info = json.loads(line)
                if info["event"] == "progress":
                    events += 1
                    if args.consumer_ms:
                        time.sleep(args.consumer_ms / 1000)
                else:
                    result = info
            if process.wait() or result.get("bytes") != args.size:
                sys.exit("Benchmark failed")
        print(f"{args.size} bytes, {events} progress events, {result['seconds']:.3f} s, "
              f"{args.size / result['seconds'] / 1048576:.1f} MiB/s, {args.consumer_ms:g} ms/event consumer")
    finally:
        server.shutdown()
