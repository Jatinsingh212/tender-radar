"""Read-only baseline metrics for a COPY of tenders.db. Usage: python baseline_db.py <path-to-copy>"""
import json, re, sqlite3, sys, datetime, collections

path = sys.argv[1]
con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
con.row_factory = sqlite3.Row
q = lambda sql, *a: con.execute(sql, a).fetchall()
one = lambda sql, *a: con.execute(sql, a).fetchone()[0]
today = datetime.date(2026, 11, 28).isoformat()

print("== tables ==")
for r in q("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"):
    print(f"  {r['name']}: {one(f'SELECT COUNT(*) FROM {r[0]}')}")
print("== indexes ==")
for r in q("SELECT name, tbl_name, sql FROM sqlite_master WHERE type='index'"):
    print(f"  {r['name']} on {r['tbl_name']} {'(auto)' if r['sql'] is None else r['sql']}")

print("== opp headline ==")
print("  total", one("SELECT COUNT(*) FROM opp"))
for r in q("SELECT status, COUNT(*) c FROM opp GROUP BY status ORDER BY c DESC"):
    print(f"  status={r['status']!r}: {r['c']}")
nodl = "(deadline IS NULL OR deadline='')"
print("  open_no_deadline", one(f"SELECT COUNT(*) FROM opp WHERE status='open' AND {nodl}"))
print("  open_past_deadline_still_open", one("SELECT COUNT(*) FROM opp WHERE status='open' AND deadline<>'' AND deadline < ?", today))
print("  deadline_not_iso", one("SELECT COUNT(*) FROM opp WHERE deadline<>'' AND deadline IS NOT NULL AND deadline NOT GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]*'"))
hasdocs = "(docs IS NOT NULL AND docs NOT IN ('', '{}', 'null'))"
print("  with_docs", one(f"SELECT COUNT(*) FROM opp WHERE {hasdocs}"))
print("  distinct_sources", one("SELECT COUNT(DISTINCT source) FROM opp"))
print("  themes_consultancy", one("SELECT COUNT(*) FROM opp WHERE themes LIKE '%Consultancy%'"))
print("  open_relevance>=25", one("SELECT COUNT(*) FROM opp WHERE status='open' AND relevance>=25"))
print("  open_relevance<25", one("SELECT COUNT(*) FROM opp WHERE status='open' AND relevance<25"))
print("  manual_rows", one("SELECT COUNT(*) FROM opp WHERE manual=1"), " starred", one("SELECT COUNT(*) FROM opp WHERE starred=1"),
      " with_notes", one("SELECT COUNT(*) FROM opp WHERE notes IS NOT NULL AND notes<>''"))
print("  first_seen range", [datetime.datetime.fromtimestamp(x).isoformat(timespec='minutes') if x else None
                              for x in con.execute("SELECT MIN(first_seen), MAX(first_seen) FROM opp").fetchone()])
print("  last_seen max", datetime.datetime.fromtimestamp(one("SELECT MAX(last_seen) FROM opp")).isoformat(timespec='minutes'))

print("== per source (total / open / open_no_deadline / with_docs / newest first_seen / newest last_seen) ==")
rows = q(f"""SELECT source, COUNT(*) total, SUM(status='open') open, SUM(status='open' AND {nodl}) open_nodl,
             SUM({hasdocs}) docs, MAX(first_seen) fs, MAX(last_seen) ls FROM opp GROUP BY source ORDER BY total DESC""")
for r in rows:
    fs = datetime.datetime.fromtimestamp(r['fs']).strftime('%Y-%m-%d') if r['fs'] else '-'
    ls = datetime.datetime.fromtimestamp(r['ls']).strftime('%Y-%m-%d') if r['ls'] else '-'
    print(f"  {r['source'][:38]:38} {r['total']:5} {r['open']:5} {r['open_nodl']:5} {r['docs']:5}  fs={fs} ls={ls}")

print("== id prefixes ==")
pre = collections.Counter(r[0].split(':', 1)[0] if ':' in r[0] else '(none)' for r in q("SELECT id FROM opp"))
print("  ", dict(pre.most_common(40)))

print("== meta keys ==")
for r in q("SELECT k, LENGTH(v) n FROM meta ORDER BY k"):
    print(f"  {r['k']} ({r['n']} chars)")
