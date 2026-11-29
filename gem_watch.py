"""Watch GeM (bidplus.gem.gov.in) for new bids matching your keywords, closing-soon reminders,
and related news. Sends desktop and/or Telegram notifications.

    python gem_watch.py            # run forever, checking every interval_minutes
    python gem_watch.py --once     # single check (e.g. from Task Scheduler)
    python gem_watch.py --test     # send a test notification and exit
"""
import argparse
import json
import os
import re
import sys
import time
import tomllib
import urllib.parse
from datetime import datetime, timedelta

import feedparser
import requests

HERE = os.path.dirname(os.path.abspath(__file__))
STATE_FILE = os.path.join(HERE, "gem_watch_state.json")
GEM = "https://bidplus.gem.gov.in"
# Do not let a stale CA-bundle env var (e.g. from a PostgreSQL install) break HTTPS.
for var in ("CURL_CA_BUNDLE", "REQUESTS_CA_BUNDLE"):
    if os.environ.get(var) and not os.path.exists(os.environ[var]):
        del os.environ[var]


def log(msg):
    print(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {msg}", flush=True)


# ---------------------------------------------------------------- notifications
class Notifier:
    def __init__(self, cfg):
        self.desktop = cfg.get("desktop", True)
        self.tg_token = cfg.get("telegram_bot_token", "").strip()
        self.tg_chat = str(cfg.get("telegram_chat_id", "")).strip()

    def send(self, title, body, url=None):
        log(f"NOTIFY {title} | {body.splitlines()[0]}")
        if self.desktop:
            try:
                from win11toast import notify
                notify(title, body, on_click=url or GEM, app_id="GeM Watcher")
            except Exception as e:
                log(f"desktop notification failed: {e}")
        if self.tg_token and self.tg_chat:
            text = f"<b>{_esc(title)}</b>\n{_esc(body)}" + (f"\n{url}" if url else "")
            try:
                requests.post(f"https://api.telegram.org/bot{self.tg_token}/sendMessage",
                              data={"chat_id": self.tg_chat, "text": text, "parse_mode": "HTML",
                                    "disable_web_page_preview": "true"}, timeout=20)
            except requests.RequestException as e:
                log(f"telegram failed: {e}")


def _esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


# ---------------------------------------------------------------- GeM
class GemClient:
    def __init__(self):
        self.s = requests.Session()
        self.s.headers["User-Agent"] = "Mozilla/5.0 (GeM bid watcher; personal alerts)"
        self.token = None

    def _refresh_token(self):
        html = self.s.get(f"{GEM}/all-bids", timeout=30).text
        m = re.search(r'id="chash" value="([0-9a-f]+)"', html)
        if not m:
            raise RuntimeError("could not find GeM csrf token - page layout may have changed")
        self.token = m.group(1)

    def search(self, keyword, page=1):
        payload = {"page": page,
                   "param": {"searchBid": keyword, "searchType": "fullText"},
                   "filter": {"bidStatusType": "ongoing_bids", "byType": "all", "highBidValue": "",
                              "byEndDate": {"from": "", "to": ""}, "sort": "Bid-Start-Date-Latest"}}
        for attempt in range(2):
            if not self.token:
                self._refresh_token()
            r = self.s.post(f"{GEM}/all-bids-data", timeout=30,
                            data={"payload": json.dumps(payload), "csrf_bd_gem_nk": self.token})
            try:
                data = r.json()
                return [parse_bid(d) for d in data["response"]["response"]["docs"]]
            except (ValueError, KeyError, TypeError):
                self.token = None  # token expired; refresh once and retry
        raise RuntimeError(f"GeM search failed for {keyword!r} (HTTP {r.status_code})")


def _first(d, key, default=""):
    v = d.get(key, default)
    return v[0] if isinstance(v, list) and v else (v if v != [] else default)


def parse_bid(d):
    # GeM returns IST wall-clock times with a misleading 'Z' suffix.
    end = _first(d, "final_end_date_sort")
    is_ra = "/R/" in _first(d, "b_bid_number")
    doc_id = _first(d, "b_id_parent") if is_ra else _first(d, "b_id")
    return {
        "number": _first(d, "b_bid_number"),
        "parent": _first(d, "b_bid_number_parent"),
        "item": _first(d, "bd_category_name") or _first(d, "b_category_name"),
        "qty": _first(d, "b_total_quantity"),
        "ministry": _first(d, "ba_official_details_minName"),
        "dept": _first(d, "ba_official_details_deptName"),
        "start": _first(d, "final_start_date_sort")[:16].replace("T", " "),
        "end": end[:16].replace("T", " "),
        "end_dt": datetime.fromisoformat(end[:19]) if end else None,
        "url": f"{GEM}/showbidDocument/{doc_id}" if doc_id else f"{GEM}/all-bids",
    }


def bid_matches(bid, cfg):
    item = bid["item"].lower()
    if any(x.lower() in item for x in cfg.get("exclude", [])):
        return False
    depts = [x.lower() for x in cfg.get("departments", [])]
    where = f"{bid['ministry']} {bid['dept']}".lower()
    return not depts or any(x in where for x in depts)


def describe(bid):
    who = " / ".join(x for x in (bid["ministry"], bid["dept"]) if x)
    return f"{bid['item'][:120]}\nQty {bid['qty']} | {who}\nCloses {bid['end']} ({bid['number']})"


# ---------------------------------------------------------------- news
def fetch_news(query, cfg):
    q = urllib.parse.quote(query)
    hl, gl = cfg.get("language", "en-IN"), cfg.get("country", "IN")
    url = f"https://news.google.com/rss/search?q={q}&hl={hl}&gl={gl}&ceid={gl}:{hl.split('-')[0]}"
    feed = feedparser.parse(requests.get(url, timeout=30).content)
    return [{"id": e.get("id") or e.link, "title": e.title, "url": e.link,
             "source": e.get("source", {}).get("title", "")} for e in feed.entries]


# ---------------------------------------------------------------- main loop
def load_state():
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {"bids": {}, "news": [], "reminded": {}}


def save_state(state):
    state["news"] = state["news"][-2000:]
    tmp = STATE_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=1, default=str)
    os.replace(tmp, STATE_FILE)


