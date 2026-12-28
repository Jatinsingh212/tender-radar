"""Keep the SQLite database in a private Vercel Blob store, so data survives serverless restarts.

Serverless instances start with an empty /tmp. On a cold start the database is downloaded from the Blob store
(falling back to seed.db the very first time); after every change it is uploaded again. Shortlists, notes, seen
markers, deadline-reminder state and push-notification subscriptions therefore persist.

Only active when TENDER_DATA_READ_WRITE_TOKEN is set (the store `tender-radar-data` in the Vercel account jatinsingh212,
connected with the prefix TENDER_DATA), or else BLOB_READ_WRITE_TOKEN (Vercel's own name; until 2026-12-26 the store in
the adinos team, which keeps the data as it was then).
Single-user app: the last write wins, and instances re-check the stored copy before every change.

Since 2026-12-28, when a Turso database is connected (rowstore.py), it is the main store: a save sends only the changed
rows there. The Blob store then holds the daily backups and a full copy written after each cron run, which is also what
the first start with an empty Turso database loads. TENDER_STORE=blob goes back to the Blob copy.

Safety (plan Phase 1, decision D6):
* A download is accepted only when it is a valid SQLite file (header plus PRAGMA quick_check).
* backup_daily() writes one gzip snapshot per day to backups/daily-YYYY-MM-DD.db.gz in the same private store,
  taken from the freshly downloaded copy before the first change of the day. Existing backups are never
  overwritten, and none are deleted automatically.
* The app (app.py) refuses to upload a copy that came from seed.db after a failed download (see tenders.DB_ORIGIN).
"""
import gzip
import json
import hashlib
import os
import sqlite3
import tempfile
import threading
import time

import requests

import rowstore

API = os.environ.get("VERCEL_BLOB_API_URL", "https://vercel.com/api/blob")
API_VERSION = "12"
PATHNAME = "tender-radar/tenders.db"
BACKUP_PREFIX = "tender-radar/backups/daily-"
TOKEN = os.environ.get("TENDER_DATA_READ_WRITE_TOKEN") or os.environ.get("BLOB_READ_WRITE_TOKEN", "")
STORE_ID = TOKEN.split("_")[3] if TOKEN.count("_") >= 4 else ""
ENABLED = bool(TOKEN and STORE_ID)
# TENDER_SEED_GUARD=0 is the emergency switch for the D6 guard: downloads are then checked for the SQLite header only
SEED_GUARD = os.environ.get("TENDER_SEED_GUARD", "1") != "0"
_lock = threading.Lock()
_state = {"etag": None, "checked": 0.0, "backup_day": "", "backup_retry_at": 0.0, "writers": 0, "file_sha": None,
          "skipped": 0}
ROWS = ENABLED and rowstore.ENABLED and os.environ.get("TENDER_STORE", "") != "blob"  # Turso is the main store
_rows = rowstore.Store()
GATE_WAIT = 20  # seconds a download waits for the requests using the file before it gives up


class Busy(OSError):
    """The database file is in use by a request on this instance, so it was not replaced."""


class _Gate:
    """A read/write gate around the database file of this instance (plan Phase 10 item 2, SYNC-15). Requests hold it
    shared while they run; a download takes it exclusively to swap the file, so a running request never has the file
    replaced underneath it (its writes would go to the old, unlinked file and be lost)."""

    def __init__(self):
        self._c = threading.Condition()
        self._readers = 0
        self._writer = False

    def acquire_shared(self):
        with self._c:
            while self._writer:
                self._c.wait()
            self._readers += 1

    def release_shared(self):
        with self._c:
            self._readers = max(0, self._readers - 1)
            self._c.notify_all()

    def acquire_exclusive(self, timeout):
        end = time.time() + timeout
        with self._c:
            while self._writer or self._readers:
                left = end - time.time()
                if left <= 0:
                    return False
                self._c.wait(left)
            self._writer = True
            return True

    def release_exclusive(self):
        with self._c:
            self._writer = False
            self._c.notify_all()

    def busy(self):
        return self._readers


gate = _Gate()


def file_sha(path):
    """sha256 of the database file as it is on disk (with a WAL file if there is one)."""
    h = hashlib.sha256()
    for name in (path, path + "-wal"):
        try:
            with open(name, "rb") as f:
                for chunk in iter(lambda: f.read(1 << 20), b""):
                    h.update(chunk)
        except FileNotFoundError:
            pass
    return h.hexdigest()


def writer_started():
    """A change is in flight on this instance: background reads must not swap the database file underneath it."""
    _state["writers"] = _state.get("writers", 0) + 1


def writer_finished():
    _state["writers"] = max(0, _state.get("writers", 0) - 1)


def _blob_url(pathname=PATHNAME):
    return f"https://{STORE_ID}.private.blob.vercel-storage.com/{pathname}"


def _auth():
    return {"authorization": f"Bearer {TOKEN}"}


