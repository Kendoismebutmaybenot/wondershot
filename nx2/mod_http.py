"""Single-stream HTTP/2 (or negotiated HTTP/1.1) for the Builder's verified mod files."""
import contextlib
import email.message
import functools
import hashlib
import http.client
import io
from pathlib import Path
import re
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request


@functools.lru_cache(maxsize=1)
def _client_library():
    # Same unmodified, licensed pure-Python wheels in both portable Builders. Never install
    # packages on the player's machine, or import anything from the mod/cache directories.
    root = Path(__file__).resolve().parents[1] / "third_party" / "mod-http"
    paths = []
    for line in (root / "SHA256SUMS").read_text("ascii").splitlines():
        match = re.fullmatch(r"([a-f0-9]{64})  ([A-Za-z0-9_.-]+-py3-none-any\.whl)", line)
        if not match:
            raise RuntimeError("Invalid Builder HTTP dependency manifest.")
        digest, filename = match.groups()
        path = root / filename
        if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise RuntimeError("The Builder's HTTP dependency failed verification.")
        paths.append(str(path))
    sys.path[:0] = paths
    import httpcore
    import h2.connection  # noqa: F401 - check that HTTP/2 was actually packaged.
    return httpcore


class _Stream(io.RawIOBase):
    """Adapt httpcore DATA frames to bounded buffered reads, without buffering the archive."""
    def __init__(self, chunks):
        self.chunks = iter(chunks)
        self.pending = memoryview(b"")

    def readable(self):
        return True

    def readinto(self, dest):
        while not self.pending:
            try:
                self.pending = memoryview(next(self.chunks))
            except StopIteration:
                return 0
        n = min(len(dest), len(self.pending))
        dest[:n] = self.pending[:n]
        self.pending = self.pending[n:]
        return n


class _Response:
    def __init__(self, status, headers, url, version, data):
        self.status, self.headers, self.url, self.protocol = status, headers, url, version
        self.read = data.read

    def geturl(self):
        return self.url


@contextlib.contextmanager
def open_file(url, headers, timeout, validate, fallback):
    """Follow only validated redirects. One request at a time; no mirror guessing or striping."""
    core = _client_library()
    # Native trust store and certificate/hostname checks, same as urllib. A configured proxy
    # continues through urllib's normal system/environment proxy handling, including redirects.
    pool = core.ConnectionPool(ssl_context=ssl.create_default_context(), http2=True,
                               http1=True, max_connections=1, retries=0)
    budgets = {k: timeout for k in ("connect", "read", "write", "pool")}
    try:
        with pool:
            for _ in range(10):
                validate(url)
                parts = urllib.parse.urlsplit(url)
                if urllib.request.getproxies().get(parts.scheme) and not urllib.request.proxy_bypass(parts.netloc):
                    req = urllib.request.Request(url, headers=headers)
                    with fallback.open(req, timeout=timeout) as response:
                        yield response
                    return
                with pool.stream("GET", url, headers=headers, extensions={"timeout": budgets}) as raw:
                    msg = email.message.Message()
                    for key, value in raw.headers:
                        msg[key.decode("ascii")] = value.decode("latin-1")
                    if raw.status in (301, 302, 303, 307, 308):
                        location = msg.get("Location")
                        if not location:
                            raise http.client.HTTPException("Empty download redirect.")
                        url = urllib.parse.urljoin(url, location)
                        validate(url)
                        continue
                    if raw.status >= 400:
                        raise urllib.error.HTTPError(url, raw.status, "Download failed", msg, None)
                    version = raw.extensions.get("http_version", b"").decode("ascii", "replace")
                    with io.BufferedReader(_Stream(raw.iter_stream()), buffer_size=64 << 10) as data:
                        yield _Response(raw.status, msg, url, version, data)
                    return
        raise http.client.HTTPException("Too many download redirects.")
    except (core.TimeoutException, core.NetworkError, core.ProtocolError) as exc:
        # The caller handles retries/ranges and discards bad data before publishing.
        raise http.client.HTTPException("Incomplete mod transfer.") from exc
