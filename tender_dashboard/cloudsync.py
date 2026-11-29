"""Keep the SQLite database in a private Vercel Blob store, so data survives serverless restarts.

Serverless instances start with an empty /tmp. On a cold start the database is downloaded from the Blob store
(falling back to seed.db the very first time); after every change it is uploaded again. Shortlists, notes, seen
markers, deadline-reminder state and push-notification subscriptions therefore persist.

Only active when BLOB_READ_WRITE_TOKEN is set (Vercel adds it when a Blob store is connected to the project).
Single-user app: the last write wins, and instances re-check the stored copy at most every 30 seconds.
"""
import os
import sqlite3
import tempfile
import threading
import time

import requests

API = os.environ.get("VERCEL_BLOB_API_URL", "https://vercel.com/api/blob")
API_VERSION = "12"
PATHNAME = "tender-radar/tenders.db"
TOKEN = os.environ.get("BLOB_READ_WRITE_TOKEN", "")
STORE_ID = TOKEN.split("_")[3] if TOKEN.count("_") >= 4 else ""
ENABLED = bool(TOKEN and STORE_ID)
_lock = threading.Lock()
_state = {"etag": None, "checked": 0.0}


def _blob_url():
    return f"https://{STORE_ID}.private.blob.vercel-storage.com/{PATHNAME}"


def download(dest):
    """Fetch the stored database into dest. Returns True if a stored copy exists."""
    r = requests.get(_blob_url(), params={"cache": "0"}, headers={"authorization": f"Bearer {TOKEN}"}, timeout=30)
    if r.status_code == 404:
        return False
    r.raise_for_status()
    tmp = dest + ".download"
    with open(tmp, "wb") as f:
        f.write(r.content)
    for suffix in ("-wal", "-shm"):
        try:
            os.remove(dest + suffix)
        except FileNotFoundError:
            pass
    os.replace(tmp, dest)
    _state.update(etag=r.headers.get("etag"), checked=time.time())
    return True


def stored_etag():
    r = requests.head(_blob_url(), params={"cache": "0"}, headers={"authorization": f"Bearer {TOKEN}"}, timeout=15)
    return r.headers.get("etag") if r.ok else None


def upload(db_path):
    """Upload a consistent snapshot of the database (SQLite backup API, so pending WAL pages are included)."""
    with _lock:
        fd, snap = tempfile.mkstemp(suffix=".db", dir=os.path.dirname(db_path) or None)
        os.close(fd)
        try:
            src, dst = sqlite3.connect(db_path, timeout=15), sqlite3.connect(snap)
            src.backup(dst)
            src.close()
            dst.execute("PRAGMA journal_mode=DELETE")
            dst.close()
            with open(snap, "rb") as f:
                data = f.read()
        finally:
            os.remove(snap)
        r = requests.put(f"{API}/", params={"pathname": PATHNAME}, data=data, timeout=60, headers={
            "authorization": f"Bearer {TOKEN}", "x-api-version": API_VERSION, "x-vercel-blob-store-id": STORE_ID,
            "x-vercel-blob-access": "private", "x-add-random-suffix": "0", "x-allow-overwrite": "1",
            "x-content-type": "application/vnd.sqlite3", "x-content-length": str(len(data))})
        r.raise_for_status()
        _state.update(etag=r.json().get("etag") or stored_etag(), checked=time.time())


def ensure_fresh(db_path, max_age=30):
    """Re-download if another instance saved a newer copy (checked at most every max_age seconds)."""
    if not ENABLED or time.time() - _state["checked"] < max_age:
        return
    with _lock:
        _state["checked"] = time.time()
        try:
            et = stored_etag()
            if et and et != _state["etag"]:
                download(db_path)
        except requests.RequestException:
            pass  # keep working on the local copy