def valid_sqlite(path, quick_check=True):
    """True when the file is a SQLite database (header) that passes PRAGMA quick_check (unless quick_check=False)."""
    try:
        with open(path, "rb") as f:
            if f.read(16) != b"SQLite format 3\x00":
                return False
        if not quick_check:
            return True
        con = sqlite3.connect(f"file:{path}?mode=ro&immutable=1", uri=True)
        try:
            return con.execute("PRAGMA quick_check").fetchone()[0] == "ok"
        finally:
            con.close()
    except Exception:
        return False


def download(dest):
    """Fetch the stored database into dest. Returns True if a stored copy exists (and was valid), False on 404.
    Raises on any other failure, including a copy that is not a valid SQLite database."""
    global _rows
    if ROWS:
        fresh, tmp = rowstore.Store(), dest + ".download"
        for suffix in ("", "-journal", "-wal", "-shm"):
            if os.path.exists(tmp + suffix):
                os.remove(tmp + suffix)
        if fresh.restore(tmp):
            _swap(tmp, dest)
            _rows = fresh  # only now: until the swap the working copy is still the old one
            _state.update(etag=None, checked=time.time(), file_sha=file_sha(dest))
            return True
    found = _download_blob(dest)
    if ROWS:
        _rows.forget()  # Turso is empty: the next save sends everything
        _state["file_sha"] = None
    return found


def _download_blob(dest):
    r = requests.get(_blob_url(), params={"cache": "0"}, headers=_auth(), timeout=30)
    if r.status_code == 404:
        return False
    r.raise_for_status()
    tmp = dest + ".download"
    with open(tmp, "wb") as f:
        f.write(r.content)
    _swap(tmp, dest)
    _state.update(etag=r.headers.get("etag"), checked=time.time(), file_sha=file_sha(dest))
    return True


def _swap(tmp, dest):
    """Put a downloaded copy in place, if it is a valid database and no request is using the old one."""
    if not valid_sqlite(tmp, quick_check=SEED_GUARD):
        os.remove(tmp)
        raise ValueError("the stored database is not a valid SQLite file")
    if not gate.acquire_exclusive(GATE_WAIT):
        os.remove(tmp)
        raise Busy("the database is in use by a running request on this server")
    try:
        for suffix in ("-wal", "-shm"):
            try:
                os.remove(dest + suffix)
            except FileNotFoundError:
                pass
        os.replace(tmp, dest)
    finally:
        gate.release_exclusive()


def stored_etag():
    """ETag of the stored copy, or None when there is none. Raises when the store cannot be reached."""
    r = requests.head(_blob_url(), params={"cache": "0"}, headers=_auth(), timeout=15)
    if r.status_code == 404:
        return None
    r.raise_for_status()
    return r.headers.get("etag")


def _snapshot(db_path):
    """Consistent bytes of the database (SQLite backup API, so pending WAL pages are included)."""
    fd, snap = tempfile.mkstemp(suffix=".db", dir=os.path.dirname(db_path) or None)
    os.close(fd)
    try:
        src, dst = sqlite3.connect(db_path, timeout=15), sqlite3.connect(snap)
        src.backup(dst)
        src.close()
        dst.execute("PRAGMA journal_mode=DELETE")
        dst.close()
        with open(snap, "rb") as f:
            return f.read()
    finally:
        os.remove(snap)


def _put(pathname, data, content_type, overwrite):
    r = requests.put(f"{API}/", params={"pathname": pathname}, data=data, timeout=60, headers={
        **_auth(), "x-api-version": API_VERSION, "x-vercel-blob-store-id": STORE_ID,
        "x-vercel-blob-access": "private", "x-add-random-suffix": "0", "x-allow-overwrite": "1" if overwrite else "0",
        "x-content-type": content_type, "x-content-length": str(len(data))})
    r.raise_for_status()
    return r


def _first_save(db_path):
    """Move the database to Turso. False when that failed: this save, and the next, then go to the Blob store."""
    began = time.time()
    try:
        _rows.first_save(db_path)
        print(f"moved to Turso: {len(_rows.base)} rows, read back and compared, {time.time() - began:.1f} s")
        return True
    except rowstore.Conflict:
        raise  # another server moved it a moment ago: this change must start from that copy
    except Exception as e:
        print(f"not moved to Turso, saving to the Blob store: {type(e).__name__}: {e}")
        _rows.forget()
        return False


