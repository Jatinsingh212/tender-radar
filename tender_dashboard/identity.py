"""Notices and tender identity (plan Phase 8).

Ids never change and rows are never merged or deleted: notes, stars, /api/doc and the PC push all key on opp.id.
Instead every row gets:
  * notice_type: what a notice row is (corrigendum, extension, cancellation, prebid, result), read from the start of
    its title only, with word boundaries, after removing standing boilerplate such as BHEL's corrigendum note (CHG-4);
  * canon_key and opp_alias rows: strong identifiers only (GeM bid number and bid document, World Bank procurement
    reference, UNDP reference without its ",N" re-issue suffix, NIC tender id without its "_N" suffix, a validated
    tender number). Rows that share one are the same procurement (CHG-7, CHG-8, SRC-16);
  * parent_id / link_rule: a notice points at its tender, a re-issue or a later stage at the first row. Title
    similarity only ever produces a suggestion that a person confirms (about half of those are wrong).
Flags: text flags are recomputed from the title on every write; event flags (a deadline moved, a re-issue, a linked
cancellation) stay, and are kept apart in opp.event_flags (CHG-6).

Pure functions plus relink(), which recomputes the derived columns for every row in one transaction (the caller
commits). Only the standard library is imported.
"""
import json
import re
import time

NOTICE_TYPES = ("cancellation", "result", "extension", "corrigendum", "prebid")  # precedence, strongest first
NOTICE_TEXT = {"cancellation": "Cancellation notice", "result": "Result notice", "extension": "Extension notice",
               "corrigendum": "Corrigendum", "prebid": "Pre-bid notice"}
EVENT_FLAGS = ("extension", "reduced", "eligibility_change", "jv_change", "cancel_notice", "cancelled", "reissued")
STAGE_SOURCES = {"GeM", "World Bank"}  # rows sharing an identifier there are stages of one procurement

_BOILERPLATE = (
    re.compile(r"\bnote\s*[-:–]?\s*all future (?:corrigend|addend|amendment).*$", re.I | re.S),
    re.compile(r"\b(?:the )?tender(?: enquiry)? (?:is|has been) (?:published|issued) on gem and bhel portals.*$", re.I | re.S),
    re.compile(r"\bany (?:further )?(?:corrigendum|addendum|amendment)s?\b[^.]{0,80}\b(?:will|shall) be (?:published|posted|hosted|uploaded)\b[^.]*\.?", re.I),
)
_PATTERNS = (
    ("cancellation", re.compile(r"\b(?:cancell?ation|cancell?ed|withdrawal of (?:the )?(?:tender|rfp|eoi|bid|notice)|"
                                r"annul(?:ment|led))\b", re.I)),
    ("result", re.compile(r"\b(?:(?:final|technical|financial|commercial|pre-?qualification|qualification|evaluation|"
                          r"bid|tender)\s+(?:bid\s+)?results?|results?\s+of\s+(?:the\s+)?(?:tender|bid|rfp|eoi|"
                          r"evaluation|technical|financial)|list of (?:qualified|shortlisted|successful))\b", re.I)),
    ("extension", re.compile(r"\b(?:(?:date|time|deadline|tender|bid)\s+extension|extension\s+of\b(?:\W+\w+){0,8}?\W+"
                             r"(?:dates?|deadline|schedule)|extended\b(?:\W+\w+){0,4}?\W+(?:dates?|deadline))\b", re.I)),
    ("corrigendum", re.compile(r"\b(?:corrigend(?:um|a)|addend(?:um|a)|amendments?|errat(?:um|a)|revised\s+(?:dates?|"
                               r"schedule|boq|tender|rfp|bid|eoi|time))", re.I)),
    ("prebid", re.compile(r"\b(?:pre-?bid|pre-?tender|pre-?proposal)\b(?!\s*tie)", re.I)),  # "Pre-bid tie-up" is a tender
)
_PREBID_OPENER = re.compile(r"^\W*(?:clarifications?|replies to (?:the )?queries|responses? to (?:the )?queries|"
                            r"minutes of)\b", re.I)  # only when the title, or a segment of it, opens with these