def check(cfg, state, gem, notifier):
    first_run = not state["bids"] and not state["news"]
    gcfg, new_bids = cfg.get("gem", {}), []

    for kw in gcfg.get("keywords", []):
        for page in range(1, gcfg.get("pages_per_keyword", 3) + 1):
            try:
                bids = gem.search(kw, page)
            except Exception as e:
                log(f"GeM error ({kw}): {e}")
                break
            time.sleep(2)  # be polite to GeM
            fresh = 0
            for b in bids:
                if b["number"] in state["bids"]:
                    continue
                fresh += 1
                if not bid_matches(b, gcfg):
                    continue
                b["keyword"] = kw
                state["bids"][b["number"]] = {k: v for k, v in b.items() if k != "end_dt"}
                new_bids.append(b)
            if not bids or fresh == 0:
                break  # newest-first: nothing new on this page means nothing further

    if first_run:
        notifier.send("GeM watcher started",
                      f"Tracking {len(new_bids)} open bids for: {', '.join(gcfg.get('keywords', []))}")
    else:
        for b in new_bids:
            notifier.send(f"New GeM bid: {b['keyword']}", describe(b), b["url"])

    # closing-soon reminders
    now = datetime.now()
    for num, b in list(state["bids"].items()):
        end = datetime.fromisoformat(b["end"]) if b.get("end") else None
        if not end or end < now - timedelta(days=2):
            state["bids"].pop(num, None)
            state["reminded"].pop(num, None)
            continue
        left = (end - now).total_seconds() / 3600
        done = state["reminded"].setdefault(num, [])
        for h in sorted(gcfg.get("closing_reminders_hours", []), reverse=True):
            if 0 < left <= h and h not in done:
                done.append(h)
                if not first_run:
                    notifier.send(f"GeM bid closes in {left:.1f} h", describe(b), b["url"])

    # news
    ncfg, seen = cfg.get("news", {}), set(state["news"])
    for q in ncfg.get("queries", []):
        try:
            items = fetch_news(q, ncfg)
        except Exception as e:
            log(f"news error ({q}): {e}")
            continue
        for it in items:
            if it["id"] in seen:
                continue
            seen.add(it["id"])
            state["news"].append(it["id"])
            if not first_run:
                notifier.send(f"News: {q}", f"{it['title']}\n{it['source']}", it["url"])

    save_state(state)
    log(f"check done: {len(new_bids)} new bids, tracking {len(state['bids'])}")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--config", default=os.path.join(HERE, "gem_watch.toml"))
    p.add_argument("--once", action="store_true")
    p.add_argument("--test", action="store_true")
    args = p.parse_args()

    with open(args.config, "rb") as f:
        cfg = tomllib.load(f)
    notifier = Notifier(cfg.get("notify", {}))
    if args.test:
        notifier.send("GeM watcher test", "Notifications are working.", GEM)
        return

    gem, state = GemClient(), load_state()
    interval = max(5, cfg.get("interval_minutes", 15)) * 60
    while True:
        try:
            check(cfg, state, gem, notifier)
        except Exception as e:
            log(f"check failed: {e}")
        if args.once:
            return
        time.sleep(interval)


if __name__ == "__main__":
    sys.exit(main())
