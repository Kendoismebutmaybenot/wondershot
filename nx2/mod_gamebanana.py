"""GameBanana v11 client. All redirects pass the same checks as the initial URL."""
import contextlib
import errno
import hashlib
import html
import http.client
import json
import math
import os
from pathlib import Path
import re
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

from mod_archive import MAX_FILE, ModError, check, file_lock, regular
from mod_http import open_file

GAME = 18604
SORTS = {"downloads": "MostDownloaded", "likes": "MostLiked", "new": "Newest", "updated": "Newest"}
TIMEOUT = 20


def plain(value):
    text = re.sub(r"</(?:p|li|div|h\d)>|<br\s*/?>", "\n", value or "", flags=re.I)
    return html.unescape(re.sub("<[^>]*>", "", text)).strip()


def pictures(row):
    for shot in (row.get("_aPreviewMedia") or {}).get("_aImages", []):
        base = shot["_sBaseUrl"] + "/"
        if base.startswith("https://images.gamebanana.com/"):
            yield dict(thumb=base + (shot.get("_sFile220") or shot["_sFile"]), full=base + shot["_sFile"])


def summary(row, installed):
    mid = int(row["_idRow"])
    category = row.get("_aRootCategory") or row.get("_aCategory") or {}
    current = installed.get(mid, ())
    added = row.get("_tsDateAdded") or 0
    updated = row.get("_tsDateUpdated") or row.get("_tsDateModified") or added
    return dict(id=mid, name=row["_sName"], author=(row.get("_aSubmitter") or {}).get("_sName", ""),
                category=category.get("_sName", ""), likes=row.get("_nLikeCount") or 0,
                views=row.get("_nViewCount") or 0, version=row.get("_sVersion") or "", added=added,
                updated=updated, thumb=next(pictures(row), {}).get("thumb", ""),
                url=f"https://gamebanana.com/mods/{mid}", mature=bool(row.get("_aContentRatings") or row.get("_bHasContentRatings") or
                row.get("_sInitialVisibility") not in (None, "", "show") or row.get("_bIsNsfw")),
                installed=bool(current), update=any(updated > m.get("gb_date", 0) for m in current))


def stem(name):
    """A file's name without GameBanana's ending and a version: the same for the next version of the file"""
    name = re.sub(r"(?:_[0-9a-f]{5})?\.\w+$", "", name.lower())
    return re.sub(r"[\W_]*(?:v\d+(?:[._]\d+)*|\d+(?:[._]\d+)+)(?![a-z0-9])", "", name).strip("_-. ") or name


def update_for(mod, info):
    # A page's files can be versions of one mod or parts of it: only the next version of this one, or the only file left.
    files = [f for f in info["files"] if f["clean"]]
    if len(files) > 1 or any(f["id"] == mod["gb_file"] for f in files):
        files = [f for f in files if stem(f["name"]) == stem(mod.get("gb_name") or "")]
    newest = max(files, key=lambda f: f["added"], default=None)
    if newest and newest["id"] != mod["gb_file"] and newest["added"] > mod.get("file_date", 0):
        return dict(file=newest["id"], date=newest["added"], version=info["version"])
    return None