lr = con.execute("SELECT v FROM meta WHERE k='last_refresh'").fetchone()
if lr:
    d = json.loads(lr[0])
    print("== last_refresh ==")
    print("  keys:", list(d.keys()) if isinstance(d, dict) else type(d))
    src = d.get('sources') if isinstance(d, dict) else d
    if isinstance(d, dict):
        for k in ('at', 'started', 'finished', 'total', 'new', 'changed', 'secs', 'mode'):
            if k in d: print(f"  {k}: {d[k]}")
    if isinstance(src, list):
        for s in src:
            err = str(s.get('error') or s.get('err') or '')[:160].replace('\n', ' ')
            print(f"  - {s.get('name')}: ok={s.get('ok')} count={s.get('count')} new={s.get('new')} secs={s.get('secs')} err={err!r}")
    elif isinstance(src, dict):
        for name, s in src.items():
            print(f"  - {name}: {json.dumps(s)[:240]}")

print("== notify_log ==")
print("  total", one("SELECT COUNT(*) FROM notify_log"))
for r in q("SELECT channel, COUNT(*) c, SUM(ok) okc, MIN(at) a, MAX(at) b FROM notify_log GROUP BY channel"):
    a = datetime.datetime.fromtimestamp(r['a']).strftime('%Y-%m-%d') if r['a'] else '-'
    b = datetime.datetime.fromtimestamp(r['b']).strftime('%Y-%m-%d') if r['b'] else '-'
    print(f"  {r['channel']}: {r['c']} sent, ok={r['okc']}, {a} .. {b}")
for r in q("SELECT at, channel, ok, substr(title,1,70) t, substr(replace(body, char(10), ' | '),1,150) b FROM notify_log ORDER BY at DESC LIMIT 6"):
    print(f"  [{datetime.datetime.fromtimestamp(r['at']).strftime('%m-%d %H:%M')}] {r['channel']} ok={r['ok']} {r['t']!r} :: {r['b']!r}")

print("== source_health rows ==", one("SELECT COUNT(*) FROM sqlite_master WHERE name='source_health'") and one("SELECT COUNT(*) FROM source_health"))
print("== portal_check ==", one("SELECT COUNT(*) FROM portal_check"))
print("== schedule ==", one("SELECT COUNT(*) FROM schedule"), " push_sub:", one("SELECT COUNT(*) FROM push_sub"))

print("== relevance histogram (open) ==")
for r in q("SELECT (relevance/10)*10 b, COUNT(*) c FROM opp WHERE status='open' GROUP BY b ORDER BY b"):
    print(f"  {r['b']:3}-{r['b']+9:3}: {r['c']}")

print("== flags present (all rows) ==")
fc = collections.Counter()
for (f,) in q("SELECT flags FROM opp WHERE flags IS NOT NULL AND flags<>'' AND flags<>'[]'"):
    try:
        for x in json.loads(f): fc[x] += 1
    except Exception:
        fc['<unparseable>'] += 1
print("  ", dict(fc.most_common()))

print("== change kinds (all rows) ==")
ck = collections.Counter(); cf = collections.Counter(); n_with = 0
for (c,) in q("SELECT changes FROM opp WHERE changes IS NOT NULL AND changes NOT IN ('', '[]')"):
    try:
        lst = json.loads(c); n_with += 1
        for e in lst:
            ck[e.get('kind') or '(none)'] += 1; cf[e.get('field')] += 1
    except Exception:
        ck['<unparseable>'] += 1
print("  rows_with_changes", n_with, " kinds", dict(ck.most_common()), " fields", dict(cf.most_common()))

print("== docs JSON shapes ==")
shapes = collections.Counter()
for (dj,) in q(f"SELECT docs FROM opp WHERE {hasdocs}"):
    try:
        o = json.loads(dj); shapes[tuple(sorted(o.keys())) if isinstance(o, dict) else type(o).__name__] += 1
    except Exception:
        shapes['<unparseable>'] += 1
print("  ", dict(shapes.most_common(10)))

print("== most repeated reference values ==")
for r in q("SELECT reference, COUNT(*) c, COUNT(DISTINCT source) s FROM opp WHERE reference IS NOT NULL AND reference<>'' GROUP BY reference HAVING c>1 ORDER BY c DESC LIMIT 12"):
    print(f"  {r['c']:3}x ({r['s']} src) {r['reference'][:80]!r}")
print("  rows sharing a non-empty reference with another row:",
      one("SELECT COALESCE(SUM(c),0) FROM (SELECT COUNT(*) c FROM opp WHERE reference<>'' GROUP BY reference HAVING c>1)"))
print("  exact duplicate (title, authority) pairs across different ids:",
      one("SELECT COUNT(*) FROM (SELECT title, authority, COUNT(*) c FROM opp GROUP BY lower(title), lower(authority) HAVING c>1)"))