_SEGMENT_NOTICE = re.compile(r"^\W*(?:corrigend(?:um|a)|addend(?:um|a)|amendments?)\s+(?:no\.?\s*\d+\s+)?to\b", re.I)
_SEPARATORS = re.compile(r"\s+[-–—|]\s+|:\s+|\s*�+\s*")
_CORRIGENDUM_WORD = re.compile(r"\b(?:corrigend(?:um|a)|addend(?:um|a)|amendments?)", re.I)
_RETENDER = re.compile(r"\bre-?tender(?:ed|ing)?\b", re.I)

GEM_NO = re.compile(r"\bGEM/\d{4}/[BR]/\d{4,}\b", re.I)
GEM_DOC = re.compile(r"showbidDocument/(\d+)", re.I)
NIC_ID = re.compile(r"^(\d{4}_[A-Z0-9]+_\d+)_\d+$", re.I)
TENDER_NO = re.compile(r"\b[A-Z][A-Z0-9().&-]*(?:\s?/\s?[A-Z0-9().&-]+){2,}", re.I)
_GENERIC_REF = re.compile(r"^(?:request f\. quotation|rfp \(\d env\.\)|inv\. to bid \(\d env\.\)|procurement plan|"
                          r"call for proposal|\d{1,3})$", re.I)
_STOP = set("a an and the of for to in on at by with from as or is are be this that notice tender tenders rfp rfq eoi "
            "reoi bid bids no number dated date dt corrigendum corrigenda addendum addenda amendment amendments "
            "clarification clarifications cancellation extension pre prebid result results revised regarding ref "
            "reg request proposal proposals expression interest invitation selection hiring services service "
            "work works supply".split())


def strip_boilerplate(text):
    for p in _BOILERPLATE:
        text = p.sub(" ", text or "")
    return re.sub(r"\s+", " ", text).strip()


def _lead_segments(title):
    """The parts of a title a notice word must open: its first twelve words, and a later segment only when it
    reads "Addenda to ..." / "Corrigendum to ..." (AIIB: "<project> – Addenda to Specific Procurement Notice")."""
    parts = [p for p in _SEPARATORS.split(title) if p.strip()]
    if not parts:
        return []
    lead = [" ".join(parts[0].split()[:12])]
    lead += [" ".join(p.split()[:12]) for p in parts[1:] if _SEGMENT_NOTICE.search(p)]
    if len(parts) > 1 and len(parts[0].split()) <= 3:  # "Corrigendum 2: Extension of tender submission date ..."
        lead.append(" ".join(parts[1].split()[:12]))
    return lead


def notice_type(title):
    """The notice type a title opens with, or "" for a tender. Title-led and word-bounded: 'bond cancellation' in a
    GeM scope or 'results verification' late in a World Bank title is no notice."""
    segments = _lead_segments(strip_boilerplate(title))
    lead = " | ".join(segments)
    if not lead:
        return ""
    for kind, pattern in _PATTERNS:
        if pattern.search(lead) or (kind == "prebid" and any(_PREBID_OPENER.search(x) for x in segments)):
            return kind
    return ""


def text_flags(title, ntype=None):
    """Flags read from the title text, recomputed on every write: corrigendum (a corrigendum word anywhere in the
    title, after the boilerplate), cancellation and extension (only from a notice of that type), re-tender."""
    t = strip_boilerplate(title)
    ntype = notice_type(title) if ntype is None else ntype
    flags = set()
    if _CORRIGENDUM_WORD.search(t) or ntype == "corrigendum":
        flags.add("corrigendum")
    if ntype in ("cancellation", "extension"):
        flags.add(ntype)
    if _RETENDER.search(t):
        flags.add("re-tender")
    return flags


def merge_flags(text, events):
    return sorted(set(text) | set(events))


def _norm_no(token):
    return re.sub(r"\s+", "", token).upper().rstrip(".-")


def valid_reference(ref):
    """A reference that identifies one tender: at least three digits, a letter or a separator, and not one of the
    procurement-type values some portals put in the reference column (SRC-10)."""
    ref = (ref or "").strip()
    ref = re.split(r"\s+(?:dated|date|dt\.?)\b", ref, flags=re.I)[0].strip()
    if not ref or _GENERIC_REF.match(ref) or len(re.sub(r"\D", "", ref)) < 3 or len(ref) < 5:
        return ""
    return _norm_no(ref)