class Redirect(urllib.request.HTTPRedirectHandler):
    def __init__(self, validate):
        self.validate = validate

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        self.validate(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _strong_etag(value):
    # Only a strong entity tag can authorize extending bytes from an earlier response.
    return bool(value and len(value) <= 256 and re.fullmatch(r'"[!#-~]*"', value))


def _regular_file(path):
    if path.exists() or path.is_symlink():
        regular(path)
        check(path.is_file(), "Invalid download cache entry.")
        return True
    return False


def _transfer_text(count, size, speed=0, title="Downloading"):
    detail = f"{title}: {count / 1048576:.1f} / {size / 1048576:.1f} MiB"
    if speed > 0 and count < size:
        seconds = max(1, math.ceil((size-count) / speed))
        rate = f"{speed / 1048576:.1f} MiB/s" if speed >= 1048576 else f"{speed / 1024:.1f} KiB/s"
        detail += f" | {rate} | {seconds // 60}:{seconds % 60:02d} left"
    return detail


class Client:
    def __init__(self, cache, mods=()):
        self.cache = Path(cache).absolute() / "gamebanana"
        self.cache.mkdir(parents=True, exist_ok=True)
        self.installed = {}
        for m in mods:
            if m["gb_id"]:
                self.installed.setdefault(m["gb_id"], []).append(m)
        self.test = os.environ.get("WONDERSHOT_TEST_API", "")
        check(not self.test or re.fullmatch(r"http://127\.0\.0\.1:\d+", self.test))
        self.base = self.test or "https://gamebanana.com/apiv11"

    def throttle(self):
        if self.test:
            return
        # At most 50 requests in any minute, by all Builders of this user together (GameBanana asks for fewer than 60)
        slots = Path(tempfile.gettempdir()) / ("wondershot-gb-" + str(getattr(os, "getuid", lambda: 0)()))
        slots.mkdir(mode=0o700, exist_ok=True)
        while True:
            now, recent = time.time(), 0
            for old in slots.glob("*.slot"):
                with contextlib.suppress(OSError):
                    if 0 <= now - old.stat().st_mtime < 60:
                        recent += 1
                    else:
                        old.unlink()
            if recent < 50:
                (slots / f"{time.time_ns()}-{os.getpid()}.slot").touch()
                return
            time.sleep(0.5)

    def fetch(self, url, kind, size=None, md5=None, progress=None):
        def validate(address):
            if self.test:
                check(address.startswith(self.test + "/"))
            else:
                hosts = {"image": r"images\.gamebanana\.com", "api": r"gamebanana\.com",
                         "file": r"(?:(?:files|filecache\d+)\.)?gamebanana\.com"}
                check(re.match(r"https://" + hosts[kind] + "/", address) and "\\" not in address,
                      "This download points outside GameBanana.")
            if kind == "api":   # (pictures and downloads come from its file servers)
                self.throttle()

        limit = size if size is not None else 16 << 20
        if kind == "file":
            check(size and 0 < size <= MAX_FILE and re.fullmatch("[a-fA-F0-9]{32}", md5 or ""),
                  "Missing checksum or invalid download size.")
            validate(url)
            target = self.cache / (hashlib.sha256(url.encode()).hexdigest() + ".bin")
            with file_lock(target, "This file is already downloading. Try again when it finishes."):
                return self._file(url, target, size, md5.lower(), progress, validate)
        suffix = ".json" if kind == "api" else ".bin"
        if kind == "image":
            suffix = Path(urllib.parse.urlsplit(url).path).suffix.lower()
            check(suffix in (".jpg", ".jpeg", ".png", ".webp", ".gif"))
        target = self.cache / (hashlib.sha256(url.encode()).hexdigest() + suffix)
        if target.exists() and (kind == "image" or time.time() - target.stat().st_mtime < 600):   # (a picture never changes)
            return target
        opener = urllib.request.build_opener(Redirect(validate))
        for attempt in range(3):
            validate(url)
            request = urllib.request.Request(url, headers={"User-Agent": "Wondershot mod manager"})
            tmp = None
            try:
                with opener.open(request, timeout=TIMEOUT) as response, tempfile.NamedTemporaryFile(
                        dir=self.cache, delete=False) as out:
                    tmp = Path(out.name)
                    count = 0
                    while chunk := response.read(128 << 10):
                        count += len(chunk)
                        check(count <= limit, "The download exceeded its size limit.")
                        out.write(chunk)
                    length = response.headers.get("Content-Length")
                    if (length and int(length) != count) or (size and count != size):
                        raise http.client.IncompleteRead(b"")
                if kind == "api":
                    json.loads(tmp.read_bytes())
                tmp.replace(target)
                return target
            except (OSError, http.client.HTTPException, ValueError) as exc:
                if isinstance(exc, urllib.error.HTTPError):
                    exc.close()
                    if exc.code == 404:
                        raise ModError("notfound", "GameBanana could not find this mod or file.") from exc
                if attempt == 2:
                    raise ModError("network", "GameBanana did not return a complete response. Try again.") from exc
                time.sleep(2**attempt)
            finally:
                if tmp:
                    tmp.unlink(missing_ok=True)

    def _file(self, url, target, size, md5, progress, validate):
        def report(count, text):
            if progress:
                progress("download", count / size, text)

        # Retained complete downloads are content-checked, not assumed fresh based on a clock.
        if _regular_file(target) and target.stat().st_size == size:
            with target.open("rb") as f:
                if hashlib.file_digest(f, "md5").hexdigest() == md5:
                    # An install prunes old cache entries before opening this file.
                    target.touch()
                    report(size, _transfer_text(size, size, title="Using verified download"))
                    return target

        # The OS lock held by fetch covers simultaneous Builders. These two private cache entries
        # survive a killed/cancelled process, but never appear as installable files. prune() already
        # expires gamebanana/tmp* after one day. Key by the expected contents as well as the URL.
        base = "tmp-mod-" + target.stem + "-" + md5
        part, meta = self.cache / (base + ".part"), self.cache / (base + ".etag")
        def discard():
            part.unlink(missing_ok=True)
            meta.unlink(missing_ok=True)

        def saved():
            have_part = _regular_file(part)
            have_meta = _regular_file(meta)
            if have_part and have_meta and meta.stat().st_size <= 600 and 0 < part.stat().st_size <= size:
                try:
                    fields = meta.read_bytes().decode("ascii").splitlines()
                    if len(fields) == 2 and re.fullmatch("[a-f0-9]{64}", fields[0]) and _strong_etag(fields[1]):
                        return part.stat().st_size, *fields
                except UnicodeError:
                    pass
            discard()
            return 0, "", ""

        opener = urllib.request.build_opener(Redirect(validate))
        for attempt in range(3):
            offset, old_url, old_tag = saved()
            if offset == size:
                with part.open("rb") as f:
                    valid = hashlib.file_digest(f, "md5").hexdigest() == md5
                if valid:
                    part.replace(target)
                    meta.unlink(missing_ok=True)
                    report(size, _transfer_text(size, size, title="Download verified"))
                    return target
                discard()
                offset = 0
            headers = {"User-Agent": "Wondershot mod manager", "Accept-Encoding": "identity"}
            if offset:
                headers.update(Range=f"bytes={offset}-", **{"If-Range": old_tag})
            report(offset, _transfer_text(offset, size, title="Resuming" if offset else "Connecting"))
            try:
                with open_file(url, headers, TIMEOUT, validate, opener) as response:
                    final = response.geturl()
                    validate(final)
                    final_key = hashlib.sha256(final.encode()).hexdigest()
                    tag = response.headers.get("ETag")
                    check(response.headers.get("Content-Encoding", "identity").lower() == "identity",
                          "The mod server returned an unexpected encoding.")
                    if response.status == 206:
                        # Revalidate identity, start AND end (including total). Never splice different mirrors.
                        if not (offset and final_key == old_url and tag == old_tag and
                                response.headers.get("Content-Range") == f"bytes {offset}-{size-1}/{size}"):
                            discard()
                            raise http.client.HTTPException("Invalid range response")
                    elif response.status == 200 and not response.headers.get("Content-Range"):
                        offset = 0  # Server ignored Range or content changed. Replace, don't append.
                    else:
                        discard()
                        raise http.client.HTTPException("Unexpected download response")
                    length = response.headers.get("Content-Length")
                    if length is not None and (not length.isascii() or not length.isdigit() or len(length) > 19 or int(length) != size-offset):
                        discard()
                        raise http.client.HTTPException("Unexpected Content-Length")
                    with part.open("r+b" if offset else "w+b") as out:
                        if offset:
                            digest = hashlib.file_digest(out, "md5")
                            out.seek(offset)
                        else:
                            digest = hashlib.md5()
                            # The partial was truncated before publishing a different identity. A killed write
                            # can leave invalid metadata; saved() then safely starts over.
                            if _strong_etag(tag):
                                meta.write_text(final_key + "\n" + tag, encoding="ascii")
                            else:
                                meta.unlink(missing_ok=True)
                        count = offset
                        start = last = time.monotonic()
                        protocol = getattr(response, "protocol", "HTTP/1.1")
                        chunk_size = 64 << 10
                        while data := response.read(chunk_size):
                            count += len(data)
                            check(count <= size, "The download exceeded its size limit.")
                            out.write(data)
                            digest.update(data)
                            now = time.monotonic()
                            elapsed = max(now-start, 0.000001)
                            speed = (count-offset) / elapsed
                            # Large buffers on fast links; smaller reads keep console/controller UI responsive
                            # on slow links. JSON events, not network reads, run at most four times/second.
                            chunk_size = min(256 << 10, max(16 << 10, int(speed * 0.1)))
                            if now-last >= 0.25 and count < size:
                                report(count, _transfer_text(count, size, speed) + f" | {protocol}")
                                last = now
                        if count != size:
                            raise http.client.IncompleteRead(b"")
                        check(digest.hexdigest() == md5, "The download failed its checksum check.")
                part.replace(target)
                meta.unlink(missing_ok=True)
                report(size, _transfer_text(size, size, title="Download verified"))
                return target
            except ModError:
                discard()
                raise
            except (OSError, http.client.HTTPException) as exc:
                if isinstance(exc, urllib.error.HTTPError):
                    exc.close()
                    if exc.code == 404:
                        discard()
                        raise ModError("notfound", "GameBanana could not find this mod or file.") from exc
                    if exc.code == 416:
                        discard()
                    elif 400 <= exc.code < 500 and exc.code != 408:
                        raise ModError("network", f"GameBanana returned HTTP {exc.code}. Try again later.") from exc
                elif getattr(exc, "errno", None) in (errno.ENOSPC, errno.EACCES, errno.EROFS, errno.EIO):
                    raise
                keep, _, _ = saved()
                if attempt == 2:
                    raise ModError("network", "GameBanana did not return a complete response. Try again.") from exc
                report(keep, _transfer_text(keep, size, title="Connection interrupted; retrying"))
                time.sleep(2**attempt)

    def api(self, path, **params):
        url = self.base + "/" + path
        if params:
            url += "?" + urllib.parse.urlencode(params)
        return json.loads(self.fetch(url, "api").read_bytes())

    def index(self, page, sort, category=None, count=50):
        filters = {"_aFilters[Generic_Game]": GAME}
        if category:
            filters["_aFilters[Generic_Category]"] = category
        return self.api("Mod/Index", _nPage=page, _nPerpage=count, _sSort="Generic_" + SORTS[sort], **filters)

    def rows(self, sort, category=None):
        for page in range(1, 101):
            data = self.index(page, sort, category)
            yield from data["_aRecords"]
            if data["_aMetadata"].get("_bIsComplete") or page * 50 >= data["_aMetadata"]["_nRecordCount"]:
                return

    def categories(self):
        groups = {}
        for row in self.rows("downloads"):
            cat = row.get("_aRootCategory") or row.get("_aCategory") or {}
            cid = cat.get("_idRow") or cat.get("_sProfileUrl", "").split("/")[-1]
            if cid:
                groups.setdefault(cid, dict(id=int(cid), name=cat["_sName"], count=0))["count"] += 1
        return sorted(groups.values(), key=lambda item: item["name"].casefold())

    def browse(self, page, sort, category, search):
        # Keep the server's ranking for filtered searches. Index has no download counts.
        if search or sort == "updated":
            rows = [r for r in self.rows(sort, category) if search.casefold() in r["_sName"].casefold()]
            if sort == "updated":
                rows.sort(key=lambda r: r.get("_tsDateUpdated") or r.get("_tsDateModified") or r["_tsDateAdded"],
                          reverse=True)
            total = len(rows)
            rows = rows[(page-1)*20:page*20]
        else:
            data = self.index(page, sort, category, 20)
            total, rows = data["_aMetadata"]["_nRecordCount"], data["_aRecords"]
        return dict(page=page, pages=(total+19)//20, total=total, mods=[summary(r, self.installed) for r in rows])

    def info(self, mid):
        r = self.api(f"Mod/{mid}/ProfilePage")
        if (r.get("_aGame") or {}).get("_idRow") != GAME or r.get("_idRow") != mid:
            raise ModError("notfound", "This mod belongs to another game or is unavailable.")
        result = summary(r, self.installed)
        result.update(description=plain(r.get("_sText")), license=plain(r.get("_sLicense")),
                      downloads=r.get("_nDownloadCount") or 0, images=list(pictures(r)),
                      credits=[dict(group=g.get("_sGroupName", ""), names=[
                          a["_sName"] for a in g.get("_aAuthors") or []]) for g in r.get("_aCredits") or []],
                      files=[dict(id=f["_idRow"], name=f["_sFile"], size=f["_nFilesize"],
                                  added=f["_tsDateAdded"], downloads=f.get("_nDownloadCount") or 0,
                                  description=plain(f.get("_sDescription")), clean=f.get("_sAvResult") == "clean"
                                  and f.get("_sAvState") == "done" and not f.get("_bIsArchived"))
                             for f in r.get("_aFiles") or []])
        if mid in self.installed:
            result["update"] = any(update_for(m, result) for m in self.installed[mid])
        return result

    def download(self, mid, fid, progress):
        info = self.info(mid)
        files = [f for f in info["files"] if f["clean"]]
        if fid is None and len(files) > 1:
            raise ModError("usage", "This mod has several files. Choose one of them on its page.")
        file = next((f for f in files if fid in (None, f["id"])), None)
        if not file:
            raise ModError("unsafe", "Choose a file that passed GameBanana’s virus scan.")
        raw = next(f for f in self.api(f"Mod/{mid}/ProfilePage")["_aFiles"] if f["_idRow"] == file["id"])
        check(raw.get("_sAvState") == "done" and raw.get("_sAvResult") == "clean" and not raw.get("_bIsArchived"),
              "The file no longer has a clean scan.")
        path = self.fetch(raw["_sDownloadUrl"], "file", file["size"], raw.get("_sMd5Checksum"), progress)
        meta = {k: info[k] for k in ("name", "version", "author", "url", "license")}
        meta.update(gb_id=mid, gb_file=file["id"], gb_name=file["name"], gb_date=info["updated"], file_date=file["added"])
        if len(files) > 1:
            meta["name"] += " (" + re.sub(r"(?:_[0-9a-f]{5})?\.\w+$", "", file["name"]).replace("_", " ").strip() + ")"
        if info["thumb"]:
            try:
                meta["picture"] = str(self.fetch(info["thumb"], "image"))
            except (OSError, ModError):
                pass
        return path, meta, [f["id"] for f in files]