def upload(db_path, overwrite=True, mirror=False):
    """Upload a consistent snapshot of the database. overwrite=False is create-only: it fails if a stored copy
    exists, so a copy that did not come from the store can never replace it (GAP3-10).

    Returns "uploaded", or "unchanged" when the file is byte-identical to the copy last downloaded or uploaded here:
    the 5 MB PUT is skipped then (plan Phase 10 item 1, SYNC-10).

    With Turso only the changed rows are sent (rowstore.py refuses a save that would undo another server's), and
    mirror=True also writes the full copy to the Blob store; a failure of that copy does not fail the save."""
    with _lock:
        sha = file_sha(db_path)
        if overwrite and sha == _state.get("file_sha"):
            _state["skipped"] = _state.get("skipped", 0) + 1
            return "unchanged"
        moved = ROWS and (_rows.version != 0 or _first_save(db_path))
        if moved:
            _rows.save(db_path)
            _state.update(checked=time.time(), file_sha=sha)
            if mirror:
                try:
                    _put(PATHNAME, _snapshot(db_path), "application/vnd.sqlite3", overwrite=True)
                except Exception as e:
                    print(f"copy to the Blob store failed: {type(e).__name__}: {e}")
            return "uploaded"
        r = _put(PATHNAME, _snapshot(db_path), "application/vnd.sqlite3", overwrite=overwrite)
        try:
            etag = r.json().get("etag")
        except ValueError:
            etag = None
        if not etag:
            try:  # the upload succeeded; a failed ETag lookup only means the next check re-downloads once
                etag = stored_etag()
            except Exception:
                etag = None
        _state.update(etag=etag, checked=time.time(), file_sha=sha)
        return "uploaded"


def ensure_fresh(db_path, max_age=30):
    """Re-download if another instance saved a newer copy (checked at most every max_age seconds).
    Returns "skipped", "fresh", "downloaded" or "error" (the store could not be checked; the local copy is kept)."""
    if not ENABLED or time.time() - _state["checked"] < max_age:
        return "skipped"
    if max_age and _state.get("writers"):
        return "skipped"  # a read during a change keeps the local copy (the change re-checks before it runs)
    with _lock:
        _state["checked"] = time.time()
        try:
            if ROWS:
                state = _rows.pull(db_path)
                if state == "reload":
                    return "downloaded" if download(db_path) else "fresh"
                if state == "updated":
                    _state["file_sha"] = None
                if _rows.version:
                    return "fresh"
            et = stored_etag()
            if et and et != _state["etag"]:
                return "downloaded" if download(db_path) else "fresh"
            return "fresh"
        except (requests.RequestException, ValueError, OSError, sqlite3.Error):
            return "error"


LEASE_PREFIX = "tender-radar/leases/"


def acquire_lease(name, ttl, now=None):
    """A refresh lease shared by every instance (plan Phase 11 item 2, SYNC-12): a small create-only object that says
    until when the holder runs. True when this caller may run: it created the object, or the one there has expired
    and was replaced. False when another holder's lease is still valid. The store being unreachable never blocks a
    run (True), so a Blob problem cannot stop the cron."""
    if not ENABLED:
        return True
    now = now or time.time()
    path = LEASE_PREFIX + name + ".json"
    body = json.dumps({"until": now + ttl, "at": now}).encode()
    try:
        _put(path, body, "application/json", overwrite=False)
        return True
    except requests.HTTPError as e:
        if getattr(e.response, "status_code", None) not in (400, 409, 412):
            return True
    except Exception:
        return True
    try:
        r = requests.get(_blob_url(path), params={"cache": "0"}, headers=_auth(), timeout=15)
        current = r.json() if r.status_code == 200 else {}
    except Exception:
        return True
    if float((current or {}).get("until") or 0) > now:
        return False
    try:
        _put(path, body, "application/json", overwrite=True)
    except Exception:
        pass
    return True


def release_lease(name):
    """Mark the lease expired (an overwrite: the store keeps the object, so no delete call is needed)."""
    if not ENABLED:
        return
    try:
        _put(LEASE_PREFIX + name + ".json", json.dumps({"until": 0, "at": time.time()}).encode(), "application/json",
             overwrite=True)
    except Exception as e:
        print(f"lease release failed: {type(e).__name__}: {e}")


def backup_daily(db_path, day=None):
    """Write today's snapshot (gzip) to backups/daily-<UTC date>.db.gz unless it already exists.
    Returns "done", "exists", "skipped" (already handled today on this instance) or "error". Never raises."""
    day = day or time.strftime("%Y-%m-%d", time.gmtime())
    if not ENABLED or _state["backup_day"] == day or time.time() < _state.get("backup_retry_at", 0.0):
        return "skipped"
    pathname = f"{BACKUP_PREFIX}{day}.db.gz"
    try:
        head = requests.head(_blob_url(pathname), params={"cache": "0"}, headers=_auth(), timeout=15)
        if head.status_code == 200:
            _state["backup_day"] = day
            return "exists"
        data = gzip.compress(_snapshot(db_path), compresslevel=6)
        try:
            _put(pathname, data, "application/gzip", overwrite=False)
        except requests.HTTPError as e:
            if getattr(e.response, "status_code", None) in (400, 409, 412):  # create-only refused: it exists already
                _state["backup_day"] = day
                return "exists"
            raise
        _state["backup_day"] = day
        return "done"
    except Exception as e:
        _state["backup_retry_at"] = time.time() + 600  # a failing store costs one attempt per 10 minutes, not every write
        print(f"daily backup failed: {type(e).__name__}: {e}")
        return "error"