def canon_key(row):
    """The strongest identifier of a row, or "" when it has none."""
    src, ref, rid = row.get("source") or "", row.get("reference") or "", row.get("id") or ""
    if src == "GeM":
        m = GEM_NO.search(rid) or GEM_NO.search(ref)
        if m:
            return "gemno:" + m.group(0).upper()
        m = GEM_DOC.search(row.get("link") or "")
        return f"gemdoc:{m.group(1)}" if m else ""
    m = GEM_NO.search(ref)
    if m:
        return "gemno:" + m.group(0).upper()  # a GeM bid listed on another portal (SAIL, BPCL, Oil India, NTPC)
    if src == "World Bank":
        return f"wb:{_norm_no(ref)}" if re.search(r"-\d{4,}-", ref) else ""
    if src == "UNDP":
        base = ref.split(",")[0].strip()
        return f"undp:{_norm_no(base)}" if valid_reference(base) else ""
    m = NIC_ID.match(ref.strip())
    if m:
        return f"nic:{ref.strip().upper()}"  # the full id: "_2", "_3" are other works of the same notice (NIT)
    v = valid_reference(ref)
    return f"tn:{src}:{v}" if v else ""


def own_aliases(row):
    """[(alias, rule)]: identifiers of the row itself."""
    out = []
    key = canon_key(row)
    if key:
        out.append((key, "canon"))
    if (row.get("source") or "") == "GeM":
        m = GEM_DOC.search(row.get("link") or "")
        if m:
            out.append((f"gemdoc:{m.group(1)}", "gem_document"))  # the B and R stages share one bid document
    m = NIC_ID.match((row.get("reference") or "").strip())
    if m:
        out.append((f"nit:{m.group(1).upper()}", "nit"))  # works published under one notice inviting tenders
    return out


def token_aliases(row):
    """[(alias, "token")]: tender numbers in a tender's own title or scope. Static portals such as EXIM leave the
    reference empty, so a notice naming the number can only be matched here. Used as notice targets only: two tenders
    citing one framework number are not one procurement."""
    own = {a for a, _ in own_aliases(row)}
    return [(a, "token") for a, _ in pointer_aliases(row) if a not in own]


def pointer_aliases(row):
    """[(alias, rule)]: identifiers a notice names in its title or scope (rule R2: 5 of 5 correct on the baseline)."""
    text = f"{row.get('title') or ''} {row.get('scope') or ''}"
    out = [("gemno:" + m.group(0).upper(), "number") for m in GEM_NO.finditer(text)]
    for m in TENDER_NO.finditer(text):
        tok = m.group(0)
        if len(re.sub(r"\D", "", tok)) >= 2 and len(tok) >= 8 and not GEM_NO.match(tok):
            out.append((f"tn:{row.get('source') or ''}:{_norm_no(tok)}", "number"))
    return out


def record_event(con, opp_id, event, old="", new="", origin="", now=None):
    """Append one row to opp_change (append-only: never changed or deleted)."""
    con.execute("INSERT INTO opp_change (opp_id, at, event, old, new, origin) VALUES (?,?,?,?,?,?)",
                (opp_id, now or time.time(), event, str(old or "")[:300], str(new or "")[:300], origin))


def events_for(con, opp_id, limit=100):
    return [dict(r) for r in con.execute("SELECT * FROM opp_change WHERE opp_id=? ORDER BY seq DESC LIMIT ?",
                                         (opp_id, int(limit)))]


def _decisions(con):
    return {(r[0], r[1]): r[2] for r in con.execute("SELECT child_id, parent_id, decision FROM opp_link_decision")}


