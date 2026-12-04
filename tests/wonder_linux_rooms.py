"""Loopback-only signalling fixture for two real Linux WebRTC peers. No public service."""
import json
import os
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import subprocess
import sys
import tempfile
from threading import Thread

room = "a" * 32
signals = []
members = []
ready = False
info = "00" * 0x480


class Rooms(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        global ready
        path = self.path.split("?")[0]
        token = self.headers.get("Authorization", "")
        node = int(token[-1]) if token else 0
        data = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        reply = {}
        if path == "/v2/rooms" and self.command == "GET":
            reply = dict(rooms=[dict(code=room, info=info)] if ready else [])
        elif path == "/v2/rooms" or path.endswith("/join"):
            node = int(path.endswith("/join"))
            members.append(dict(node=node, epoch=node+1))
            reply = dict(code=room, node=node, token=f"local{node}", capacity=2, actor=node+1)
        elif path.endswith("/ice"):
            reply = dict(turn=False, iceServers=[])
        elif path.endswith("/poll"):
            cursor = int(self.path.split("after=")[1])
            reply = dict(info=info, members=members, cursor=len(signals),
                         signals=[s for s in signals[cursor:] if s["to"] == node])
        elif path.endswith("/signals"):
            for signal in data["signals"]:
                signals.append(dict(signal, id=len(signals)+1, **{"from": node}))
        elif path.endswith("/leave"):
            members[:] = [m for m in members if m["node"] != node]
        elif "info" in data:
            ready = True
            reply = dict(info=data["info"])
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps(reply).encode())

    do_POST = do_GET


if __name__ == "__main__":
    import time
    with tempfile.TemporaryDirectory() as tmp, HTTPServer(("127.0.0.1", 0), Rooms) as server:
        Thread(target=server.serve_forever, daemon=True).start()
        env = dict(os.environ, WONDER_ONLINE_SERVICE=f"http://127.0.0.1:{server.server_port}", WONDER_ONLINE_NO_STUN="1")
        def peer(n):
            return subprocess.Popen([sys.argv[1], str(n)], env=dict(env, WONDER_PROFILE_DIR=str(Path(tmp)/str(n))))
        host = peer(0)
        try:
            for _ in range(100):
                if ready or host.poll() is not None:
                    break
                time.sleep(.1)
            assert ready, "Host did not publish a room"
            guest = peer(1)
            try:
                assert guest.wait(45) == 0 and host.wait(10) == 0
                print("LOCAL_WEBRTC_PASS", flush=True)
            finally:
                if guest.poll() is None:
                    guest.kill()
                guest.wait()
        finally:
            if host.poll() is None:
                host.kill()
            host.wait()
            server.shutdown()
