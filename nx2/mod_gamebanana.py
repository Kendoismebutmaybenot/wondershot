"""GameBanana v11 client. All redirects pass the same checks as the initial URL."""
import contextlib
import hashlib
import html
import http.client
import json
import os
from pathlib import Path
import re
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

from mod_archive import MAX_FILE, ModError, check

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
        suffix = ".json" if kind == "api" else ".bin"
        if kind == "image":
            suffix = Path(urllib.parse.urlsplit(url).path).suffix.lower()
            check(suffix in (".jpg", ".jpeg", ".png", ".webp", ".gif"))
        target = self.cache / (hashlib.sha256(url.encode()).hexdigest() + suffix)
        if target.exists() and (kind == "image" or time.time() - target.stat().st_mtime < 600):   # (a picture never changes)
            if kind != "file":
                return target
            with target.open("rb") as f:
                if target.stat().st_size == size and hashlib.file_digest(f, "md5").hexdigest() == md5.lower():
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
                    digest, count = hashlib.md5(), 0
                    while chunk := response.read(128 << 10):
                        count += len(chunk)
                        check(count <= limit, "The download exceeded its size limit.")
                        out.write(chunk)
                        digest.update(chunk)
                        if progress:
                            progress("download", count / size, "Downloading mod")
                    length = response.headers.get("Content-Length")
                    if (length and int(length) != count) or (size and count != size):
                        raise http.client.IncompleteRead(b"")
                    if md5 and digest.hexdigest() != md5.lower():
                        raise ModError("unsafe", "The download failed its checksum check.")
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