def relink(con, now=None):
    """Recompute notice_type, canon_key, flags, opp_alias and the automatic links of every row. Links a person made
    (link_rule "person") and links a person rejected are kept as decided. New links are recorded in opp_change; a
    linked cancellation notice puts "cancel_notice" on its tender for a person to confirm. Returns counts."""
    now = now or time.time()
    rows = [dict(r) for r in con.execute(
        "SELECT id, source, title, scope, reference, link, status, first_seen, flags, event_flags, notice_type, "
        "canon_key, parent_id, link_rule FROM opp")]
    decisions = _decisions(con)
    owners = {}  # alias -> [(first_seen, id)] of the rows it identifies (non-notices first)
    alias_rows, by_id = [], {}
    for r in rows:
        r["ntype"] = notice_type(r["title"])
        r["ckey"] = canon_key(r)
        r["own"] = own_aliases(r)
        r["ptr"] = pointer_aliases(r) if r["ntype"] else []
        by_id[r["id"]] = r
        for alias, rule in r["own"]:
            alias_rows.append((alias, r["id"], rule))
            owners.setdefault(alias, []).append((not r["ntype"], r["first_seen"] or 0, r["id"], "own"))
        for alias, rule in r["ptr"]:
            alias_rows.append((alias, r["id"], rule))
        if not r["ntype"]:
            for alias, rule in token_aliases(r):
                owners.setdefault(alias, []).append((True, r["first_seen"] or 0, r["id"], "token"))
    for v in owners.values():
        v.sort(key=lambda x: (not x[0], x[1], x[2]))  # tenders before notices, then first seen
    con.execute("DELETE FROM opp_alias")  # a derived index, rebuilt in full from the rows above
    con.executemany("INSERT OR IGNORE INTO opp_alias (alias, opp_id, rule) VALUES (?,?,?)", alias_rows)

    counts = {"notices": 0, "linked": 0, "new_links": 0, "flags_changed": 0}
    cancel_targets = set()
    for r in rows:
        parent, rule = "", ""
        if r["link_rule"] == "person":
            parent, rule = r["parent_id"], "person"
        else:
            for alias, arule in (r["ptr"] + r["own"]) if r["ntype"] else r["own"]:
                cands = [x for x in owners.get(alias, []) if x[2] != r["id"] and x[0]]  # tenders only
                if r["ntype"] == "":  # tender to tender: own identifiers only, and only towards the first row
                    cands = [x for x in cands if x[3] == "own" and (x[1], x[2]) < (r["first_seen"] or 0, r["id"])]
                cands = [x for x in cands if decisions.get((r["id"], x[2])) != "rejected"]
                if r["ntype"]:  # a notice: its own portal first, an identifier of the row itself before a mention
                    cands.sort(key=lambda x: (by_id[x[2]]["source"] != r["source"], x[3] != "own", x[1], x[2]))
                if cands:
                    parent = cands[0][2]
                    p = by_id[parent]
                    if r["ntype"]:
                        rule = "number" if arule == "number" else "canon"
                    elif arule == "nit":
                        rule = "sibling"  # another work of the same notice, not a repeat
                    elif p["source"] != r["source"]:
                        rule = "same"  # one GeM bid listed on two portals
                    elif r["source"] in STAGE_SOURCES or "awarded" in (p["status"], r["status"]):
                        rule = "stage"
                    else:
                        rule = "reissue"
                    break
        ev = set(json.loads(r["event_flags"] or "[]"))
        if parent and parent != (r["parent_id"] or ""):
            record_event(con, r["id"], "linked", r["parent_id"] or "", parent, f"relink:{rule}", now)
            counts["new_links"] += 1
            if rule == "reissue":
                record_event(con, r["id"], "reissued", "", parent, "relink", now)
                ev.add("reissued")
        if parent and r["ntype"] == "cancellation" and decisions.get((r["id"], parent)) != "kept_open":
            cancel_targets.add((parent, r["id"]))
        flags = merge_flags(text_flags(r["title"], r["ntype"]), ev)
        new_cols = (r["ntype"], r["ckey"], parent, rule, json.dumps(sorted(ev)), json.dumps(flags))
        old_cols = (r["notice_type"] or "", r["canon_key"] or "", r["parent_id"] or "", r["link_rule"] or "",
                    r["event_flags"] or "[]", r["flags"] or "[]")
        if json.loads(old_cols[5]) != flags:
            counts["flags_changed"] += 1
        if new_cols[:4] != old_cols[:4] or json.loads(old_cols[4]) != sorted(ev) or json.loads(old_cols[5]) != flags:
            con.execute("UPDATE opp SET notice_type=?, canon_key=?, parent_id=?, link_rule=?, event_flags=?, flags=? "
                        "WHERE id=?", new_cols + (r["id"],))
        counts["notices"] += bool(r["ntype"])
        counts["linked"] += bool(parent)
    for parent, child in cancel_targets:
        p = con.execute("SELECT status, event_flags, flags FROM opp WHERE id=?", (parent,)).fetchone()
        ev = set(json.loads(p["event_flags"] or "[]"))
        if p["status"] == "cancelled" or "cancel_notice" in ev:
            continue
        ev.add("cancel_notice")
        con.execute("UPDATE opp SET event_flags=?, flags=? WHERE id=?",
                    (json.dumps(sorted(ev)), json.dumps(sorted(set(json.loads(p["flags"] or "[]")) | {"cancel_notice"})), parent))
        record_event(con, parent, "cancel_notice", "", child, "relink", now)
    return counts


def _tokens(text):
    words = re.findall(r"[a-z][a-z0-9]+", strip_boilerplate(text).lower())
    return {w for w in words if w not in _STOP and len(w) > 2}


def suggestions(con, opp_id, limit=3, threshold=0.5):
    """Possible tenders for an unlinked notice, by title similarity (rule R4): same source, a tender seen no later
    than the notice, Jaccard >= threshold over the meaningful words; only for titles with three or more of them.
    Suggestions only: about half are wrong, so a person confirms each one."""
    n = con.execute("SELECT id, source, authority, title, first_seen, notice_type, parent_id FROM opp WHERE id=?",
                    (opp_id,)).fetchone()
    if n is None or not n["notice_type"] or n["parent_id"]:
        return []
    mine = _tokens(n["title"])
    if len(mine) < 3:
        return []
    rejected = {p for (c, p), d in _decisions(con).items() if c == opp_id and d == "rejected"}
    out = []
    for r in con.execute("SELECT id, title, deadline, status, first_seen, authority FROM opp WHERE source=? AND id<>? "
                         "AND notice_type='' AND first_seen<=?", (n["source"], opp_id, (n["first_seen"] or 0) + 86400)):
        if r["id"] in rejected:
            continue
        theirs = _tokens(r["title"])
        if not theirs:
            continue
        j = len(mine & theirs) / len(mine | theirs)
        if j >= threshold:
            out.append({"id": r["id"], "title": r["title"], "deadline": r["deadline"], "status": r["status"],
                        "score": round(j, 2)})
    out.sort(key=lambda x: -x["score"])
    return out[:limit]


def decide_link(con, child_id, parent_id, accept, actor, now=None):
    """A person links a notice to a tender (accept) or rejects a suggestion. The caller commits."""
    now = now or time.time()
    rows = {r["id"]: r for r in con.execute("SELECT id, parent_id, notice_type FROM opp WHERE id IN (?, ?)",
                                            (child_id, parent_id))}
    if child_id not in rows or parent_id not in rows or child_id == parent_id:
        raise ValueError("no such tender")
    con.execute("INSERT OR REPLACE INTO opp_link_decision (child_id, parent_id, decision, at, actor) VALUES (?,?,?,?,?)",
                (child_id, parent_id, "linked" if accept else "rejected", now, actor))
    if accept:
        con.execute("UPDATE opp SET parent_id=?, link_rule='person' WHERE id=?", (parent_id, child_id))
        record_event(con, child_id, "linked", rows[child_id]["parent_id"] or "", parent_id, f"person:{actor}", now)
    elif rows[child_id]["parent_id"] == parent_id:
        con.execute("UPDATE opp SET parent_id='', link_rule='' WHERE id=?", (child_id,))
        record_event(con, child_id, "unlinked", parent_id, "", f"person:{actor}", now)


def children(con, opp_id):
    return [dict(r) for r in con.execute(
        "SELECT id, title, source, notice_type, link_rule, deadline, status, first_seen FROM opp WHERE parent_id=? "
        "ORDER BY first_seen", (opp_id,))]
