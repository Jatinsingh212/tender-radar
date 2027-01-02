"""Tender opportunity tracker: sources, relevance scoring, storage and change tracking.

Automated, permitted sources only:
  * World Bank procurement notices for India - official public API (search.worldbank.org)
  * GeM public bid listing (bidplus.gem.gov.in/all-bids), keyword search - no login, no CAPTCHA
  * manual entries (for portals behind CAPTCHA / login, checked by a person)
Coverage panel lists every portal and how it is covered (api / alerts / manual).
"""
import functools
import hashlib
import html
import json
import os
import re
import sqlite3
import sys
import threading
import time
import tomllib
import urllib.parse
from contextlib import closing
from datetime import date, datetime, timedelta
from html.parser import HTMLParser

import requests
import urllib3

from docfetch import valid_doc_value  # module level: an import problem must fail loudly, never blank documents
from outcomes import (FAILURE_OUTCOMES, PORTAL_GROUPS, OutcomeError, ParseFailure, Partial,  # noqa: F401
                      aggregate_outcome, classify_exception, describe_exception, failure_of, health_view,
                      http_failure, http_outcome, next_health, ran_for, require_module, run_ran, run_result,
                      is_passing, step_role)
import outcomes  # is_maintenance, response_note (CPPP maintenance, 2026-12-05)
from rotation import rotate_slice  # noqa: F401  (plan Phase 2 item 6)
from captcha_image import answer_problem  # plan Phase 4 item 7
import lifecycle  # plan Phase 5
from lifecycle import today_ist
import docversions  # plan Phase 7
import identity  # plan Phase 8
import practice  # the six practice areas (owner, 2026-12-28)
import relevance_v2  # plan Phase 9
import dates  # plan Phase 3 item 3

HERE = os.path.dirname(os.path.abspath(__file__))


SERVERLESS_DB = "/tmp/tenders.db"
# Where the serverless working copy came from (plan Phase 1, D6; SYNC-2). app.py never uploads a "seed-after-error"
# copy, and uploads an "absent" copy only when TENDER_BLOB_INIT=1. Values:
#   "blob"             downloaded from the private Blob store (normal)
#   "absent"           the store answered 404 twice: started from seed.db (first-ever start)
#   "seed-after-error" the download failed: started from seed.db, so this copy must not overwrite the store
DB_ORIGIN = ""


def set_db_origin(origin):
    """Record the working copy's origin (also in a sidecar file, so a restarted process on the same instance knows)."""
    global DB_ORIGIN
    DB_ORIGIN = origin
    try:
        with open(SERVERLESS_DB + ".origin", "w", encoding="utf-8") as f:
            f.write(origin)
    except OSError:
        pass


_COLD_START = threading.Lock()  # concurrent first requests on one instance restore the working copy once (SYNC-17)


def get_db_path():
    """Returns writable SQLite path: TENDER_DB if set (e.g. a persistent volume), else local / serverless default."""
    global DB_ORIGIN
    if os.environ.get("TENDER_DB"):
        return os.environ["TENDER_DB"]
    if os.environ.get("VERCEL") or os.environ.get("AWS_LAMBDA_FUNCTION_NAME"):
        tmp_db = SERVERLESS_DB
        if not os.path.exists(tmp_db):
            with _COLD_START:
                if not os.path.exists(tmp_db):  # another thread may have restored it while this one waited
                    _restore_serverless_copy(tmp_db)
        elif not DB_ORIGIN:
            try:
                with open(tmp_db + ".origin", encoding="utf-8") as f:
                    DB_ORIGIN = f.read().strip() or "seed-after-error"
            except OSError:  # unknown origin: treat it as unsafe; the first change re-downloads
                DB_ORIGIN = "seed-after-error"
        return tmp_db
    local_db = os.path.join(HERE, "tenders.db")
    seed = os.path.join(HERE, "seed.db")
    if not os.path.exists(local_db) and os.path.exists(seed):  # fresh install: start from the public snapshot
        import shutil
        try:
            shutil.copy2(seed, local_db)
        except Exception:
            pass
    return local_db


def _restore_serverless_copy(tmp_db):
    """Cold start: the saved copy from the private Blob store, else the public seed snapshot (make_seed.py)."""
    origin = "absent"
    try:
        import cloudsync
        if cloudsync.ENABLED:
            found = cloudsync.download(tmp_db)
            if not found:  # a 404 must repeat before the store counts as empty
                time.sleep(1)
                found = cloudsync.download(tmp_db)
            origin = "blob" if found else "absent"
    except Exception:
        origin = "seed-after-error"
    orig_db = os.path.join(HERE, "seed.db")
    if origin != "blob" and os.path.exists(orig_db):
        import shutil
        try:
            shutil.copy2(orig_db, tmp_db)
        except Exception:
            pass
    set_db_origin(origin)


DB = get_db_path()
CONFIG = os.path.join(HERE, "config.toml")
UA = {"User-Agent": "tender-dashboard/1.0 (opportunity tracking)"}

for var in ("CURL_CA_BUNDLE", "REQUESTS_CA_BUNDLE"):  # ignore stale CA-bundle settings
    if os.environ.get(var) and not os.path.exists(os.environ[var]):
        del os.environ[var]


def load_config():
    try:
        with open(CONFIG, "rb") as f:
            return tomllib.load(f)
    except OSError:
        return {}


_SCORER = {}


def scorer_version():
    """[relevance] scorer: "v3" (practice.py: only the six areas the team works in, the default since the owner's
    instruction of 2026-12-28), "v2" (the reviewed rules of 2026-12-05: any consulting work) or "v1" (the old rules,
    which passed furniture, gloves and lab supplies). Set one of the last two to roll back. All three are always
    computed: score_v2 holds v2, score_detail holds "v1" and "v3"; this only says which one is `relevance`."""
    try:
        key = (CONFIG, os.path.getmtime(CONFIG))
    except OSError:
        key = (CONFIG, None)
    if key not in _SCORER:
        v = str((load_config().get("relevance", {}) or {}).get("scorer", "v3")).strip().lower()
        _SCORER.clear()
        _SCORER[key] = v if v in ("v1", "v2", "v3") else "v3"
    return _SCORER[key]


def score_both(title, scope, authority, kind, docs, source):
    """(relevance, themes, score_v2, score_detail JSON, ptype). relevance and themes follow scorer_version(); with
    "v1" they are exactly the old rules' numbers."""
    rel, themes = score(scored_text(title, scope, authority), kind or "")
    rel = _rfp_boost(rel, docs or "")
    v2, v2_themes, bd = relevance_v2.score_v2(title or "", scope or "", authority or "", kind or "", docs or "", source or "")
    det = relevance_v2.detail(v2, bd, kind)
    v3, areas, why = practice.judge(title or "", scope or "", authority or "", kind or "", docs or "", source or "", bd)
    det.update(why, v1=rel)
    rel, themes = {"v3": (v3, areas), "v2": (v2, v2_themes)}.get(scorer_version(), (rel, themes))
    return rel, themes, v2, json.dumps(det), det["ptype"]


# ---------------------------------------------------------------- portal registry (coverage panel)
CENTRAL = [
    ("CPPP / eProcure (Central Public Procurement Portal)", "https://eprocure.gov.in/cppp/", "api", "keyword search automated via captcha solver (mode=cppp) + document scan; manual portal check as backup"),
    ("GeM (Government e-Marketplace)", "https://bidplus.gem.gov.in/all-bids", "api", "public bid listing, searched automatically by the keywords in config.toml (no login / CAPTCHA)"),
    ("NITI Aayog", "https://www.niti.gov.in/", "api", "call-for-tenders table scraped automatically (title/dates/doc PDFs)"),
    ("DGFT", "https://www.dgft.gov.in/", "api", "tender table scraped automatically with document PDFs"),
    ("BIS (Bureau of Indian Standards)", "https://www.bis.gov.in/", "api", "tender table with NIT/EOI/GeM PDFs scraped automatically"),
    ("Invest India", "https://www.investindia.gov.in/", "api", "RFP page scraped automatically (consultancy RFP PDFs)"),
    ("QCI (Quality Council of India)", "https://qcin.org/", "api", "tenders/EOIs scraped automatically with RFP PDFs (server-rendered listing)"),
    ("NSIC", "https://www.nsic.co.in/", "api", "current tenders + RFP docs scraped automatically"),
    ("SIDBI", "https://www.sidbi.in/", "api", "tender listing scraped automatically (downloads need portal registration)"),
    ("NABARD", "https://www.nabard.org/", "api", "tenders scraped automatically with NIT/bid PDFs"),
    ("EXIM Bank", "https://www.eximbankindia.in/", "api", "tender nodes + RFP/GeM PDFs scraped automatically"),
    ("ECGC", "https://www.ecgc.in/", "api", "ATC/EOI/GeM PDFs scraped automatically"),
    ("REC Limited", "https://recindia.nic.in/", "api", "tender list scraped automatically (documents open through portal JS)"),
    ("Ministry of Commerce & Industry / DPIIT", "https://www.dpiit.gov.in/tenders", "api", "WordPress CMS tender API scraped automatically (title/dates/PDFs)"),
    ("Ministry of MSME", "https://msme.gov.in/", "manual", "proven 2026-10: tenders_post CPT empty via CMS API (publishes via CPPP/GeM, already covered); Akamai wall bypassed via curl_cffi"),
    ("Department of Economic Affairs", "https://dea.gov.in/", "api", "offerings scraped automatically with GeM-bid PDFs"),
    ("Ministry of Finance / NIFM", "https://finmin.nic.in/", "manual", "no active tender records on site"),
    ("NIFTEM", "https://niftem.ac.in/tenders", "api", "tender table scraped automatically (title/dates + doc PDFs)"),
    ("National Productivity Council (NPC)", "https://www.npcindia.gov.in/", "api", "NIQ/RfQ PDFs scraped automatically"),
    ("KVIC", "https://www.kvic.gov.in/", "api", "dated tender PDFs scraped automatically"),
    ("Coir Board", "https://coirboard.gov.in/", "manual", "IPv4 filtered from our network (timeouts on 80+443, no IPv6); retry off-network"),
    ("Tea Board", "https://teaboard.gov.in/", "api", "GeM-bidding and tender PDFs scraped automatically"),
    ("Coffee Board", "https://coffeeboard.gov.in/Tenders.aspx", "api", "tender table scraped automatically (date + description rows)"),
    ("Spices Board", "https://indianspices.com/", "manual", "host filtered from our network (timeouts, no IPv6); retry off-network"),
    ("Rubber Board", "https://rubberboard.gov.in/", "manual", "live site verified: no tender section in nav"),
    ("Tobacco Board", "https://tobaccoboard.in/", "manual", "new domain live but no tender section"),
    ("APEDA", "https://apeda.gov.in/", "api", "ToR/PMU/disposal PDFs scraped automatically"),
    ("MPEDA", "https://mpeda.gov.in/", "api", "tender PDFs scraped automatically (auctions/notices)"),
    ("FIEO", "https://www.fieo.org/", "manual", "Cloudflare managed-challenge blocks all clients incl. curl_cffi; needs real-browser cookie session"),
    ("EEPC India", "https://www.eepcindia.org/", "api", "international tender JSON feed (1.4k cross-border opportunities with bid deadlines)"),
    ("Gems & Jewellery EPC", "https://gjepc.org/", "api", "tender list scraped automatically (PDFs need portal form)"),
    ("Pharmexcil", "https://pharmexcil.com/", "api", "RFP shelf scraped automatically (CPhI/Africa/India RFPs)"),
    ("Chemexcil", "https://www.chemexcil.org/", "manual", "domain repurposed as lab-reagent spam site; no tenders"),
    ("CAPEXIL", "https://capexil.org/", "manual", "no tender section (trade notices only)"),
    ("PLEXCONCIL", "https://plexconcil.org/", "api", "tender table with RFP PDFs scraped automatically"),
    ("DPIIT Startup India", "https://www.startupindia.gov.in/", "manual", "notice board holds guidance docs only; backend APIs unreachable"),
    ("Make in India Cell", "https://www.makeinindia.com/", "manual", "no tender/opportunity listings (pages render empty)"),
    ("O/o DC-MSME", "https://dcmsme.gov.in/", "api", "Tender.aspx table scraped automatically with tender PDFs"),
    ("National Institute of Design (NID)", "https://www.nid.edu/", "api", "NIQ/Corrigendum PDFs scraped automatically"),
    ("NIRD&PR", "http://nirdpr.org.in/", "api", "NIQ/e-tender/EOI PDFs scraped automatically"),
    ("IIFT", "https://iift.ac.in/", "api", "tender PDFs scraped automatically (JS listing)"),
    ("NTPC", "https://ntpc.co.in/", "api", "e-tender NIT search scraped automatically with document scan"),
    ("PGCIL / Power Grid", "https://www.powergrid.in/", "api", "e-tender listing scraped automatically (NIT files need login)"),
    ("BHEL", "https://www.bhel.com/", "api", "tender listing scraped automatically with NIT document scan"),
    ("GAIL", "https://gailonline.com/", "manual", "vendor-login bidding portals only; tenders via CPPP"),
    ("ONGC", "https://tenders.ongc.co.in/", "api", "news-ticker EOI/procurement PDFs scraped automatically"),
    ("Oil India", "https://www.oil-india.com/", "api", "National/Global/Limited/GeM lists scraped with document scan"),
    ("SAIL", "https://sailtenders.co.in/", "api", "public JSON tender lists (issued today + closing soon) with deadlines"),
    ("HAL", "https://hal-india.co.in/", "manual", "site forces login_up.php bot wall"),
    ("BEL", "https://bel-india.in/", "api", "NIC-GeP e-tender worker (captcha solver) covers BEL tenders"),
    ("IOCL", "https://iocl.com/", "api", "NIC-GeP e-tender worker (captcha solver) covers IOCL tenders"),
    ("HPCL", "https://hindustanpetroleum.com/", "api", "procurement advertisement page scraped automatically (tender/EOI PDFs)"),
    ("BPCL", "https://bharatpetroleum.in/", "api", "tender grid scraped automatically (title/ref/dept/dates; detail docs need session)"),
    ("Industrial development corporations / investment promotion agencies (state)", "https://eprocure.gov.in/cppp/", "manual", "state agencies; often on state e-proc portals"),
    ("DFCCIL", "https://dfccil.com/", "api", "EOI + Active Tender tables scraped automatically with EOI/RFP PDFs"),
    ("Cochin Shipyard", "https://cochinshipyard.in/", "api", "tender table scraped automatically with per-tender PDFs"),
    ("SRTEPC", "https://www.srtepc.in/Tenders", "api", "RFP document anchors scraped automatically"),
]
MULTILATERAL = [
    ("World Bank - India procurement notices", "https://projects.worldbank.org/en/projects-operations/procurement?srce=both&countryshortname_exact=India", "api", "official API, automated"),
    ("ADB - consulting/tender notices (CSRN)", "https://www.adb.org/projects/tenders", "api", "best-effort automated feed each refresh (anti-bot may block)"),
    ("AIIB (Asian Infrastructure Investment Bank)", "https://www.aiib.org/", "api", "project procurement notices/plans scraped automatically (EOI, SPN, tender invitations with PDFs)"),
    ("UNDP India procurement notices", "https://procurement-notices.undp.org/", "api", "India notices scraped automatically with deadlines (RFP/IC/ITB)"),
    ("UNIDO", "https://www.unido.org/get-involved/procurement/procurement-opportunities", "api", "procurement opportunities table scraped automatically (title/country/deadline)"),
    ("ITC (International Trade Centre)", "https://www.intracen.org/about-us/procurement", "api", "UNGM notice links scraped automatically with submission dates"),
    ("GIZ India", "https://www.giz.de/en/worldwide/368.html", "api", "India tender packs (RFP zips) scraped automatically"),
    ("JICA India", "https://www.jica.go.jp/", "manual", "only jobs + fraud-warning notices; no procurement listings"),
    ("DFID/FCDO India", "https://www.gov.uk/world/india", "manual", "no India tender listings on gov.uk"),
    ("USAID India", "https://www.usaid.gov/india", "manual", "site reduced to stub (agency wound down); no listings"),
]
STATES = [
    ("Andhra Pradesh", "https://tender.apeprocurement.gov.in/"), ("Arunachal Pradesh", "https://arunachaltenders.gov.in/"),
    ("Assam", "https://assamtenders.gov.in/"), ("Bihar", "https://eproc2.bihar.gov.in/"),
    ("Chhattisgarh", "https://eproc.cgstate.gov.in/"), ("Goa", "https://eprocure.goa.gov.in/"),
    ("Gujarat", "https://tender.nprocure.com/"), ("Haryana", "https://etenders.hry.nic.in/"),
    ("Himachal Pradesh", "https://hptenders.gov.in/"), ("Jharkhand", "https://jharkhandtenders.gov.in/"),
    ("Karnataka", "https://kppp.karnataka.gov.in/"), ("Kerala", "https://etenders.kerala.gov.in/"),
    ("Madhya Pradesh", "https://mptenders.gov.in/"), ("Maharashtra", "https://mahatenders.gov.in/"),
    ("Manipur", "https://manipurtenders.gov.in/"), ("Meghalaya", "https://meghalayatenders.gov.in/"),
    ("Mizoram", "https://mizoramtenders.gov.in/"), ("Nagaland", "https://nagalandtenders.gov.in/"),
    ("Odisha", "https://tendersodisha.gov.in/"), ("Punjab", "https://eproc.punjab.gov.in/"),
    ("Rajasthan", "https://eproc.rajasthan.gov.in/"), ("Sikkim", "https://sikkimtender.gov.in/"),
    ("Tamil Nadu", "https://tntenders.gov.in/"), ("Telangana", "https://tender.telangana.gov.in/"),
    ("Tripura", "https://tripuratenders.gov.in/"), ("Uttar Pradesh", "https://etender.up.nic.in/"),
    ("Uttarakhand", "https://uktenders.gov.in/"), ("West Bengal", "https://wbtenders.gov.in/"),
]
UTS = [
    ("Andaman and Nicobar Islands", "https://eprocure.andaman.gov.in/"), ("Chandigarh", "https://etenders.chd.nic.in/"),
    ("Dadra and Nagar Haveli and Daman and Diu", "https://ddtenders.gov.in/"), ("Delhi", "https://govtprocurement.delhi.gov.in/"),
    ("Jammu and Kashmir", "https://jktenders.gov.in/"), ("Ladakh", "https://tenders.ladakh.gov.in/"),
    ("Lakshadweep", "https://lakshadweep.gov.in/"), ("Puducherry", "https://pudutenders.gov.in/"),
]
REGIONS = [s for s, _ in STATES] + [u for u, _ in UTS]


# NIC GeP portals with an automated Playwright + solver worker (see config.toml [stategep]).
AUTO_GEP = {"Tamil Nadu", "Madhya Pradesh", "Odisha", "Maharashtra", "Uttar Pradesh", "Bihar",
            "Kerala", "Rajasthan", "West Bengal", "Assam",
            "Haryana", "Punjab", "Himachal Pradesh", "Uttarakhand", "Goa", "Jammu and Kashmir",
            "Delhi", "Jharkhand", "Manipur", "Meghalaya", "Tripura", "Sikkim",
            "Mizoram", "Nagaland", "Arunachal Pradesh"}


CAPTCHA_PAUSED_NOTE = ("Automated search paused: this portal needs a CAPTCHA, and automated solving is switched off "
                       "in config.toml ([captcha] automation). Check it by hand.")


def portals(cfg=None):
    """Coverage panel rows. CAPTCHA portals (CPPP and every NIC-GeP worker portal) show as manual checks while CAPTCHA
    automation is off, so the panel never claims they are fetched automatically (GAP1-1, CPPP-4, STATEGEP-13)."""
    rows = _portal_rows()
    if not captcha_automation(load_config() if cfg is None else cfg):
        for r in rows:
            if r["access"] == "api" and (r["name"].startswith("CPPP") or "nic-gep" in r["note"].lower()):
                r["access"], r["note"] = "manual", CAPTCHA_PAUSED_NOTE
    return rows


def _portal_rows():
    rows = [{"group": "Central / national", "name": n, "url": u, "access": a, "note": t} for n, u, a, t in CENTRAL]
    rows += [{"group": "Multilateral", "name": n, "url": u, "access": a, "note": t} for n, u, a, t in MULTILATERAL]
    for s, u in STATES:
        if s in AUTO_GEP:
            rows.append({"group": "State", "name": f"{s} e-procurement", "region": s, "url": u, "access": "api",
                         "note": "automated NIC-GeP worker (serverless plain-HTTP + browser fallback); NIC currently serves blank captchas to our networks, auto-resumes when clean"})
        else:
            rows.append({"group": "State", "name": f"{s} e-procurement", "region": s, "url": u, "access": "manual",
                         "note": "NIC-GeP host unreachable/IP-blocked from our network (blank captchas); worker ready in [stategep], auto-resumes off-network"})
    for s, u in UTS:
        auto = s in ("Delhi", "Jammu and Kashmir", "Chandigarh", "Dadra and Nagar Haveli and Daman and Diu",
                     "Ladakh", "Puducherry")  # NIC-GeP worker covers these (see config.toml [stategep])
        rows.append({"group": "Union Territory", "name": f"{s} e-procurement", "region": s, "url": u,
                     "access": "api" if auto else "manual",
                     "note": "automated NIC-GeP worker (Playwright + captcha solver, docs scanned server-side)"
                     if auto else "NIC-GeP host unreachable/IP-blocked from our network; worker ready in [stategep]"})
    return rows


# ---------------------------------------------------------------- relevance
THEMES = {
    "Studies & research": ["study", "studies", "research", "baseline survey", "socio-economic survey", "household survey", "needs assessment", "diagnostic", "baseline", "feasibility", "dpr", "detailed project report", "sector analysis", "market assessment"],
    "Investment promotion": ["investment promotion", "investor", "investment facilitation", "fdi", "investment summit", "investment policy", "investment attraction"],
    "Exports & trade": ["export", "trade facilitation", "foreign trade", "market access", "trade policy", "dgft", "export promotion"],
    "Industrial development & manufacturing": ["industrial development", "industrial policy", "manufacturing", "industrial park", "industrial corridor", "sez", "industrial estate", "make in india"],
    "MSME & clusters": ["msme", "cluster development", "industrial cluster", "msme cluster", "cluster-based", "enterprise development", "entrepreneurship", "sme", "micro small", "udyam"],
    "Value chains": ["value chain", "supply chain", "agri value chain", "commodity value chain", "commodity board"],
    "Logistics": ["logistics", "warehousing", "multimodal", "freight", "transport planning", "gati shakti"],
    "Standards & quality infrastructure": ["standardisation", "standardization", "standards development", "national standards", "technical regulation", "technical regulations", "quality infrastructure", "accreditation", "conformity assessment", "quality control order", "metrology", "zed certification"],
    "PMU & programme management": ["pmu", "project management unit", "programme management", "program management", "project monitoring unit", "pmc", "technical support unit", "tsu", "state support unit"],
    "Programme evaluation": ["evaluation", "impact assessment", "third party monitoring", "mid-term review", "end-line", "endline", "monitoring and evaluation", "m&e"],
}
CONSULTING = ["consultant", "consultancy", "consulting", "expression of interest", "eoi", "request for proposal", "rfp", "advisory",
              "technical assistance", "knowledge partner", "agency for", "hiring of", "selection of", "engagement of",
              "empanelment", "expert", "firm", "transaction advisor", "capacity building", "policy"]
NEGATIVE = ["construction of", "construction", "civil work", "civil works", "repair", "renovation", "maintenance of", "supply of", "supply and installation",
            "procurement of goods", "annual maintenance", "amc", "road work", "building work", "electrical work", "plumbing", "catering",
            "housekeeping", "security services", "manpower", "custom house agent", "water tanker", "hiring of vehicle", "vehicle hiring",
            "soil investigation", "provn of", "printing", "books", "taxi", "cab", "calibration services", "hardware", "sanitation",
            "waste collection", "garbage", "horticulture", "gardening", "drainage work", "pipeline work"]


# Consultancy / advisory assignments of the kind awarded to the Big 4 in India (Deloitte, EY, KPMG, PwC): top priority.
STRONG_CONSULTING = ["consultancy", "consultant", "consultants", "consulting", "advisory", "advisor", "advisors", "transaction advisor",
                     "knowledge partner", "management consultant", "project management consultancy", "programme management consultant",
                     "pmc", "pmu", "technical assistance", "due diligence", "deloitte", "kpmg", "pwc", "pricewaterhousecoopers",
                     "ernst & young", "ernst and young"]
CONSULTANCY_THEME = "Consultancy"


@functools.lru_cache(maxsize=None)
def _any_word(words):
    return re.compile(r"\b(?:" + "|".join(re.escape(k) for k in words) + r")\b")


def _has(t, words):
    """Whether any of the words occurs in t with word boundaries. One compiled alternation per list gives the same
    answer as testing each word (the engine tries every alternative at every position) at a fraction of the cost:
    plan Phase 11 item 6 (REL-12, SYNC-16)."""
    words = tuple(words)
    return bool(words) and _any_word(words).search(t) is not None


def score(text, group=""):
    """Relevance 0-100. Big-4-type consultancy/advisory work scores highest (+45, tagged with the "Consultancy" theme);
    each matching sector theme adds 25; other RFP/EOI wording a little; goods, works and services are penalised."""
    t = " " + re.sub(r"\s+", " ", (text or "").lower()) + " "
    sector = [th for th, kws in THEMES.items() if _has(t, kws)]
    strong = _has(t, STRONG_CONSULTING)
    s = 25 * len(sector)
    # consultancy (Big-4-type advisory work) is the highest priority: +55 outranks
    # two sector themes on its own, and combines to 80-100 with any theme
    s += 55 if strong else 15 if _has(t, CONSULTING) else 0
    s += 15 if group == "CS" else 0
    s -= 30 if _has(t, NEGATIVE) else 0
    return max(0, min(100, s)), ([CONSULTANCY_THEME] if strong else []) + sector


CITY_HINTS = {
    "kolkata": "West Bengal", "mumbai": "Maharashtra", "pune": "Maharashtra", "nagpur": "Maharashtra",
    "navi mumbai": "Maharashtra", "nashik": "Maharashtra", "chennai": "Tamil Nadu", "coimbatore": "Tamil Nadu",
    "madurai": "Tamil Nadu", "bengaluru": "Karnataka", "bangalore": "Karnataka", "mysuru": "Karnataka",
    "mysore": "Karnataka", "hyderabad": "Telangana", "ahmedabad": "Gujarat", "gandhinagar": "Gujarat",
    "surat": "Gujarat", "vadodara": "Gujarat", "lucknow": "Uttar Pradesh", "noida": "Uttar Pradesh",
    "kanpur": "Uttar Pradesh", "varanasi": "Uttar Pradesh", "agra": "Uttar Pradesh", "prayagraj": "Uttar Pradesh",
    "bhubaneswar": "Odisha", "guwahati": "Assam", "dispur": "Assam", "shimla": "Himachal Pradesh",
    "dehradun": "Uttarakhand", "srinagar": "Jammu and Kashmir", "jammu": "Jammu and Kashmir",
    "thiruvananthapuram": "Kerala", "kochi": "Kerala", "cochin": "Kerala", "patna": "Bihar",
    "ranchi": "Jharkhand", "raipur": "Chhattisgarh", "bhopal": "Madhya Pradesh", "indore": "Madhya Pradesh",
    "jaipur": "Rajasthan", "jodhpur": "Rajasthan", "udaipur": "Rajasthan", "ludhiana": "Punjab",
    "amritsar": "Punjab", "chandigarh": "Chandigarh", "new delhi": "Delhi", "delhi": "Delhi",
    "gurugram": "Haryana", "gurgaon": "Haryana", "faridabad": "Haryana", "shillong": "Meghalaya",
    "imphal": "Manipur", "agartala": "Tripura", "aizawl": "Mizoram", "kohima": "Nagaland",
    "itanagar": "Arunachal Pradesh", "gangtok": "Sikkim", "panaji": "Goa", "goa": "Goa",
    "visakhapatnam": "Andhra Pradesh", "vijayawada": "Andhra Pradesh", "amaravati": "Andhra Pradesh",
    "port blair": "Andaman and Nicobar Islands", "leh": "Ladakh", "kavaratti": "Lakshadweep",
    "puducherry": "Puducherry", "pondicherry": "Puducherry", "daman": "Dadra and Nagar Haveli and Daman and Diu",
    "silvassa": "Dadra and Nagar Haveli and Daman and Diu"
}


_REGION_PATTERNS = [(re.compile(rf"\b{re.escape(r.lower())}\b"), r) for r in REGIONS] + \
                   [(re.compile(rf"\b{re.escape(c)}\b"), s) for c, s in CITY_HINTS.items()]


def detect_region(*texts):
    """First state/UT (or known city) mentioned, whole words only ("Goalpara" is not Goa)."""
    for text in texts:
        t = (text or "").lower()
        hits = [(m.start(), r) for pat, r in _REGION_PATTERNS for m in [pat.search(t)] if m]
        if hits:
            return min(hits)[1]
    return ""


# A state's own portal names the state, also when the title and the authority do not
_SHORT_STATE = {"TN": "Tamil Nadu", "MP": "Madhya Pradesh", "MH": "Maharashtra", "UP": "Uttar Pradesh",
                "WB": "West Bengal", "HP": "Himachal Pradesh", "JK": "Jammu and Kashmir", "Arunachal": "Arunachal Pradesh",
                "DNHDD": "Dadra and Nagar Haveli and Daman and Diu"}


def state_of(row):
    """The state/UT for the page's State filter, worked out on reading: the stored location (a city counts for its
    state), else the state portal the tender came from. Empty when neither names one ("India", an overseas place)."""
    loc, source = row.get("location") or "", row.get("source") or ""
    if loc in REGIONS:
        return loc
    found = detect_region(loc)
    if found or not source.endswith(" GeP"):
        return found
    name = source[:-4]
    name = _SHORT_STATE.get(name, name)
    return name if name in REGIONS else ""


# ---------------------------------------------------------------- storage
FIELDS = ["source", "title", "authority", "reference", "scope", "location", "published", "deadline", "prebid",
          "value", "emd", "eligibility", "jv", "link", "docs", "kind", "status",
          "deadline_at", "deadline_source", "deadline_reason",  # plan Phase 5 item 3 (migration 3)
          "matched_kw"]  # the GeM search keyword that found the row (plan Phase 9 item 5, migration 6)
ALWAYS_SET = {"deadline_reason", "deadline_at"}  # recomputed on every write; other fields keep their stored value when empty
KEEP_FIRST = {"matched_kw"}  # the stored value wins: the first GeM search that found the row (keyword yield)
EDITABLE = ("deadline", "prebid", "value", "emd", "eligibility", "jv", "status", "title", "authority", "link")
STATUSES = ("open", "closed", "awarded", "cancelled", "stale")
TRACKED = ["title", "deadline", "prebid", "status", "value", "emd", "eligibility", "jv", "docs"]


def _premigration_backup(path):
    """The backup migrations.migrate() runs inside the write lock before migrating a file that holds data.

    PC (and any TENDER_DB path): a copy in db_backups/ next to the database, and no migration if it cannot be written:
    the PC's tenders.db holds rows that exist nowhere else. Serverless: none here. The working copy came from the
    private Blob store, which keeps the pre-migration file until the first save, and the first save of each day writes
    a dated backup there (cloudsync.backup_daily); the migrations are additive, so older code still reads the file."""
    if os.path.abspath(path) == os.path.abspath(SERVERLESS_DB):
        return None
    import migrations
    return lambda old_version: migrations.premigration_backup(path, old_version)


def db():
    """A connection to the database, with the schema brought up to date (migrations.py; plan Phase 2 item 0)."""
    import migrations
    path = get_db_path()
    con = sqlite3.connect(path, timeout=15)
    con.row_factory = sqlite3.Row
    try:
        migrations.ensure(con, backup=_premigration_backup(path))
    except BaseException:
        con.close()
        raise
    return con


# Flags: identity.text_flags() (title words, recomputed on every write) plus the sticky events in opp.event_flags
# (plan Phase 8; the substring FLAG_WORDS rule they replace is frozen in migrations._M5_FLAG_WORDS).


_KEYWORD_SCOPE = re.compile(r"^\s*Matched keyword:[^|]*\|?\s*", re.I)


def scored_text(title, scope, authority):
    """The text relevance, themes and flags are read from: title, scope and authority. A scope that starts with
    "Matched keyword: <kw>" (CPPP rows stored before Phase 3) names the search, not the tender, and is left out:
    'consultancy' or 'PMU' gave works and goods tenders 55-80 points (CPPP-3, REL-7)."""
    return " ".join(str(x or "") for x in (title, _KEYWORD_SCOPE.sub("", str(scope or "")), authority))


def upsert(con, item, now=None):
    now = now or time.time()
    # Optional keys a fetcher sets when its id formula changed (SRC-23); never stored on the row. legacy_id is an old
    # id (or a list of them) to look for when item["id"] is not found; legacy_ref is a portal reference to match
    # when the old formula cannot be rebuilt. A matched row is updated in place and keeps its existing id.
    legacy_ids = item.get("legacy_id") or ()
    if isinstance(legacy_ids, str):
        legacy_ids = (legacy_ids,)
    legacy_ref = item.get("legacy_ref") or ""
    item = {k: (item.get(k) or "") for k in FIELDS} | {"id": item["id"]}
    if item["link"] and not re.match(r"(?i)https?://", item["link"]):
        item["link"] = ""  # only web links (no javascript: etc.)
    try:
        _dj = json.loads(item["docs"]) if item["docs"] else {}
        if not isinstance(_dj, dict):
            item["docs"] = ""
        else:
            # documents may only be web links (SEC-5): anything else is dropped here,
            # because /api/doc would otherwise be asked to serve it. Valid values keep their exact stored form.
            bid, rfp = _dj.get("bid") or "", _dj.get("rfp") or ""
            if not (valid_doc_value(bid) and valid_doc_value(rfp)):
                bid = bid if valid_doc_value(bid) else ""
                rfp = rfp if valid_doc_value(rfp) else ""
                item["docs"] = json.dumps({"bid": bid, "rfp": rfp})
            if not bid and not rfp:
                item["docs"] = ""  # no empty {"bid": "", "rfp": ""} rows
    except Exception:
        item["docs"] = ""
    item["kind"] = lifecycle.notice_kind(item["title"], item["reference"], item["kind"])  # sales and notices (5.8)
    old_docs = ""
    old = con.execute("SELECT * FROM opp WHERE id=?", (item["id"],)).fetchone()
    if old is None:
        for lid in legacy_ids:
            if lid and lid != item["id"]:
                old = con.execute("SELECT * FROM opp WHERE id=?", (lid,)).fetchone()
                if old is not None:
                    break
    if old is None and legacy_ref:
        hits = con.execute("SELECT * FROM opp WHERE source=? AND reference=?",
                           (item["source"], legacy_ref)).fetchall()
        if len(hits) == 1:
            old = hits[0]
    if old is not None:
        item["id"] = old["id"]  # ids never change: the row keeps the id it was stored under
        old_docs = old["docs"] or ""
        if item["docs"]:  # a slot the scrape leaves empty keeps its stored document (DOC-2)
            item["docs"] = docversions.merge(old_docs, item["docs"])
    _apply_overrides(con, item, now)
    deadline = item["deadline"] or (old["deadline"] if old is not None else "")
    # An expired tender is stored closed, so it never re-opens (SRC-7, CHG-5). Judged on the deadline in force: a
    # later date set by hand keeps the tender open although the portal still shows the old one, and a row whose
    # date the scrape does not carry no longer flips between open (this write) and closed (the refresh sweep).
    if item["status"] in ("", "open") and deadline and deadline < today_ist() and (
            item["status"] or old is None or old["status"] == "open"):
        item["status"] = "closed"
    if item["deadline"] and not item["deadline_source"]:
        item["deadline_source"] = "listing"
    at = item["deadline_at"] or (old["deadline_at"] if old is not None else "")
    item["deadline_at"] = at if deadline and str(at or "").startswith(deadline) else ""  # a time only for this date
    item["deadline_reason"] = lifecycle.deadline_reason(item["source"] or (old["source"] if old is not None else ""),
                                                        item["kind"] or (old["kind"] if old is not None else ""),
                                                        deadline)
    text = scored_text(item["title"], item["scope"], item["authority"])
    rel, themes = score(text, item.get("kind", ""))
    rel = _rfp_boost(rel, item.get("docs", ""))
    ntype = identity.notice_type(item["title"] or (old["title"] if old is not None else ""))
    text_flags = identity.text_flags(item["title"] or (old["title"] if old is not None else ""), ntype)
    if not item["location"]:
        item["location"] = detect_region(item["title"], item["authority"], item["scope"])
    _m = (lambda k: item[k] or (old[k] if old is not None else "") or "")  # stored values where the scrape is empty
    score_v2, v2_themes, _bd = relevance_v2.score_v2(_m("title"), _m("scope"), _m("authority"), _m("kind"),
                                                     _m("docs"), _m("source"))
    _det = relevance_v2.detail(score_v2, _bd, _m("kind"))
    v3, areas, _why = practice.judge(_m("title"), _m("scope"), _m("authority"), _m("kind"), _m("docs"), _m("source"), _bd)
    _det.update(_why, v1=rel)
    score_detail, ptype = json.dumps(_det), _det["ptype"]
    rel, themes = {"v3": (v3, areas), "v2": (score_v2, v2_themes)}.get(scorer_version(), (rel, themes))
    if old is None:
        con.execute(f"INSERT INTO opp (id,{','.join(FIELDS)},relevance,themes,flags,changes,first_seen,last_seen,last_changed,"
                    f"notice_type,score_v2,score_detail,ptype) VALUES (?,{','.join('?' * len(FIELDS))},?,?,?,?,?,?,?,?,?,?,?)",
                    [item["id"]] + [item[k] for k in FIELDS] + [rel, json.dumps(themes), json.dumps(sorted(text_flags)),
                                                               "[]", now, now, now, ntype, score_v2, score_detail, ptype])
        _record_docs(con, item["id"], "", item["docs"], now)
        return "new"
    if old["manual"]:
        con.execute("UPDATE opp SET last_seen=? WHERE id=?", (now, item["id"]))
        return "unchanged"
    changes = json.loads(old["changes"] or "[]")
    events = set(json.loads(old["event_flags"] or "[]"))  # sticky: a deadline moved, a re-issue, a cancellation
    diff = [(k, old[k], item[k]) for k in TRACKED if item[k] and str(old[k] or "") != str(item[k])]
    for k, a, b in diff:
        kind = ""
        if k == "deadline" and a and b:
            kind = "extension" if b > a else "reduced" if b < a else ""  # an earlier date was unflagged (CHG-19)
            if kind:
                identity.record_event(con, item["id"], "extended" if kind == "extension" else "reduced", a, b,
                                      "scrape", now)
        if k == "eligibility":
            kind = "eligibility_change"
        elif k == "jv":
            kind = "jv_change"
        elif k == "docs":
            kind = "documents"
        if k == "docs":
            # docs arriving is routine (every refresh scans for them): keep it in history, with the real URLs per
            # slot (CHG-12), but don't raise the "changed" alert box or badge over it
            changes += _doc_change_entries(a, b, now)
            continue
        changes.append({"at": now, "field": k, "from": a, "to": b, "kind": kind})
        if kind:
            events.add(kind)
    if item["status"] == "cancelled" and old["status"] != "cancelled":
        events.add("cancelled")
        identity.record_event(con, item["id"], "cancelled", old["status"], "cancelled", "scrape", now)
    flags = identity.merge_flags(text_flags, events)
    con.execute(f"UPDATE opp SET {','.join(f'{k}=?' for k in FIELDS)}, relevance=?, themes=?, flags=?, changes=?, last_seen=?, "
                "notice_type=?, event_flags=?, score_v2=?, score_detail=?, ptype=?" + (", last_changed=?" if diff else "")
                + " WHERE id=?",
                [item[k] if k in ALWAYS_SET else (old[k] or item[k]) if k in KEEP_FIRST else (item[k] or old[k])
                 for k in FIELDS]
                + [rel, json.dumps(themes), json.dumps(flags), json.dumps(changes[-20:]), now, ntype,
                   json.dumps(sorted(events)), score_v2, score_detail, ptype]
                + ([now] if diff else []) + [item["id"]])
    if any(k == "deadline" for k, _, _ in diff):
        con.execute("UPDATE opp SET alerted_deadline=0 WHERE id=?", (item["id"],))  # new date -> new reminders
    if any(k == "docs" for k, _, _ in diff):
        _record_docs(con, item["id"], old_docs, item["docs"], now)
    return "updated" if diff else "unchanged"


def _doc_change_entries(before, after, now):
    """History entries for a documents change, one per slot, with the URLs (CHG-12)."""
    return [{"at": now, "field": "docs", "role": role, "from": a, "to": b, "kind": "documents"}
            for role, a, b in docversions.slot_changes(before, after)]


def _record_docs(con, opp_id, before, after, now):
    try:
        for role, a, b in docversions.record(con, opp_id, before, after, now):
            if a and b:
                identity.record_event(con, opp_id, "docs_replaced", a, b, role, now)
    except sqlite3.OperationalError:
        pass  # a database before migration 4


def set_docs(con, opp_id, before, after, now=None):
    """Write a tender's docs JSON outside upsert (the GeM document passes) with its doc rows and history entries,
    so these writes no longer bypass the change history (CHG-12). The caller commits."""
    now = now or time.time()
    row = con.execute("SELECT changes FROM opp WHERE id=?", (opp_id,)).fetchone()
    changes = json.loads((row[0] if row else "") or "[]") + _doc_change_entries(before, after, now)
    con.execute("UPDATE opp SET docs=?, changes=? WHERE id=?", (after, json.dumps(changes[-20:]), opp_id))
    _record_docs(con, opp_id, before, after, now)


def _audit(con, opp_id, field, old, new, reason, actor, kind, now=None):
    """Append one row to opp_audit (append-only: rows are never changed or deleted)."""
    con.execute("INSERT INTO opp_audit (at, id, field, old, new, reason, actor, kind) VALUES (?,?,?,?,?,?,?,?)",
                (now or time.time(), opp_id, field, str(old or ""), str(new or ""), str(reason or "")[:300],
                 str(actor or "")[:60], kind))


def _apply_overrides(con, item, now):
    """A value a person set (opp_override) wins over the scraped one until it is cleared. The scraped value is still
    recorded: in opp_override.scraped, and in opp_audit when it changes (plan Phase 5 item 7, CHG-16)."""
    try:
        rows = con.execute("SELECT field, value, scraped FROM opp_override WHERE id=?", (item["id"],)).fetchall()
    except sqlite3.OperationalError:
        return  # a database before migration 3
    for r in rows:
        f = r["field"]
        if f not in item:
            continue
        scraped = item[f]
        if scraped and scraped != (r["scraped"] or ""):
            con.execute("UPDATE opp_override SET scraped=? WHERE id=? AND field=?", (scraped, item["id"], f))
            _audit(con, item["id"], f, r["scraped"], scraped, "", "portal", "scraped", now)
        item[f] = r["value"]
        if f == "deadline":
            item["deadline_source"], item["deadline_at"] = "manual", ""


def set_override(con, opp_id, changes, reason, actor="manager", now=None):
    """Set (value) or clear (None) manual values for one tender, in one transaction with their audit rows.

    changes: {field: value or None}, fields from EDITABLE. Returns the fields changed. Raises ValueError for an
    unknown tender, field or value; nothing is written then. The caller commits."""
    now = now or time.time()
    row = con.execute("SELECT * FROM opp WHERE id=?", (opp_id,)).fetchone()
    if row is None:
        raise ValueError("no such tender")
    if not isinstance(changes, dict) or not changes:
        raise ValueError("nothing to change")
    done = []
    for f, value in changes.items():
        if f not in EDITABLE:
            raise ValueError(f"{f} cannot be edited")
        cur = con.execute("SELECT value, scraped FROM opp_override WHERE id=? AND field=?", (opp_id, f)).fetchone()
        if value is None:  # clear: the scraped value comes back
            if cur is None:
                continue
            back = cur["scraped"] or ""
            con.execute("DELETE FROM opp_override WHERE id=? AND field=?", (opp_id, f))
            con.execute(f'UPDATE opp SET "{f}"=? WHERE id=?', (back, opp_id))
            _audit(con, opp_id, f, cur["value"], back, reason, actor, "manual_clear", now)
        else:
            value = str(value).strip()[:4000]
            if f in ("deadline", "prebid") and value and not dates.is_iso(value):
                raise ValueError(f"{f} must be a date (YYYY-MM-DD)")
            if f == "status" and value not in STATUSES:
                raise ValueError(f"status must be one of {', '.join(STATUSES)}")
            if f == "link" and value and not re.match(r"(?i)https?://", value):
                raise ValueError("link must be a web address")
            scraped = cur["scraped"] if cur is not None else (row[f] or "")
            con.execute("INSERT OR REPLACE INTO opp_override VALUES (?,?,?,?,?,?)",
                        (opp_id, f, value, str(reason or "")[:300], now, scraped))
            con.execute(f'UPDATE opp SET "{f}"=? WHERE id=?', (value, opp_id))
            _audit(con, opp_id, f, row[f], value, reason, actor, "manual", now)
        done.append(f)
        if f == "deadline":
            new = con.execute("SELECT deadline, source, kind FROM opp WHERE id=?", (opp_id,)).fetchone()
            con.execute("UPDATE opp SET deadline_source=?, deadline_at='', deadline_reason=?, alerted_deadline=0 "
                        "WHERE id=?", ("manual" if value else ("listing" if new["deadline"] else ""),
                                       lifecycle.deadline_reason(new["source"], new["kind"], new["deadline"]), opp_id))
            today = today_ist()
            if (value and value >= today and row["status"] == "closed" and (row["deadline"] or "") and
                    row["deadline"] < today and "status" not in changes and not con.execute(
                        "SELECT 1 FROM opp_override WHERE id=? AND field='status'", (opp_id,)).fetchone()):
                # closed only because its old date had passed: the new date makes it a live tender again
                con.execute("UPDATE opp SET status='open' WHERE id=?", (opp_id,))
                _audit(con, opp_id, "status", "closed", "open", "deadline moved to a later date", actor,
                       "reopened", now)
    return done


def decide_cancel(con, opp_id, accept, actor, now=None):
    """A cancellation notice was linked to this tender (flag "cancel_notice"): a person confirms the tender is
    cancelled (a manual status, in the audit trail) or keeps it open. The caller commits."""
    now = now or time.time()
    row = con.execute("SELECT status, flags, event_flags FROM opp WHERE id=?", (opp_id,)).fetchone()
    if row is None:
        raise ValueError("no such tender")
    events = set(json.loads(row["event_flags"] or "[]"))
    if "cancel_notice" not in events:
        raise ValueError("no cancellation notice to decide")
    notices = [c["id"] for c in identity.children(con, opp_id) if c["notice_type"] == "cancellation"]
    events.discard("cancel_notice")
    if accept:
        set_override(con, opp_id, {"status": "cancelled"}, f"cancellation notice {', '.join(notices)}".strip(), actor, now)
        events.add("cancelled")
        identity.record_event(con, opp_id, "cancelled", row["status"], "cancelled", f"person:{actor}", now)
    else:
        for n in notices:
            con.execute("INSERT OR REPLACE INTO opp_link_decision (child_id, parent_id, decision, at, actor) "
                        "VALUES (?,?,?,?,?)", (n, opp_id, "kept_open", now, actor))
        identity.record_event(con, opp_id, "kept_open", "", ", ".join(notices), f"person:{actor}", now)
    flags = identity.merge_flags(set(json.loads(row["flags"] or "[]")) - {"cancel_notice"}, events)
    con.execute("UPDATE opp SET event_flags=?, flags=? WHERE id=?", (json.dumps(sorted(events)), json.dumps(flags), opp_id))


def overrides_for(con, opp_id):
    return {r["field"]: dict(r) for r in con.execute("SELECT * FROM opp_override WHERE id=?", (opp_id,))}


def audit_for(con, opp_id, limit=100):
    return [dict(r) for r in con.execute("SELECT * FROM opp_audit WHERE id=? ORDER BY seq DESC LIMIT ?",
                                         (opp_id, int(limit)))]


def _rfp_boost(rel, docs_json):
    """Bids with a captured RFP rank higher: the RFP is the user's main focus."""
    try:
        has = bool((json.loads(docs_json or "{}") or {}).get("rfp"))
    except Exception:
        has = False
    return min(100, rel + 10) if has else rel


def rules_hash():
    """What the stored scores depend on: this module (word lists, score(), region detection), the v2 and practice-area
    scorers, the lifecycle rules (deadline reasons) and which scorer is in force. A refresh rescores every row only when it changes;
    upsert() already scores every row it writes."""
    h = hashlib.sha256(scorer_version().encode())
    for mod in (__file__, relevance_v2.__file__, practice.__file__, lifecycle.__file__):
        with open(mod, "rb") as f:
            h.update(f.read())
    return h.hexdigest()


def rescore_if_rules_changed(con, deadline=None):
    """Rescore every row when rules_hash() differs from the one stored after the last full rescore. With a deadline
    (serverless) it works in slices: it stops at the deadline and the next run continues from the last row reached
    (meta rescore_progress), so a change of rules can never make a run miss its save; the hash is stored only when
    every row has been done. Returns the rows written, or None when nothing was due."""
    row = con.execute("SELECT v FROM meta WHERE k='rescore_hash'").fetchone()
    now_hash = rules_hash()
    if row and row[0] == now_hash:
        return None
    state = _meta_json(con, "rescore_progress", {})
    after = state.get("after", "") if state.get("hash") == now_hash else ""
    n, last = _rescore_pass(con, after=after, deadline=deadline)
    if last is None:
        con.execute("INSERT OR REPLACE INTO meta VALUES ('rescore_hash', ?)", (now_hash,))
        con.execute("DELETE FROM meta WHERE k='rescore_progress'")
    else:
        con.execute("INSERT OR REPLACE INTO meta VALUES ('rescore_progress', ?)",
                    (json.dumps({"hash": now_hash, "after": last}),))
    return n


def rescore(con):
    """Re-apply the relevance rules (v1 and the v2 shadow), region detection and deadline reasons to every stored row.
    A location already stored (the portal's, or a person's) is kept: it used to be overwritten by the detected one
    (CHG-18). Only rows whose values change are written. Returns how many were."""
    return _rescore_pass(con)[0]


def _rescore_pass(con, after="", deadline=None):
    """rescore() over the rows after `after` (by id), until the deadline: (rows written, last id reached, or None
    when every row was done)."""
    n = 0
    for i, r in enumerate(con.execute(
            "SELECT id,title,scope,authority,kind,location,source,docs,deadline,deadline_reason,relevance,"
            "themes,score_v2,score_detail,ptype FROM opp WHERE id>? ORDER BY id", (after,)).fetchall()):
        if deadline is not None and i % 100 == 0 and time.time() > deadline and i:
            return n, last
        last = r["id"]
        rel, themes, v2, det, pt = score_both(r["title"], r["scope"], r["authority"], r["kind"], r["docs"], r["source"])
        loc = r["location"] or detect_region(r["title"], r["authority"], r["scope"]) or \
            ("India" if r["source"] == "World Bank" else "")
        reason = lifecycle.deadline_reason(r["source"], r["kind"], r["deadline"])
        new = (rel, json.dumps(themes), loc, reason, v2, det, pt)
        if new != (r["relevance"], r["themes"], r["location"], r["deadline_reason"], r["score_v2"], r["score_detail"],
                   r["ptype"]):
            con.execute("UPDATE opp SET relevance=?, themes=?, location=?, deadline_reason=?, score_v2=?, score_detail=?, "
                        "ptype=? WHERE id=?", new + (r["id"],))
            n += 1
    return n, None



def _v2_of(r):
    """score_v2 and its detail for a row; computed on the fly for a row the rescore has not reached yet."""
    if r["score_v2"] is not None and r["score_detail"]:
        det = json.loads(r["score_detail"])
        if "v3" in det:
            return r["score_v2"], det
    else:
        det = {}
    _, _, v2, now, _ = score_both(r["title"], r["scope"], r["authority"], r["kind"], r["docs"], r["source"])
    return v2, {**json.loads(now), **det}


def by_practice(row):
    """(relevance, areas) of a stored row the practice rules have not scored yet, or None. The first refresh after a
    change of rules rescores everything; until then the page would still show what the old rules let through."""
    if scorer_version() != "v3" or '"v3"' in (row.get("score_detail") or ""):
        return None
    return practice.score_v3(*(row.get(k) or "" for k in ("title", "scope", "authority", "kind", "docs", "source")))[:2]


def relevance_shadow(con, threshold=25, limit=60):
    """The rules in force (v3) against the ones before them (v2); with [relevance] scorer v1 or v2, v1 against v2 as
    at the sign-off (plan Phase 9 item 3): how many rows each lets through (all and open), by source, the open rows
    whose decision changes, and GeM keyword yield. out["from"] and out["to"] name the two. Read-only."""
    now_v3 = scorer_version() == "v3"
    a, b = ("v2", "v3") if now_v3 else ("v1", "v2")
    rows = con.execute("SELECT id, title, scope, authority, kind, docs, source, status, deadline, relevance, score_v2, "
                       "score_detail, matched_kw FROM opp").fetchall()
    out = {"scorer": scorer_version(), "from": a, "to": b, "threshold": threshold, "all": {a: 0, b: 0},
           "open": {a: 0, b: 0}, "by_source": {}, "newly_pass": [], "newly_fail": [], "gem_keywords": {}}
    for r in rows:
        v2, det = _v2_of(r)
        v1 = int(det["v1"] if det.get("v1") is not None else (r["relevance"] or 0))  # relevance is v2 once in force
        is_open = (r["status"] or "") == "open"
        old, new = (v2, int(det.get("v3") or 0)) if now_v3 else (v1, v2)
        src = out["by_source"].setdefault(r["source"] or "", {a: 0, b: 0, "open_" + a: 0, "open_" + b: 0})
        for key, val in ((a, old), (b, new)):
            if val >= threshold:
                out["all"][key] += 1
                src[key] += 1
                if is_open:
                    out["open"][key] += 1
                    src["open_" + key] += 1
        if is_open and (old >= threshold) != (new >= threshold):
            out["newly_pass" if new >= threshold else "newly_fail"].append(
                {"id": r["id"], "title": r["title"], "source": r["source"], "deadline": r["deadline"], a: old, b: new,
                 "why": det.get("why" if now_v3 else "drivers", ""), "ptype": det.get("ptype", "")})
        if r["source"] == "GeM" and r["matched_kw"]:
            k = out["gem_keywords"].setdefault(r["matched_kw"], {"rows": 0, "open": 0, a: 0, b: 0})
            k["rows"] += 1
            k["open"] += is_open
            k[a] += old >= threshold
            k[b] += new >= threshold
    out["newly_pass"].sort(key=lambda x: -x[b])
    out["newly_fail"].sort(key=lambda x: -x[a])
    out["counts"] = {"newly_pass": len(out["newly_pass"]), "newly_fail": len(out["newly_fail"])}
    out["newly_pass"], out["newly_fail"] = out["newly_pass"][:limit], out["newly_fail"][:limit]
    out["by_source"] = sorted(({"source": k, **v} for k, v in out["by_source"].items() if v[a] or v[b]),
                              key=lambda x: -(x[a] + x[b]))
    return out

# ---------------------------------------------------------------- source: World Bank (official API)
WB_API = "https://search.worldbank.org/api/v2/procnotices"


def _d(s):
    if not s or s == "None":
        return ""
    for fmt in ("%d-%b-%Y", "%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%d %b %Y", "%d %B %Y"):
        try:
            return datetime.strptime(s.strip(), fmt).date().isoformat()
        except ValueError:
            pass
    return ""


def fetch_worldbank(progress, days=60, max_pages=20):
    """World Bank procurement notices for India from the official API, newest first, back to `days` ago.

    A failure on the first page raises (nothing was fetched). A failure on a later page ends paging and returns the
    notices already read as a Partial (SRC-18): kept, and never reported as a complete run. Reaching max_pages while
    the date window is still open returns reason "budget". Requests are unchanged."""
    out, since = [], date.fromisoformat(today_ist()) - timedelta(days=days)
    for page in range(max_pages):
        if page and RUN_END and time.time() > RUN_END - 60:  # a page may take 60 s
            return Partial(out, f"stopped after {page} pages: the run's time was used up", reason="budget")
        progress(f"World Bank API: page {page + 1}", page / max_pages)
        try:
            r = requests.get(WB_API, params={"format": "json", "project_ctry_name_exact": "India", "rows": 100,
                                             "os": page * 100, "srt": "noticedate", "order": "desc"}, headers=UA, timeout=60)
            r.raise_for_status()
            pn = r.json().get("procnotices") or []
            items = list(pn.values()) if isinstance(pn, dict) else pn
            if not items:
                return out
            stop = False
            for n in items:
                pub = _d(n.get("noticedate"))
                if pub and pub < since.isoformat():
                    stop = True
                    continue
                ntype = n.get("notice_type") or ""
                text = re.sub(r"<[^>]+>", " ", html.unescape(n.get("notice_text") or ""))
                text = re.sub(r"\s+", " ", text).strip()
                scope = re.search(r"Scope of Contract:\s*(.*?)(?:Duration|Evaluation|Signature|Awarded|$)", text)
                deadline = _d(n.get("submission_deadline_date"))
                status = ("awarded" if ntype == "Contract Award" else
                          "closed" if deadline and deadline < today_ist() else "open")
                out.append({
                    "id": f"wb:{n.get('id')}", "source": "World Bank", "kind": n.get("procurement_group") or "",
                    "title": (n.get("bid_description") or "").strip() or ntype,
                    "authority": f"{n.get('project_name') or ''} ({n.get('project_id') or ''})".strip(),
                    "reference": n.get("bid_reference_no") if n.get("bid_reference_no") not in (None, "None") else "",
                    "scope": (scope.group(1) if scope else text)[:600],
                    "location": detect_region(n.get("bid_description"), n.get("project_name"), text) or "India",
                    "published": pub, "deadline": deadline, "status": status,
                    "eligibility": f"{n.get('procurement_method_name') or ''}; World Bank Procurement Regulations".strip("; "),
                    "jv": "Consultant associations (JV / sub-consultancy) generally permitted under WB rules - check the notice"
                          if n.get("procurement_group") == "CS" else "",
                    "link": f"https://projects.worldbank.org/en/projects-operations/procurement-detail/{n.get('id')}",
                })
            if stop:
                return out
            time.sleep(1)
        except Exception as e:
            if page == 0:
                raise  # nothing fetched: report it instead of silently returning 0 notices
            return Partial(out, f"page {page + 1} failed, {len(out)} notices kept: {type(e).__name__}: {e}")
    return Partial(out, f"stopped at the {max_pages}-page cap with {len(out)} notices; older notices of the "
                        f"{days}-day window were not read", reason="budget")




def _slugkey(s, limit=24):
    return re.sub(r"\W+", "", s or "")[:limit]
def fetch_undp(progress, cfg=None):
    """UNDP procurement notices for India (procurement-notices.undp.org).

    No CAPTCHA, no login: the search page is server-rendered with per-notice
    detail pages (ref, country, process, deadline, posted, title). Negotiation
    documents live in a SharePoint browser that needs interaction, so docs
    stay empty - the notice link carries the RFP. Runs on serverless too.

    A failed search page raises (refresh() records NETWORK_FAILURE, TIMEOUT or ACCESS_RESTRICTED), and India notices
    none of which has a readable title raise ParseFailure, so neither shows as an empty success (plan Phase 2 item 1,
    SRC-1). A page without India notices is a real empty result.
    """
    UNDP = "https://procurement-notices.undp.org"
    out = []
    progress("UNDP: fetching search", 0)
    r = requests.get(f"{UNDP}/search.cfm", headers=UA, timeout=60)
    if r.status_code != 200:
        outcome, reason = http_outcome(r.status_code)
        raise OutcomeError(outcome, reason, f"the UNDP search page answered HTTP {r.status_code}")
    text = r.text
    if not text:
        raise OutcomeError("NETWORK_FAILURE", "", "the UNDP search page came back empty")
    marks = [(m.start(), m.group(1)) for m in
             re.finditer(r"(view_notice\.cfm\?notice_id=\d+|view_negotiation\.cfm\?nego_id=\d+)", text)]
    today = today_ist()
    india = unreadable = 0
    for i, (pos, rel) in enumerate(marks):
        seg = text[pos:marks[i + 1][0] if i + 1 < len(marks) else pos + 4000]
        blob = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "|", seg))
        if "INDIA" not in blob.upper():
            continue
        india += 1
        ref = re.search(r"Ref No\s*\|[\s|]*([^|]{3,40})", blob)
        ref = ref.group(1).strip(" |") if ref else ""
        title = re.search(r"Title\s*\|[\s|]*([^|]{8,220})", blob)
        title = title.group(1).strip(" |") if title else ""
        if len(title) < 8:
            unreadable += 1
            continue
        proc = re.search(r"Process\s*\|[\s|]*([^|]{3,80})", blob)
        proc = proc.group(1).strip(" |") if proc else ""
        dl = re.search(r"Deadline\s*\|[\s|]*(\d{1,2}-[A-Za-z]{3}-\d{2})\b", blob)
        deadline = ""
        if dl:
            try:
                deadline = datetime.strptime(dl.group(1), "%d-%b-%y").strftime("%Y-%m-%d")
            except ValueError:
                pass
        pub = re.search(r"Posted\s*\|[\s|]*(\d{1,2}-[A-Za-z]{3}-\d{2})\b", blob)
        published = ""
        if pub:
            try:
                published = datetime.strptime(pub.group(1), "%d-%b-%y").strftime("%Y-%m-%d")
            except ValueError:
                pass
        if deadline and deadline < today:
            continue
        # Reference is the key; without one, the page it came from (a notice id and a negotiation id can share their
        # number). The key is no longer cut at 24 characters, which made long references collide (SRC-23); existing
        # rows keep their id through legacy_id.
        key = ref or ("notice_" if "view_notice" in rel else "nego_") + rel.split("=")[-1]
        slug, legacy = _slugkey(key, 64), _slugkey(ref or rel.split("=")[-1], 24)
        progress(f"UNDP: {len(out) + 1} India notices", min(i / max(len(marks), 1), 0.99))
        item = {
            "id": "undp:" + slug, "source": "UNDP",
            "title": title, "authority": "UNDP India", "reference": ref,
            "scope": f"{proc} | {title}"[:600] if proc else title[:600],
            "location": "India", "published": published, "deadline": deadline,
            "kind": proc, "link": f"{UNDP}/{rel}", "status": "open",
        }
        if legacy != slug:
            item["legacy_id"] = "undp:" + legacy
        out.append(item)
        if len(out) >= 120:
            break
    if not out and india and unreadable == india:
        raise ParseFailure(f"the UNDP search page lists {india} India notices, but none has a readable title")
    return out


def fetch_adb(progress, cfg=None):
    """ADB procurement notices: institutional-notices table via Safari TLS fingerprint.

    ADB's Cloudflare challenges Chrome fingerprints (403) but passes Safari. Falls back to the public feeds on any
    failure. Partial results are kept (Partial); when every source failed, OutcomeError states the failure (SRC-23:
    until 2026-12-24 every failure was recorded as an empty success). Rows carry no country label unless the title
    names one: this is ADB's headquarters institutional procurement list, not an India list (SRC-15).
    """
    out = []
    failed = []  # (source name, (outcome, reason, message))
    ok = 0
    progress("ADB: institutional procurement notices", 0.2)
    page = "https://www.adb.org/business/institutional-procurement/notices"
    t = ""
    try:
        from curl_cffi import requests as cr
    except ImportError as e:
        failed.append(("notices page", ("INTEGRATION_ERROR", "missing_dependency", f"curl_cffi is not installed: {e}")))
    else:
        try:
            s = cr.Session(impersonate="safari15_5", verify=True)  # fingerprint stays as approved (D19 / REV-1)
            s.headers.update({"Accept": "text/html,application/xhtml+xml",
                              "Accept-Language": "en-US,en;q=0.9"})
            resp = s.get(page, timeout=35)
            status = getattr(resp, "status_code", 200)
            if isinstance(status, int) and status >= 400:
                outcome, reason = http_outcome(status)
                raise OutcomeError(outcome, reason, f"the ADB notices page answered HTTP {status}")
            t = resp.text or ""
        except Exception as e:
            failed.append(("notices page", failure_of(e)))
            t = ""
    if t and "<tr" in t:
        ok += 1
        import hashlib as _hl, json as _json
        for row in re.findall(r"<tr[^>]*>(.*?)</tr>", t, re.S | re.I):
            cells = [re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", c)).strip()
                     for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", row, re.S | re.I)]
            if len(cells) < 3 or len(cells[0]) < 15:
                continue
            title = cells[0]
            pub = dl = ""
            for c in cells[1:3]:
                m = re.match(r"^(\d{1,2}\s+[A-Z][a-z]+\s+\d{4})", c.strip())
                if m:
                    try:
                        v = time.strftime("%Y-%m-%d", time.strptime(m.group(1), "%d %B %Y"))
                    except ValueError:
                        try:
                            v = time.strftime("%Y-%m-%d", time.strptime(m.group(1), "%d %b %Y"))
                        except ValueError:
                            continue
                    if not pub:
                        pub = v
                    else:
                        dl = v
            href = ""
            m = re.search(r'href="([^"]+?\.(?:pdf|zip|docx?|xlsx?)[^"]*)"', row, re.I)
            if m:
                href = m.group(1)
                if href.startswith("/"):
                    href = "https://www.adb.org" + href
            if not href:
                m = re.search(r'href="([^"]+)"', row)
                href = m.group(1) if m else ""
                if href.startswith("/"):
                    href = "https://www.adb.org" + href
            key = _hl.md5((title + pub).encode()).hexdigest()[:12]
            docs = {"bid": href, "rfp": ""} if href else {"bid": "", "rfp": ""}
            out.append({"id": f"adb:{key}", "source": "ADB",
                        "title": title[:220], "authority": "Asian Development Bank",
                        "reference": "", "scope": title[:400],
                        "location": detect_region(title, "", ""), "published": pub, "deadline": dl,
                        "link": href or page,
                        "docs": _json.dumps(docs), "status": "open"})
            if len(out) >= 25:
                break
        if out:
            return out
    elif t:
        failed.append(("notices page", ("INTEGRATION_ERROR", "unexpected_answer",
                                         "the ADB notices page shows no notices table")))
    elif not failed:
        failed.append(("notices page", ("INTEGRATION_ERROR", "unexpected_answer",
                                         "the ADB notices page came back empty")))
    progress("ADB: trying public feed", 0.4)
    import hashlib as _hl
    import xml.etree.ElementTree as ET
    feeds = [
        ("rss.xml", "https://www.adb.org/rss.xml"),
        ("projects/tenders", "https://www.adb.org/projects/tenders"),
    ]
    for fname, url in feeds:
        try:
            r = requests.get(url, headers=UA, timeout=20)
            if r.status_code != 200:
                outcome, reason = http_outcome(r.status_code)
                raise OutcomeError(outcome, reason, f"{url} answered HTTP {r.status_code}")
            if not r.text:
                raise OutcomeError("INTEGRATION_ERROR", "unexpected_answer", f"{url} came back empty")
            if not ("<rss" in r.text[:2000] or "<feed" in r.text[:2000]):
                raise OutcomeError("INTEGRATION_ERROR", "unexpected_answer", f"{url} is not a feed")
            root = ET.fromstring(r.text)
        except Exception as e:
            failed.append((fname, failure_of(e)))
            continue
        ok += 1
        for item in list(root.iter("item"))[:40] + list(root.iter("{http://www.w3.org/2005/Atom}entry"))[:40]:
            title = (item.findtext("title") or "").strip()
            link = (item.findtext("link") or "").strip()
            if not title:
                continue
            blob = f"{title} {link}".lower()
            if not any(k in blob for k in ("consult", "tender", "procurement", "eoi", "rfp", "csrn", "recruit")):
                continue
            if "india" not in blob and "south asia" not in blob:
                continue
            # stable id: the link, else the title (a salted hash() was the fallback before, so the id changed every
            # run). Existing rows keep their old adb:<title prefix> id through legacy_id.
            key = _hl.md5((link or title).encode()).hexdigest()[:12]
            legacy = re.sub(r"\W+", "", title)[:12]
            row = {
                "id": f"adb:{key}", "source": "ADB",
                "title": title[:220], "authority": "Asian Development Bank",
                "reference": "", "scope": title[:400],
                "location": detect_region(title, "", ""),
                "published": "", "deadline": "",
                "link": link or "https://www.adb.org/projects/tenders",
                "status": "open",
            }
            if legacy and legacy != key:
                row["legacy_id"] = f"adb:{legacy}"
            out.append(row)
        if out:
            break
    if out:
        if failed:
            return Partial(out, f"ADB: {len(failed)} of {len(failed) + ok} source(s) failed, notices kept: "
                                f"{failed[-1][1][2]}"[:300])
        return out
    if failed and not ok:
        outcome, reason, message = outcomes.dominant_failure([f for _, f in failed])
        raise OutcomeError(outcome, reason, f"ADB: every source failed: {message}"[:300])
    if failed:
        return Partial([], f"ADB: {len(failed)} of {len(failed) + ok} source(s) failed: {failed[-1][1][2]}"[:300])
    return out


_GEM_CHASH = re.compile(r'id="chash"\s+value="([0-9a-f]+)"')  # the form GeM served when the fetcher was written
_GEM_META = re.compile(r'name="csrf-token"\s+content="([^"]+)"')


def _gem_token(page_html):
    """The search token on GeM's all-bids page, or "" when there is none (a changed site or a check page).

    SRC-13: today's exact patterns run first, so every page that worked still gives the same token. When they miss,
    the page's tags are parsed: the hidden input with id "chash" or named "csrf_bd_gem_nk" (the field the search
    posts), in any attribute order and with any value format, then the csrf-token meta tag."""
    text = page_html or ""
    m = _GEM_CHASH.search(text)
    if m:
        return m.group(1)
    from html.parser import HTMLParser
    found = {}

    class _Tokens(HTMLParser):
        def handle_starttag(self, tag, attrs):
            a = {k: (v or "").strip() for k, v in attrs}
            if tag == "input" and a.get("value"):
                if a.get("id") == "chash":
                    found.setdefault("chash", a["value"])
                elif a.get("name") == "csrf_bd_gem_nk":
                    found.setdefault("field", a["value"])
            elif tag == "meta" and a.get("name", "").lower() == "csrf-token" and a.get("content"):
                found.setdefault("meta", a["content"])

    try:
        parser = _Tokens(convert_charrefs=True)
        parser.feed(text)
        parser.close()
    except Exception:
        pass
    if found.get("chash") or found.get("field"):
        return found.get("chash") or found.get("field")
    m = _GEM_META.search(text)
    return m.group(1) if m else found.get("meta", "")


def _gem_docs(data):
    """The bid list of a GeM all-bids-data answer ({"response": {"response": {"docs": [...]}}}): [] when that block
    has no docs, None when the answer does not have that shape (SRC-13: an API change must not read as "no bids")."""
    inner = data.get("response") if isinstance(data, dict) else None
    inner = inner.get("response") if isinstance(inner, dict) else None
    if not isinstance(inner, dict):
        return None
    docs = inner.get("docs", [])
    return docs if isinstance(docs, list) else None


def _gem_total(data):
    """How many bids GeM has for the search in all (its answer's numFound), or None."""
    try:
        return int(data["response"]["response"]["numFound"])
    except (KeyError, TypeError, ValueError):
        return None


GEM_PAGE = 10  # bids on a page of GeM's answer
GEM_LISTS_KEY = "gem_search"  # meta: how far each word's list has been read on GeM, and the words still unread
GEM_DROPS_KEY = "gem_drops"  # meta: {start of a run: [requests to GeM's list and search, dropped ones]}, the last 30 runs
GEM_SECS = 70  # a daily cloud run: the most seconds for GeM; a catch-up that reads only GeM has the whole budget
GEM_LEAVES = 90  # ... and what it leaves for the other sites
# GeM turns automated programs away: its list and search have had bot protection since 2 December 2026, which drops many of
# our connections. The app does not work around that. It says what it is, asks slowly and takes no for an answer, in every
# step of a run (GemGate).
GEM_PACE = 3.0  # seconds between two requests, at least
GEM_WAITS = (10.0, 30.0)  # seconds after the 1st and the 2nd failure in a row; after the 3rd the run leaves GeM alone
GEM_MOST = 150  # requests in one run at most
GEM_FRESH = 20 * 3600  # a word whose newest bids were read less than this ago is not asked for again: once a day
GEM_AGAIN = 7 * 86400  # a word's whole list is read again after this: an extended closing date shows only there
GEM_CHECK = re.compile(r"enable javascript to view the page content|requested url was rejected|your support id is", re.I)
GEM_MAIN = ("consultants", "consultancy")  # the words of its two categories for consultancies: unread, the page says so
GEM_GATE = None  # during a refresh: the GemGate that all its steps share


class GemStop(Exception):
    """This run asks GeM nothing more: GeM refused, or the run's time or requests are used up."""


class GemGate:
    """The way to GeM: one request at a time, GEM_PACE apart, a longer pause after a failure (GEM_WAITS), and nothing more
    after a refusal or the third failure in a row."""

    def __init__(self, closed=False):
        self.closed, self.failures, self.not_before = closed, 0, 0.0  # failures: in a row

    def send(self, request, url, until, most, **k):
        """The answer to one request, which may take `most` seconds. GemStop: GeM is to be left alone, or the request's
        turn would come after `until`."""
        if self.closed or max(self.not_before, time.time()) > until:
            raise GemStop
        time.sleep(max(0.0, self.not_before - time.time()))
        try:  # an answer that takes longer than the time left is no use: Vercel stops the run at 300 s
            return request(url, timeout=min(most, max(5, until + 5 - time.time())), **k)
        finally:
            self.not_before = time.time() + GEM_PACE

    def failed(self, refused=False):
        """GeM did not answer that request, or refused it: the next one waits longer, or there is none (GemStop)."""
        self.failures += 1
        self.closed = refused or self.failures > len(GEM_WAITS)
        if self.closed:
            raise GemStop("refused" if refused else "failed")
        self.not_before = time.time() + GEM_WAITS[self.failures - 1]


def fetch_gem(progress, cfg):
    """Search GeM (bidplus.gem.gov.in) for consulting/study bids, the way its all-bids page does.

    Each page of a word's list is one search. SRC-13: when no search works and no bid was read, the run raises
    OutcomeError with the most common failure, so a GeM outage or API change is recorded instead of SUCCESS_EMPTY; when
    some searches fail, the bids found are returned as a Partial.

    First for the main words (practice.SEARCH_ALWAYS), then for the others (2027-01-01, "my manager is still using gem
    site ... this app was not able to do the work"):
      1. newest(): the newest bids of every word, until a page brings none that is new to the word ([gem] known: the
         bids stored and since when);
      2. older(): while there is time, every word's list on to its end, from where the last run stopped ([gem] lists),
         so that each bid GeM has for the word is seen, and each extended closing date. That is why the main words' lists
         come before the other words' new bids: simulated with 45% of the requests dropped, the other order found 8 more
         of 100 tenders that only those words find, and never noticed 58 of 100 extended dates.
    [gem] until: no new request after this time. gem_cfg["report"] says what is left: "unread" words, and "older", the
    words whose list has not been read to its end. gem_cfg["asked"]: [requests, dropped ones].

    Requests go through the run's GemGate, each on its own connection (GeM closes an idle one in under 2 s). New bids that
    failed are left for the next run, an older page has a second try. The third failure in a row ends GeM for this run,
    and so does a refusal: HTTP 401, 403 or 429, or GeM's check page in place of its list or an answer. After a refusal
    (not 429: "later") gem_cfg["report"] has "refused", and the day's catch-ups leave GeM alone."""
    GEM = "https://bidplus.gem.gov.in"
    gem_cfg = cfg.get("gem", {})
    if not gem_cfg.get("enabled", True):
        return []
    kws = gem_cfg.get("keywords", [
        "consultancy", "study", "research", "PMU", "evaluation", "MSME",
        "export promotion", "investment promotion", "industrial development",
        "value chain", "logistics", "standards", "quality infrastructure",
    ])
    pages_per_kw = int(gem_cfg.get("pages_per_keyword", 2))
    pages_of = {k: int((gem_cfg.get("pages") or {}).get(k) or pages_per_kw) for k in kws}  # fetch_gem_step() sets some
    known, lists = gem_cfg.get("known") or {}, gem_cfg.get("lists")
    until = gem_cfg.get("until") or float("inf")
    asked = gem_cfg.setdefault("asked", [0, 0])
    out, seen = [], set()
    searches_ok, failed = 0, {}  # failed: {(word, page): (outcome, reason, message)}
    unread = list(kws)  # words whose newest bids have not been read yet
    told = set()  # words that GeM has answered in this run: how many bids it has for them is no older number
    gaps = {}  # {word: the page where its new bids were left}
    state = lambda kw: (lists or {}).get(kw) or {}
    # refused in the last run: after all others in this one, and then first again, as mostly GeM did not mean the word
    last = {kw for kw in practice.SEARCH_ALWAYS if state(kw).pop("refused", None)}
    order = list(dict.fromkeys([*practice.SEARCH_ALWAYS, *kws, *practice.SEARCH_ROTATE]))  # for the older pages
    token, gate = "", GEM_GATE or GemGate()
    s = requests.Session()
    s.headers.update({"User-Agent": UA["User-Agent"], "Connection": "close"})
    s.max_redirects = 2

    def send(request, url, **k):
        if asked[0] >= GEM_MOST:
            raise GemStop
        try:
            r = gate.send(request, url, until, 20 if SERVERLESS else 30, **k)
        except requests.RequestException:
            asked[:] = asked[0] + 1, asked[1] + 1
            raise
        asked[0] += 1
        hit = http_failure(r)
        if hit:
            raise OutcomeError(*hit)
        return r

    def struck(key, e):
        """Note a failure, then wait or end GeM for this run."""
        fail = failed[key] = failure_of(e)
        gate.failed(refused=fail[0] == "ACCESS_RESTRICTED" or fail[1] == "no_token")

    def ask(kw, page):
        """One page of a word's list: (its bids, how many GeM has in all), or None when it failed; failed says why."""
        nonlocal token, searches_ok
        payload = {
            "page": page,
            "param": {"searchBid": kw, "searchType": "fullText"},
            "filter": {"bidStatusType": "ongoing_bids", "byType": "all", "highBidValue": "",
                       "byEndDate": {"from": "", "to": ""}, "sort": "Bid-Start-Date-Latest"},
        }
        while not token:
            try:
                page1 = send(s.get, f"{GEM}/all-bids").text
                token = _gem_token(page1)
                if not token:
                    says = " ".join(re.sub(r"(?is)<(script|style)\b.*?</\1>|<[^>]*>", " ", page1).split())
                    raise OutcomeError(*(("ACCESS_RESTRICTED", "check_page") if GEM_CHECK.search(page1) else
                                         ("INTEGRATION_ERROR", "no_token")),
                                       f"GeM's list came without a search token: {len(page1)} characters, \"{says[:120]}\"")
            except GemStop:
                raise
            except Exception as e:
                struck((kw, page), e)
        try:
            r = send(s.post, f"{GEM}/all-bids-data", data={"payload": json.dumps(payload), "csrf_bd_gem_nk": token})
            if r.text.lstrip().startswith("<"):
                raise OutcomeError("ACCESS_RESTRICTED", "check_page", "GeM answered a search with a page, its check for programs")
            data = r.json()
            docs, total = _gem_docs(data), _gem_total(data)
            if docs is None:
                raise OutcomeError("INTEGRATION_ERROR", "unexpected_answer",
                                   "the GeM search answer has no response.response block")
            had, old = int(state(kw).get("total") or 0), kw not in told  # old: some may have closed since an earlier run
            if not docs and (page - 1) * GEM_PAGE < (total or had - GEM_PAGE * old):  # not the end of a list with so many
                if not total and old:
                    lists[kw]["total"] = had // 2  # a list that did end is believed after a few runs, a long one later
                raise OutcomeError("INTEGRATION_ERROR", "empty_answer",
                                   f"GeM answered with no bids for {kw} (page {page}) although it has {total or had}")
        except GemStop:
            raise
        except Exception as e:
            if not isinstance(e, (requests.ConnectionError, requests.Timeout)):
                token = ""  # an error answer: the token may have expired
            if lists is not None and failure_of(e)[0] == "ACCESS_RESTRICTED":
                lists.setdefault(kw, {})["refused"] = round(time.time())  # it may be the word: see gem_due()
            struck((kw, page), e)
            return None
        searches_ok, gate.failures = searches_ok + 1, 0
        state(kw).pop("refused", None)
        if total is not None:
            told.add(kw)
        failed.pop((kw, page), None)
        return docs, total

    def keep(kw, docs, since=float("inf")):
        """Add a page's bids to the result; returns how many of them are new to the word: not stored when its newest bids
        were last read (since). One that another word has brought since then counts too: the bids after it may be new."""
        fresh = 0
        for d in docs:
            bid_no = _gem_first(d, "b_bid_number")
            fresh += bool(bid_no) and known.get(f"gem:{bid_no}", float("inf")) >= since
            if not bid_no or bid_no in seen:
                continue
            seen.add(bid_no)
            is_ra = "/R/" in bid_no
            doc_id = _gem_first(d, "b_id_parent") if is_ra else _gem_first(d, "b_id")
            end_dt = _gem_first(d, "final_end_date_sort")
            start_dt = _gem_first(d, "final_start_date_sort")
            ministry = _gem_first(d, "ba_official_details_minName")
            dept = _gem_first(d, "ba_official_details_deptName")
            category = _gem_first(d, "bd_category_name") or _gem_first(d, "b_category_name")
            qty = _gem_first(d, "b_total_quantity")
            out.append({
                "id": f"gem:{bid_no}", "source": "GeM",
                "title": f"{category or 'Bid'} ({bid_no})",
                "authority": " / ".join(x for x in (ministry, dept) if x),
                "reference": bid_no,
                "scope": f"Category: {category}; Qty: {qty}" if category else "",
                "published": _d(start_dt[:10]) if start_dt else "",
                "deadline": _d(end_dt[:10]) if end_dt else "",
                "link": f"{GEM}/showbidDocument/{doc_id}" if doc_id else f"{GEM}/all-bids",
                "status": "open",
                "matched_kw": kw,  # which search found it: keyword yield (plan Phase 9 item 5)
            })
        return fresh

    def read_whole(kw):
        """Whether the word's list was read to its end in the last days."""
        return time.time() - float((lists.get(kw) or {}).get("whole") or 0) < GEM_AGAIN

    def note(kw, page, docs, total, front=False):
        """Keep how far the word's list has been read: "left", how many bids at its end are still unread. That stays true
        when new bids come in at its front or read ones close, unlike a page number. Returns whether this was its last
        page."""
        last = not docs or (total is not None and page * GEM_PAGE >= total)
        if lists is not None:
            e = lists.setdefault(kw, {})
            if page == 1 and (front or not e.get("left")):  # older() goes on from here to the unread end, past new bids
                e["seen"] = round(time.time())  # see GEM_FRESH
            if total is not None:
                e["total"] = total
                if not read_whole(kw) and (page - 1) * GEM_PAGE <= max(0, total - e.get("left", total)):  # none unread before it
                    e["left"] = min(e.get("left", total), max(0, total - page * GEM_PAGE))
            if last and not e.get("left"):
                e["whole"] = round(time.time())
                e.pop("left", None)
        return last

    def first_unread(kw):
        """The page of the word's list where its unread end begins."""
        e = lists.get(kw) or {}
        return max(0, e["total"] - e["left"]) // GEM_PAGE + 1 if e.get("left") and e.get("total") else 1

    def newest(words):
        """The words' newest pages, one page of each word in turn, until a page brings nothing new: newest first, so
        the rest is known."""
        at = dict.fromkeys(words, 1)  # the page each word is at
        # a run stores its bids when GeM is done, so those of the word's last reading came up to 30 minutes after it
        since = {kw: state(kw).get("seen", 0) + 1800 if lists is not None else float("inf") for kw in words}
        try:
            while at:
                for kw, page in list(at.items()):
                    progress(f"GeM: {kw} (p{page})", 1 - len(unread) / len(kws))
                    got = ask(kw, page)
                    if got is None:
                        gaps[kw] = at.pop(kw)
                        continue
                    if kw in unread:
                        unread.remove(kw)
                    at[kw] = page + 1
                    fresh = keep(kw, got[0], since[kw])
                    if note(kw, page, *got, front=True) or not fresh:
                        del at[kw]
                    elif page >= pages_of[kw]:
                        gaps[kw] = at.pop(kw)
        finally:
            gaps.update(at)

    def keep_gaps():
        """A word's list with new bids left counts as not read: older() goes on there, in this run or the next. Page 1
        would not show it next time, as its bids are stored by then."""
        while lists is not None and gaps:
            kw, page = gaps.popitem()
            e = lists.get(kw) or {}
            if page > 1 and e.get("total"):
                e.pop("whole", None)
                e["left"] = max(e.get("left", 0), e["total"] - (page - 1) * GEM_PAGE)

    def older(words):
        """Each word's list on to its end, a word at a time, from the page where the last run stopped."""
        for kw in words:
            page, tries = first_unread(kw), {}
            while not read_whole(kw) and (kw, 1) not in failed and tries.get(page, 0) < 2:
                tries[page] = tries.get(page, 0) + 1
                progress(f"GeM: {kw} (older, p{page})", 1.0)
                got = ask(kw, page)
                if got is None:
                    continue
                keep(kw, got[0])
                note(kw, page, *got)
                if not any(got):
                    break  # no bids and no total: the next run looks from page 1 whether the list did end
                page = first_unread(kw) if got[1] else page + 1

    try:
        main = [kw for kw in practice.SEARCH_ALWAYS if kw not in last]
        for mine in (lambda kw: kw in main, lambda kw: kw not in main):
            newest([kw for kw in kws if mine(kw)])
            if lists is not None:
                keep_gaps()
                older([kw for kw in order if mine(kw)])
    except GemStop:
        pass  # what was read is kept; failed and the words still unread say what is missing
    except Exception as e:
        if not out and not searches_ok:
            raise  # nothing fetched: report the failure
        failed[("run", 0)] = failure_of(e)  # keep what was fetched, and say why the run stopped early
    keep_gaps()
    refusal = next((f for f in failed.values() if f[1] == "no_token" or (f[0] == "ACCESS_RESTRICTED" and f[1] != "http_429")), None)
    if refusal and not searches_ok:
        raise OutcomeError(*refusal)  # not the dropped connections before it, which the catch-ups ask for again
    if lists is not None:
        gem_cfg["report"] = {"unread": unread, "older": [kw for kw in order if not read_whole(kw)]}
        if refusal:
            gem_cfg["report"]["refused"] = True
    late = sum(1 for kw in unread if not any(k == kw for k, _ in failed))  # not asked for in this run
    return run_result(out, searches_ok, [(f"{kw} p{page}" if page else kw, f) for (kw, page), f in failed.items()],
                      skipped=late, what="GeM searches")


def gem_due(lists, now):
    """The words whose newest bids GeM is to be asked for now: the main ones, then the longest unread. A word that GeM
    refused waits until the others had their turn, or no run would come to them: a refusal ends it."""
    at = lambda w, k="seen": float((lists.get(w) or {}).get(k) or 0)
    words = [*practice.SEARCH_ALWAYS, *sorted(practice.SEARCH_ROTATE, key=lambda w: max(at(w), at(w, "refused")))]
    return sorted((w for w in words if now - at(w) > GEM_FRESH), key=lambda w: w in practice.SEARCH_ALWAYS and at(w, "refused") > 0)


def gem_older(lists, now):
    """The words whose list has not been read to its end in the last days (GEM_AGAIN)."""
    return [w for w in practice.gem_searches() if now - float((lists.get(w) or {}).get("whole") or 0) >= GEM_AGAIN]


def fetch_gem_step(progress, cfg, cursor=None):
    """fetch_gem with practice.py's words that are due (gem_due); the run's time decides how many of them it reads.
    [gem] keywords applies only after a roll-back to scorer v1 or v2. cursor["alone"]: a catch-up, which has the run's
    whole time. cursor["lists"] is what refresh() stores in meta GEM_LISTS_KEY; cursor["report"] comes back when GeM
    answered, cursor["asked"] always."""
    cursor = cursor if cursor is not None else {}
    g = dict((cfg or {}).get("gem", {}) or {})
    now = time.time()
    if not RUN_END:
        g["until"] = now + 900  # the PC
    elif cursor.get("alone") or scorer_version() != "v3":  # v1 and v2 keep no record of the words that were read
        g["until"] = RUN_END - 30
    else:  # a daily run: 40 s at least, whatever is left for the others
        g["until"] = max(min(RUN_END - GEM_LEAVES, now + GEM_SECS), min(RUN_END - 30, now + 40))
    g["asked"] = cursor.setdefault("asked", [0, 0])
    if scorer_version() != "v3":
        return fetch_gem(progress, {**(cfg or {}), "gem": g})
    con = db()
    try:
        g["known"] = {r[0]: r[1] or 0 for r in con.execute("SELECT id, first_seen FROM opp WHERE source='GeM'")}
        g["lists"] = (_meta_json(con, GEM_LISTS_KEY, {}) or {}).get("words") or {}
    finally:
        con.close()
    g.update(keywords=gem_due(g["lists"], now), pages=practice.gem_searches())
    cursor["lists"] = {"words": g["lists"]}  # also when GeM refuses: the word it refused comes last next time
    out = fetch_gem(progress, {**(cfg or {}), "gem": g})
    cursor["report"] = g.get("report") or {}
    return out


def fetch_gem_docs_public(progress=lambda m, f: None, cfg=None, alone=False):
    """Capture GeM bid/RFP PDFs without any login (public links, no CAPTCHA).

    Each GeM showbidDocument page embeds its document URLs server-side
    (buyer docs + bid docs as direct .pdf links). This pass fetches the pages
    with plain requests, extracts the PDFs and stores them as opp.docs JSON -
    the same shape the CPPP scanner produces - so every GeM popup offers
    working Bid document + RFP download buttons via /api/doc.
    Writes the DB directly and returns [] (nothing for the upsert loop).
    Runs on serverless too (smaller per-run cap). alone: a catch-up, where no other site waits for its turn.
    """
    import sqlite3
    cfg = cfg or {}
    per_run = int(cfg.get("gem", {}).get("docs_per_run", 0) or (10 if SERVERLESS else 30))
    con = sqlite3.connect(get_db_path())
    con.row_factory = sqlite3.Row
    now0 = time.time()
    rows = con.execute(
        "SELECT o.id, o.link, o.docs, o.deadline, c.last_checked, c.next_due FROM opp o "
        "LEFT JOIN doc_check c ON c.opp_id = o.id WHERE o.source='GeM' AND o.status='open' "
        "AND o.link LIKE '%showbidDocument%'" + (" AND o.relevance>=10" if scorer_version() == "v3" else "")).fetchall()
    # v3: only bids the page shows, and consultancies whose title names no subject (10); taxis and goods used to come first
    targets, recheck = [], []
    weekday = date.fromisoformat(today_ist()).weekday()
    for r in rows:
        docs = docversions.parse(r["docs"])
        tg = {"id": r["id"], "link": r["link"], "have": docs, "deadline": r["deadline"] or "",
              "checked": r["last_checked"]}
        if not docs.get("bid") or not docs.get("rfp"):
            if r["next_due"] and r["next_due"] > now0:
                continue  # looked at recently and nothing new was there: back off (DOC-3)
            targets.append({**tg, "recheck": False})
        elif docversions.rotation_slot(r["id"]) == weekday and (not r["last_checked"] or r["last_checked"] < now0 - 6 * 86400):
            recheck.append({**tg, "recheck": True})
    # never checked first, then the nearest deadline first (it used to be the farthest), then the weekly link check
    targets.sort(key=lambda t: (t["checked"] is not None, t["deadline"] == "", t["deadline"]))
    targets = (targets + recheck)[:per_run]
    if not targets:
        con.close()
        return []
    GEM = "https://bidplus.gem.gov.in"
    updated = 0
    s = requests.Session()
    s.headers["User-Agent"] = UA["User-Agent"]  # not a browser's name: GeM has bot protection, see GEM_PACE
    s.max_redirects = 2
    gate = GEM_GATE or GemGate()
    # none that outlasts the run (Vercel drops all of a run it has to stop), and in a daily run the other sites need time
    until = float("inf") if not RUN_END else RUN_END - 10 if alone else min(RUN_END - 10, now0 + 25)

    def ask(request, url, timeout):
        """GeM's answer. Raises for none (a dropped connection, an error of its own), GemStop when it refuses."""
        try:
            r = gate.send(request, url, until, timeout, allow_redirects=True)
            if r.status_code >= 500:
                raise requests.ConnectionError(f"HTTP {r.status_code}")
        except requests.RequestException:
            gate.failed()
            raise
        if r.status_code in (401, 403, 429) or ("html" in r.headers.get("Content-Type", "") and GEM_CHECK.search(r.text)):
            gate.failed(refused=True)
        gate.failures = 0
        return r

    class _Different(Exception):
        """Control flow: the two candidate files are proven different, keep both."""

    def _alive(url):
        """A stored doc URL is good only if it still serves a real file. No answer, or a refusal, proves nothing."""
        try:
            h = ask(s.head, url, 20)
            ct, ln = h.headers.get("Content-Type", ""), int(h.headers.get("Content-Length") or 0)
            if h.status_code == 200 and ct and "html" not in ct and (ln == 0 or ln > 2000):
                return True
            r = ask(s.get, url, 30)
            return r.status_code == 200 and len(r.content) > 2000 and "html" not in r.headers.get("Content-Type", "")
        except Exception:
            return True

    def _checked(tg, result, found):
        """Record the attempt (doc_check): a tender with nothing new is looked at again after a day, a complete one
        after a week."""
        t = time.time()
        con.execute("INSERT INTO doc_check (opp_id, attempts, last_checked, next_due, last_result) VALUES (?, 1, ?, ?, ?) "
                    "ON CONFLICT(opp_id) DO UPDATE SET attempts=attempts+1, last_checked=excluded.last_checked, "
                    "next_due=excluded.next_due, last_result=excluded.last_result",
                    (tg["id"], t, t + (7 if found else 1) * 86400, result))
        con.commit()

    for i, tg in enumerate(targets):
        progress(f"GeM docs: {i + 1}/{len(targets)}", i / max(len(targets), 1))
        try:
            r = ask(s.get, tg["link"], 30)
            if r.status_code != 200 or not r.text:
                _checked(tg, f"http_{r.status_code}" if r.status_code != 200 else "empty_page", False)
                continue
            pdfs = sorted(set(
                GEM + u if u.startswith("/") else u
                for u in re.findall(r"https?://bidplus\.gem\.gov\.in[^\s\"'()]+?\.(?:pdf|xlsx?|docx?|zip|rar)|/(?:bidding|resources)/[^\s\"'()]+?\.(?:pdf|xlsx?|docx?|zip|rar)", r.text, re.I)
            ))
            if not pdfs and "html" in r.headers.get("Content-Type", ""):
                _checked(tg, "no_docs", False)  # proves nothing ("under maintenance" has no files either): what is stored stays
                continue
            docs = {"bid": "", "rfp": ""}
            for h in pdfs:
                low = h.lower()
                if re.search(r"\.xlsx?(\?|$)|boq|/excel/", low):
                    docs["bid"] = docs["bid"] or h  # price schedule / BOQ belongs with the bid set
                elif ("downloadbuyer" in low or "/rfp" in low or "request for proposal" in low
                        or "atc" in low or "scope" in low or "technical" in low or "/nit" in low
                        or ("upload_nas" in low and "biddoc" not in low
                            and "corrigendum" not in low and "addendum" not in low)):
                    docs["rfp"] = docs["rfp"] or h
                else:
                    docs["bid"] = docs["bid"] or h
            # fresh page URLs win (buyer-doc links expire); keep a stored URL only
            # when the fresh page offers nothing for that role and it is still alive
            for w in ("bid", "rfp"):
                if not docs[w] and tg["have"].get(w) and _alive(tg["have"][w]):
                    docs[w] = tg["have"][w]
            whole = bool(docs["bid"] and docs["rfp"])  # nothing is missing: looked at again after a week
            if whole:
                # GeM serves the same file under both endpoints: prove identity by
                # content (cheap HEAD length gate first, GET+hash when unknown)
                # and keep a single button
                try:
                    hb = ask(s.head, docs["bid"], 15)
                    hr = ask(s.head, docs["rfp"], 15)
                    lb = int(hb.headers.get("Content-Length") or 0)
                    lr = int(hr.headers.get("Content-Length") or 0)
                    if lb != lr and lb and lr:
                        raise _Different()
                    if max(lb, lr) > 5 * 1024 * 1024:  # two downloads may not take the run's last minutes
                        raise _Different()
                    gb, gr = ask(s.get, docs["bid"], 60), ask(s.get, docs["rfp"], 60)
                    if gb.status_code == gr.status_code == 200 and gb.content == gr.content and "html" not in gb.headers.get("Content-Type", ""):
                        # identical file: keep the stable static URL, drop the expiring one
                        if "downloadbuyer" in docs["rfp"].lower() and "upload_nas" in docs["bid"].lower():
                            docs["rfp"] = ""
                        elif "downloadbuyer" in docs["bid"].lower() and "upload_nas" in docs["rfp"].lower():
                            docs["bid"] = docs["rfp"]
                            docs["rfp"] = ""
                        else:
                            docs["rfp"] = ""
                except GemStop:
                    if i and not gate.closed:
                        raise  # no time left: this bid is first in line in the next run, which has the time for it
                except Exception:  # _Different, or GeM did not answer: keep both
                    pass
            if docs["bid"] or docs["rfp"]:
                before = con.execute("SELECT docs FROM opp WHERE id=?", (tg["id"],)).fetchone()["docs"] or ""
                if json.dumps(docs, sort_keys=True) != json.dumps(tg["have"], sort_keys=True):
                    set_docs(con, tg["id"], before, json.dumps(docs))
                    con.commit()
                    updated += 1
                    _checked(tg, "captured", whole)
                else:
                    _checked(tg, "unchanged", whole)
            elif tg["recheck"] and tg["have"]:
                # page lost all docs and stored links are dead: clear honestly
                if not any(_alive(tg["have"].get(w, "")) for w in ("bid", "rfp") if tg["have"].get(w)):
                    before = con.execute("SELECT docs FROM opp WHERE id=?", (tg["id"],)).fetchone()["docs"] or ""
                    set_docs(con, tg["id"], before, "")
                    con.commit()
                    updated += 1
                _checked(tg, "no_docs", False)
            else:
                _checked(tg, "no_docs", False)
        except GemStop as e:
            if e.args:  # this page was asked for: another bid is first in line in the next run
                _checked(tg, str(e), False)
            break
        except Exception as e:
            try:
                _checked(tg, f"error: {type(e).__name__}", False)
            except Exception:
                pass
    con.close()
    progress(f"GeM docs: captured for {updated}/{len(targets)}", 1.0)
    return updated  # rows updated (refresh() records it as the step count)


def _gem_first(d, key, default=""):
    """GeM Solr docs may return values as lists or scalars."""
    v = d.get(key, default)
    return v[0] if isinstance(v, list) and v else (v if v != [] else default)


# ---------------------------------------------------------------- CPPP page parsing (plan Phase 3 item 2)
CPPP_URL = "https://eprocure.gov.in/cppp/latestactivetendersnew/cpppdata"
CPPP_HOST = "eprocure.gov.in"
DIAG_DIR = os.path.join(HERE, "diagnostics")  # PC only, git- and Vercel-ignored: pages to build fixtures from


class _PageParser(HTMLParser):
    """The inputs, images and tables of a page. Tolerant of unclosed <tr> and <td> (CPPP-2: a regex over <tr>...</tr>
    read at most one row per search) and of any attribute order or quoting (CPPP-1: the form-token patterns needed
    name="..." directly before value="...")."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.inputs, self.images, self.tables, self._open = {}, [], [], []
        self.forms, self._form = [], None  # each form's inputs: a page can hold several (a site search box, ...)

    def handle_starttag(self, tag, attrs):
        a = {k: (v or "") for k, v in attrs}
        if tag == "form":
            self._form = {}
            self.forms.append(self._form)
        elif tag == "input" and a.get("name"):
            self.inputs.setdefault(a["name"], a.get("value", ""))
            if self._form is not None:
                self._form.setdefault(a["name"], a.get("value", ""))
        elif tag == "img" and a.get("src"):
            self.images.append(a["src"])
        elif tag == "table":
            self._open.append({"rows": [], "row": None, "cell": None})
        elif self._open:
            t = self._open[-1]
            if tag == "tr":
                self._end_row(t)
                t["row"] = []
            elif tag in ("td", "th"):
                self._end_cell(t)
                if t["row"] is None:
                    t["row"] = []
                t["cell"] = {"text": [], "hrefs": [], "th": tag == "th"}
            elif tag == "a" and a.get("href") and t["cell"] is not None:
                t["cell"]["hrefs"].append(a["href"])

    def handle_endtag(self, tag):
        if tag == "form":
            self._form = None
        if not self._open:
            return
        t = self._open[-1]
        if tag in ("td", "th"):
            self._end_cell(t)
        elif tag == "tr":
            self._end_row(t)
        elif tag == "table":
            self._end_table()

    def handle_data(self, data):
        if self._open and self._open[-1]["cell"] is not None:
            self._open[-1]["cell"]["text"].append(data)

    def close(self):
        super().close()
        while self._open:
            self._end_table()

    @staticmethod
    def _end_cell(t):
        c = t["cell"]
        if c is not None:
            t["row"].append({"text": re.sub(r"\s+", " ", " ".join(c["text"])).strip(), "hrefs": c["hrefs"], "th": c["th"]})
            t["cell"] = None

    def _end_row(self, t):
        self._end_cell(t)
        if t["row"]:
            t["rows"].append(t["row"])
        t["row"] = None

    def _end_table(self):
        t = self._open.pop()
        self._end_row(t)
        self.tables.append(t["rows"])


def _parse_page(text):
    p = _PageParser()
    try:
        p.feed(text or "")
        p.close()
    except Exception:
        pass
    return p


def cppp_form(page_html):
    """The CPPP search form's hidden fields and CAPTCHA image URL, or None when the page has no such form.
    {"form_build_id", "captcha_sid", "captcha_token", "form_id", "image"}; the image URL is absolute and must be on
    eprocure.gov.in."""
    p = _parse_page(page_html)
    need = ("form_build_id", "captcha_sid", "captcha_token")
    # the form that carries the CAPTCHA: a site search box elsewhere on the page has its own form_build_id and form_id
    form = next((f for f in p.forms if all(f.get(k) for k in need)), None)
    fields = form if form is not None else p.inputs
    if not all(fields.get(k) for k in need):
        return None
    srcs = [s for s in p.images if "image-captcha-generate" in s] or [s for s in p.images if "captcha" in s.lower()]
    if not srcs:
        return None
    image = urllib.parse.urljoin(CPPP_URL, html.unescape(srcs[0]))
    if (urllib.parse.urlparse(image).hostname or "").lower() != CPPP_HOST:
        return None
    form_id = (form or {}).get("form_id") or "latestactivetendersnew_form"
    return {**{k: fields[k] for k in need}, "form_id": form_id, "image": image}


CPPP_HOME = "https://eprocure.gov.in/cppp/"


def cppp_maintenance(session, resp, probed):
    """("ACCESS_RESTRICTED", "maintenance", message) when CPPP is down for maintenance, else None.

    The page that came instead of the search form is checked first. When that page is an HTTP error (on 2026-12-05
    the search page answered a bare 404 while every other address forwarded to eprocure.gov.in/Announcement.html,
    "Due to an emergency situation, the portal is currently under maintenance"), CPPP's home page is loaded once per
    run (`probed` keeps the answer) to tell maintenance from a moved page."""
    def notice(text):
        """The sentence of the page that mentions maintenance, from the text element that holds it."""
        body = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", text or "")
        for node in re.split(r"<[^>]+>", body):
            node = re.sub(r"\s+", " ", html.unescape(node)).strip()
            m = re.search(r"[^.!?]*\bmaintenance\b[^.!?]*[.!?]?", node, re.I)
            if m:
                return m.group(0).strip()[:160]
        return ""

    if outcomes.is_maintenance(resp.text):
        return ("ACCESS_RESTRICTED", "maintenance",
                f'CPPP is under maintenance (the page says "{notice(resp.text)}"){outcomes.response_note(resp)}')
    if int(getattr(resp, "status_code", 0) or 0) < 400:
        return None
    if "home" not in probed:
        try:
            probed["home"] = session.get(CPPP_HOME, headers=UA, timeout=15)
        except Exception:
            probed["home"] = None
    home = probed["home"]
    if home is None or not outcomes.is_maintenance(getattr(home, "text", "")):
        return None
    code = int(getattr(resp, "status_code", 0) or 0)
    return ("ACCESS_RESTRICTED", "maintenance",
            f'CPPP is under maintenance: its search page answers HTTP {code}, and its home page says "{notice(home.text)}"')


NO_RECORDS = re.compile(r"(?i)no\s+(?:records?|tenders?|data|results?)\s+(?:found|available)")


def cppp_result_rows(page_html):
    """The data rows of the CPPP results table, each a list of cells {"text", "hrefs", "th"}.

    The table is the one whose header names the title and a date column ("Title/Ref.No./Tender Id", "e-Published
    Date", "Bid Submission Closing Date"); when no table has such a header, the rows of the first <tbody> are used,
    as before. Only rows with six cells or more are returned."""
    return cppp_results_table(page_html)[1]


def cppp_results_table(page_html):
    """(found, rows): found is True when the page has a table with the results header; rows as cppp_result_rows()."""
    p = _parse_page(page_html)
    best = None
    for rows in p.tables:
        if not rows:
            continue
        head = " ".join(c["text"].lower() for c in rows[0])
        if "title" in head and ("closing" in head or "published" in head):
            body = [r for r in rows[1:] if len(r) >= 6 and not all(c["th"] for c in r)]
            if best is None or len(body) > len(best):
                best = body
    if best is not None:
        return True, best
    tbody = re.search(r"<tbody>(.*?)</tbody>", page_html or "", re.S | re.I)
    if not tbody:
        return False, []
    return False, [r for rows in _parse_page("<table>" + tbody.group(1) + "</table>").tables for r in rows if len(r) >= 6]


def keyword_in(keyword, text):
    """1 when every word of the keyword (or its first five letters, for plurals and -ing forms) is in the text."""
    words = re.findall(r"[a-z0-9]+", (text or "").lower())
    joined = " ".join(words)
    return int(all(w in words or w[:5] in joined for w in re.findall(r"[a-z0-9]+", (keyword or "").lower())))


def cppp_keyword_check(rows, matched):
    """A warning when a run returned rows but none of them contains its keyword: the portal's keyword field may not
    be applied, so the rows are simply the newest tenders (CPPP-2). "" otherwise."""
    if len(rows) >= 3 and not any(matched.values()):
        return (f"none of the {len(rows)} rows contains its search keyword: the keyword may not be applied by the "
                "portal (CPPP-2)")
    return ""


def _save_diagnostic(name, text):
    """PC only: keep the last copy of a portal page in diagnostics/<name> (overwritten each time, never sent anywhere)
    so a fixture can be built from it after scrubbing its form tokens. Returns a note for the error text, or ""."""
    if SERVERLESS or not text:
        return ""
    try:
        os.makedirs(DIAG_DIR, exist_ok=True)
        with open(os.path.join(DIAG_DIR, name), "w", encoding="utf-8") as f:
            f.write(text)
        return f"; the page is saved in diagnostics/{name}"
    except OSError:
        return ""


def fetch_cppp(progress, cfg, solver_url="http://127.0.0.1:8000", deadline_ts=None, cursor=None):
    """CPPP (eprocure.gov.in) keyword searches behind an image CAPTCHA -> opportunity dicts.

    Outcome contract (outcomes.py, plan Phase 2 item 3; CPPP-1 returned 0 rows for weeks while reporting OK):
      * no search was accepted and no row was read -> raise OutcomeError: CAPTCHA_UNAVAILABLE with reason
        captcha_rejected or solver_unavailable, INTEGRATION_ERROR / no_search_form (the form-token patterns missed),
        ACCESS_RESTRICTED / http_4xx, NETWORK_FAILURE, TIMEOUT, or TIMEOUT / budget;
      * some keyword searches failed -> Partial (reason "partial"); every row read is kept;
      * the serverless time budget left keywords unsearched -> Partial (reason "budget");
      * otherwise a plain list (empty when the accepted searches found nothing).
    Requests, retries and pauses are unchanged, except in failure paths: a solver that raises, or gives no answer
    three times in a row, ends the run with a recorded failure instead of more requests to the portal; an HTTP error
    answer to a search is a failure (it used to count as an accepted search, and its CAPTCHA went to /feedback as a
    verified label); and an empty keyword list no longer divides by zero.

    With a time budget the keyword list is rotated: from cursor["start"] when a cursor dict is given (refresh() keeps
    it in meta, so the next run continues after the last keyword this one reached, written to cursor["next"]), else
    from the day of the year."""
    c = cfg.get("cppp", {})
    if not c.get("enabled", True):
        return []
    if not captcha_automation(cfg):  # refresh() gates first; this also covers a direct call (D7)
        raise OutcomeError("CAPTCHA_UNAVAILABLE", "switched_off",
                           "automated CAPTCHA solving is switched off ([captcha] automation in config.toml)")

    solver = c.get("solver_url", solver_url)
    mode = c.get("mode", "cppp")   # cppp = the CPPP-fine-tuned model; the general fast ensemble outvotes it on cppp-style CAPTCHAs
    solver_mode = c.get("solver_mode", "")   # "" | "inline" - inline skips the HTTP solver entirely
    max_retries = c.get("max_retries", 8)
    answer_len = int(c.get("captcha_length", 6))  # every real CPPP CAPTCHA seen has six characters
    min_conf = float(c.get("min_confidence", 0.0))  # off until calibrated on real labelled CAPTCHAs (Phase 4 item 9)
    # server-side document links from each tender's detail page: off until a captured page proves they work
    # (CPPP-8: they never did, and the detail requests cost time and portal load)
    fetch_details = c.get("fetch_details", False)
    keywords = list(c.get("keywords", ["consultancy", "study", "research", "PMU", "evaluation", "MSME", "export promotion", "investment promotion", "industrial development"]))
    start = 0
    if deadline_ts and keywords:
        # serverless budget: successive cron runs cover the whole list even when each run only fits a few keywords
        start = (int(cursor.get("start") or 0) if isinstance(cursor, dict)
                 else date.today().timetuple().tm_yday) % len(keywords)
        keywords = keywords[start:] + keywords[:start]

    # where to solve captchas: the local HTTP solver (fast 3-vote ensemble) when reachable,
    # otherwise the bundled int8 specialist running in-process (serverless deploys)
    import solver_inline

    solver_headers = captcha_api_headers(cfg)
    used = {"mode": mode}  # which solver answered the last CAPTCHA (for the label's provenance)

    def solve_captcha(img_bytes, session):
        """(text, confidence) from the local solver server, or from the bundled model in-process."""
        if solver_mode != "inline":
            try:
                r = requests.post(f"{solver}/solve?mode={mode}", files={"image": img_bytes}, headers=solver_headers,
                                  timeout=8)
                r.raise_for_status()
                data = r.json()
                used["mode"] = mode
                return data.get("text", ""), float(data.get("confidence") or 0.0)
            except Exception:
                if not solver_inline.available():
                    return "", 0.0
        used["mode"] = "inline"
        return solver_inline.solve_png_scored(img_bytes)

    def post_label(img_bytes, text, confidence, verdict, kw):
        """Send a CAPTCHA and the answer the portal judged to the solver's /feedback, with its provenance (plan Phase 4
        item 8, CML-6): verdict "portal_accepted" only after a results page, "portal_rejected" for a refused answer.
        The solver stores only what it can verify came with its API key; nothing here waits for it."""
        if not solver_headers:
            return  # /feedback needs the solver's API key (SEC-12); without one no label is written
        meta = {"source": "cppp", "verdict": verdict, "mode": used["mode"], "confidence": round(confidence, 4),
                "keyword": kw, "at": time.time()}
        try:
            requests.post(f"{solver}/feedback", files={"image": img_bytes},
                          data={"text": text, "meta": json.dumps(meta)}, headers=solver_headers, timeout=5)
        except Exception:
            pass

    out = []

    def tender_docs(detail_url, session):
        """Resolve the Bid Document / RFP download links from a tendersfullview page.
        Server-side only (the phone just hits our /api/doc proxy). Returns {"bid": url, "rfp": url}."""
        docs = {"bid": "", "rfp": ""}
        try:
            d = session.get(detail_url, headers=UA, timeout=20)
            links = re.findall(r'<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', d.text, re.S | re.I)
            for href, label in links:
                text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", label)).strip().lower()
                h = href.strip()
                if not h or h.startswith(("#", "javascript")):
                    continue
                if h.startswith("/"):
                    h = "https://eprocure.gov.in" + h
                # skip the portal's own generic pages; keep per-tender files only
                if re.search(r"(?i)downloaddisp|standard_bidding|helpdoc|rulesandproc|certificate/|eprocure\.gov\.in/cppp/[a-z_]+$", h):
                    continue
                is_doc = re.search(r"(?i)\.(pdf|rar|zip|docx?|xlsx?)(\?|$)", h) or \
                    re.search(r"(?i)getbiddocs|biddoc|tenderdoc|tender\s*doc|download", h)
                if not is_doc:
                    continue
                if re.search(r"(?i)\brfp\b|request\s*for\s*proposal|\batc\b|scope|technical|\bnit\b|notice inviting", text + " " + h):
                    docs["rfp"] = docs["rfp"] or h
                else:
                    docs["bid"] = docs["bid"] or h
        except Exception:
            pass
        return docs

    searched, failed, skipped, reached = 0, [], 0, 0  # failed: (keyword, (outcome, reason, message))
    bad_dates, matched = 0, {}  # dates that could not be read (stored as ""); rows per keyword that contain it
    # CPPP not reachable at all (connection reset, timeout, TLS): after this many such failures in a row, with no page
    # loaded in between, the remaining keywords are recorded as not searched instead of each trying max_retries
    # times. On 2026-11-30 every connection was reset and the 15 keywords took 21 minutes of the PC's run.
    unreachable_after = max(1, int(c.get("unreachable_after", 3)))
    net_fails, unreachable = 0, False
    # CPPP showing its maintenance notice (from 2026-12-05 every address forwards to it, and the search page answers
    # 404): the remaining keywords are recorded as not searched, and the next run tries again
    maintenance, probed = False, {}
    for kw_idx, kw in enumerate(keywords):
        if deadline_ts and time.time() > deadline_ts:
            progress("CPPP: time budget reached", kw_idx / max(len(keywords), 1))
            skipped = len(keywords) - kw_idx
            break
        progress(f"CPPP: '{kw}'", kw_idx / max(len(keywords), 1))
        fail, accepted, solver_broken, no_answer = None, False, False, 0

        for attempt in range(max_retries):
            if deadline_ts and time.time() > deadline_ts:
                break
            try:
                session = requests.Session()
                session.verify = True

                url = CPPP_URL
                r = session.get(url, headers=UA, timeout=15)
                net_fails = 0  # the portal answered
                form = cppp_form(r.text)
                if not form:
                    fail = (cppp_maintenance(session, r, probed) or http_failure(r)
                            or ("INTEGRATION_ERROR", "no_search_form",
                                "the CPPP search form was not found (site changed or a check page)"
                                + _save_diagnostic("cppp_last_unexpected.html", r.text)))
                    maintenance = fail[1] == "maintenance"
                    break

                img_r = session.get(form["image"], headers=UA, timeout=10)

                try:
                    # CPPP validates the answer CASE-SENSITIVELY (portal change 2026-10): it renders the code
                    # in uppercase, our model answers lowercase - submit uppercase
                    answer, confidence = solve_captcha(img_r.content, session)
                    captcha_text = (answer or "").strip().upper()
                except Exception as e:
                    fail = ("CAPTCHA_UNAVAILABLE", "solver_unavailable",
                            f"the CAPTCHA solver failed: {type(e).__name__}: {e}")
                    solver_broken = True
                    break

                if not captcha_text:
                    fail = ("CAPTCHA_UNAVAILABLE", "solver_unavailable", "the CAPTCHA solver gave no answer")
                    no_answer += 1
                    if no_answer >= 3:  # the solver is down: stop instead of fetching more CAPTCHAs from the portal
                        solver_broken = True
                        break
                    time.sleep(2)
                    continue
                problem = answer_problem(captcha_text, answer_len, confidence, min_conf)
                if problem:  # an answer that cannot be right is not sent: fetch a new CAPTCHA (CPPP-6, CML-3)
                    fail = ("CAPTCHA_UNAVAILABLE", "low_confidence", f"answer not submitted: {problem}")
                    time.sleep(2)
                    continue

                payload = {
                    "s_keyword": kw,
                    "s_state": "",
                    "s_prod_type": "",
                    "captcha_sid": form["captcha_sid"],
                    "captcha_token": form["captcha_token"],
                    "captcha_response": captcha_text,
                    "form_build_id": form["form_build_id"],
                    "form_id": form["form_id"],
                    "op": "Search"
                }

                res = session.post(url, data=payload, headers=UA, timeout=15)
                if "the answer you entered for the captcha was not correct" in res.text.lower() or "math question" in res.text.lower():
                    fail = ("CAPTCHA_UNAVAILABLE", "captcha_rejected", "CPPP rejected the CAPTCHA answer")
                    post_label(img_r.content, captcha_text, confidence, "portal_rejected", kw)
                    time.sleep(2)
                    continue
                hit = http_failure(res)
                if hit:  # an error page is not an accepted search, and its CAPTCHA answer is not a verified label
                    fail = hit[:2] + (f"the CPPP search answered {hit[2]}",)
                    break

                note = _save_diagnostic("cppp_last_results.html", res.text)  # PC only: the page to build a fixture from
                found, rows = cppp_results_table(res.text)
                if not (found or rows or NO_RECORDS.search(res.text)):
                    # neither a results table nor a "no records" message: not a verified search (CPPP-5)
                    fail = ("INTEGRATION_ERROR", "unexpected_answer",
                            "the CPPP answer has no results table and no 'no records' message" + note)
                    break

                # the portal answered with a results page, so (image, captcha_text) is a portal-verified label
                post_label(img_r.content, captcha_text, confidence, "portal_accepted", kw)

                for row in rows:
                    cols, hrefs = [c["text"] for c in row], [h for c in row for h in c["hrefs"]]
                    if len(cols) < 6:
                        continue
                    published, deadline = dates.parse_date(cols[1]), dates.parse_date(cols[2])
                    bad_dates += (bool(cols[1].strip()) and not published) + (bool(cols[2].strip()) and not deadline)
                    title_ref = cols[4]
                    auth = cols[5] or "CPPP"

                    tid_match = re.search(r'(202\d_[A-Z0-9_]+)', title_ref)
                    tid = tid_match.group(1) if tid_match else hashlib.md5(title_ref.encode()).hexdigest()[:12]
                    tid = f"cppp:{tid}"

                    # the row links to the per-tender detail page; resolve document links there (server-side)
                    link = CPPP_URL
                    docs = {"bid": "", "rfp": ""}
                    detail = next((h for h in hrefs if "tendersfullview" in h or "tenderdetails" in h), "")
                    # skip known duplicates and skip detail scans once the time budget is out
                    if tid in {o["id"] for o in out}:
                        continue
                    if detail and fetch_details and (not deadline_ts or time.time() < deadline_ts):
                        if detail.startswith("/"):
                            detail = "https://eprocure.gov.in" + detail
                        link = detail
                        docs = tender_docs(detail, session)
                    elif detail:
                        link = detail if detail.startswith("http") else "https://eprocure.gov.in" + detail

                    out.append({
                        "id": tid,
                        "source": "CPPP",
                        "title": title_ref[:220],
                        "authority": auth[:120],
                        "reference": tid.split(":", 1)[1],
                        "scope": "",  # the keyword is not tender content (CPPP-3); see cppp_keyword_check()
                        "published": published,
                        "deadline": deadline,
                        "deadline_at": lifecycle.deadline_at(deadline, cols[2]),
                        "link": link,
                        "docs": json.dumps(docs) if (docs["bid"] or docs["rfp"]) else "",
                        "status": "open"
                    })
                    matched[kw] = matched.get(kw, 0) + keyword_in(kw, title_ref)
                accepted = True
                break
            except Exception as e:
                fail = failure_of(e)
                if fail[0] in ("NETWORK_FAILURE", "TIMEOUT") and fail[1] in ("connection", "tls", ""):
                    net_fails += 1
                    if net_fails >= unreachable_after:
                        unreachable = True
                        break

            time.sleep(2)

        if accepted:
            searched += 1
            reached += 1
        elif fail:
            failed.append((kw, fail))
            reached += 1
        else:  # the budget ran out before this keyword's first attempt
            skipped = len(keywords) - kw_idx
            break
        if solver_broken:  # every later keyword would fail the same way: record them, do not search them
            failed += [(k, ("CAPTCHA_UNAVAILABLE", "solver_unavailable", f"not searched: {fail[2]}"))
                       for k in keywords[kw_idx + 1:]]
            break
        if unreachable:  # the same for a portal that cannot be reached: the next run tries again
            failed += [(k, (fail[0], fail[1], f"not searched: CPPP could not be reached ({fail[2][:160]})"))
                       for k in keywords[kw_idx + 1:]]
            break
        if maintenance:  # and for a portal under maintenance
            failed += [(k, (fail[0], fail[1], f"not searched: {fail[2][:300]}")) for k in keywords[kw_idx + 1:]]
            break
    if deadline_ts and isinstance(cursor, dict) and keywords:
        cursor.update(start=start, next=(start + max(reached, 1)) % len(keywords))
    if bad_dates:
        progress(f"CPPP: {bad_dates} dates could not be read and were left empty", 1.0)
    result = run_result(out, searched, failed, skipped, what="CPPP keyword searches")
    note = cppp_keyword_check(out, matched)
    if note:  # the rows do not contain their keywords: the search field may not be applied (CPPP-2)
        prior = getattr(result, "error", "")
        result = Partial(result, (prior + "; " if prior else "") + note,
                         reason="partial" if getattr(result, "reason", "") == "partial" else "unfiltered")
    return result


# ---------------------------------------------------------------- notifications and deadlines
SERVERLESS = bool(os.environ.get("VERCEL") or os.environ.get("AWS_LAMBDA_FUNCTION_NAME"))


def telegram_settings(cfg):
    """Bot token / chat id: environment variables first (keeps the token out of files), then config.toml."""
    n = cfg.get("notify", {})
    token = os.environ.get("TENDER_TELEGRAM_TOKEN") or n.get("telegram_bot_token", "")
    chat = os.environ.get("TENDER_TELEGRAM_CHAT_ID") or str(n.get("telegram_chat_id", "")).strip()
    return token, chat


VAPID_PRIVATE = os.environ.get("VAPID_PRIVATE_KEY", "")  # base64url DER key; public half in VAPID_PUBLIC_KEY
VAPID_PUBLIC = os.environ.get("VAPID_PUBLIC_KEY", "")
VAPID_SUBJECT = os.environ.get("VAPID_SUBJECT", "https://tender-radar-tau.vercel.app")


def send_push(con, title, body, url="/", device=None, link="", tag=""):
    """Web push to every subscribed phone/browser (works with the app closed), or only to one device type
    (e.g. "Android"). Expired subscriptions are removed. url: the place in the app a tap opens; link: the official
    notice, a button of its own on the alert; tag: a later alert about a tender takes the place of the earlier."""
    subs = con.execute("SELECT endpoint, sub FROM push_sub" + (" WHERE device=?" if device else ""),
                       (device,) if device else ()).fetchall()
    if not subs:
        return []
    from pywebpush import WebPushException, webpush
    payload = json.dumps({"title": title, "body": body[:1500], "url": url,
                          **({"link": link} if link else {}), **({"tag": tag} if tag else {})})
    sent, failed, gone = 0, [], []
    for row in subs:
        try:
            webpush(json.loads(row["sub"]), payload, vapid_private_key=VAPID_PRIVATE,
                    vapid_claims={"sub": VAPID_SUBJECT}, ttl=24 * 3600, timeout=15)
            sent += 1
        except WebPushException as e:
            code = getattr(e.response, "status_code", None)
            if code in (404, 410):
                gone.append(row["endpoint"])  # the device unsubscribed or the app was removed
            else:
                failed.append(f"HTTP {code}" if code else type(e).__name__)
        except Exception as e:
            failed.append(type(e).__name__)
    if gone:
        con.executemany("DELETE FROM push_sub WHERE endpoint=?", [(g,) for g in gone])
        con.commit()
    if not sent and not failed:
        return []
    return [("push", not failed, f"{sent} sent, {len(failed)} failed: {', '.join(failed[:3])}" if failed else "")]


def notify(cfg, title, body, con=None, desktop=None, telegram=None, push=None, url="/", link="", tag=""):
    """Send desktop, Telegram and phone push notifications and log the outcome. Returns [(channel, ok, error)].

    Every alert is always written to the in-app list (channel "app") so the notification is never lost when
    an external channel is not configured or a phone has not subscribed yet. tag: the tender the alert is about; the
    list keeps it in the last line, "[tender: <id>]", and the page shows that tender (readAlerts)."""
    ncfg = cfg.get("notify", {})
    results = [("app", True, "")]
    if (ncfg.get("desktop", True) if desktop is None else desktop) and not SERVERLESS:
        try:
            from win11toast import notify as _toast
            _toast(title, body, app_id="Tender Radar")
            results.append(("desktop", True, ""))
        except ImportError:
            results.append(("desktop", False, "win11toast not installed (pip install win11toast)"))
        except Exception as e:
            results.append(("desktop", False, f"{type(e).__name__}: {e}"))
    token, chat = telegram_settings(cfg)
    if token and chat and (telegram is None or telegram):
        try:
            r = requests.post(f"https://api.telegram.org/bot{token}/sendMessage", timeout=20,
                              data={"chat_id": chat, "text": f"<b>{html.escape(title)}</b>\n{html.escape(body)}"
                                                             + (f"\n{html.escape(link)}" if link else ""),
                                    "parse_mode": "HTML", "disable_web_page_preview": "true"})
            ok = bool(r.ok and r.json().get("ok", False))
            results.append(("telegram", ok, "" if ok else f"HTTP {r.status_code}: {r.text[:120]}"))
        except Exception as e:
            results.append(("telegram", False, type(e).__name__))
    own = con is None
    con = con or db()
    if VAPID_PRIVATE and (push is None or push):
        try:
            results += send_push(con, title, body, url=url, link=link, tag=tag)
        except Exception as e:  # a push failure must not stop the inbox entry or the rest of the run's alerts
            results.append(("push", False, f"{type(e).__name__}: {e}"[:160]))
    try:
        for ch, ok, err in results:
            text = (body if ok else f"{body}\n[failed: {err}]")[:8000]
            con.execute("INSERT INTO notify_log (at, channel, title, body, ok) VALUES (?, ?, ?, ?, ?)",
                        (time.time(), ch, title, f"{text}\n[tender: {tag}]" if tag and ch == "app" else text, 1 if ok else 0))
        con.commit()
    finally:
        if own:
            con.close()
    return results


PUSH_BODY_LIMIT = 1400  # send_push cuts a body at 1,500 characters; Telegram allows 4,096
ALERT_PENDING_KEY = "alert_pending"  # meta: {"run": {id: at}, "push": {id: at}} - new tenders not yet alerted
ALERT_PENDING_DAYS = 3  # a tender found longer ago than this is no longer news
ALERT_PENDING_MAX = 3000


def pending_new(con, now=None):
    """New tenders still waiting for their new-bid alert: {"run": [ids found by a refresh here], "push": [ids the PC
    sent to this app]}. Until 2026-12-24 the list lived only in the running refresh, so a run that was stopped after
    it had stored its rows never alerted them."""
    now = now or time.time()
    raw = _meta_json(con, ALERT_PENDING_KEY, {})
    out = {}
    for origin in ("run", "push"):
        d = raw.get(origin) if isinstance(raw, dict) else None
        out[origin] = [i for i, at in (d.items() if isinstance(d, dict) else [])
                       if isinstance(at, (int, float)) and now - at <= ALERT_PENDING_DAYS * 86400]
    return out


def add_pending_new(con, ids, origin="run", now=None):
    """Remember new tender ids until their alert is sent. The caller commits (with the rows themselves)."""
    ids = [i for i in ids if i]
    if not ids:
        return
    now = now or time.time()
    raw = _meta_json(con, ALERT_PENDING_KEY, {})
    raw = raw if isinstance(raw, dict) else {}
    d = raw.get(origin) if isinstance(raw.get(origin), dict) else {}
    d = {i: at for i, at in d.items() if isinstance(at, (int, float)) and now - at <= ALERT_PENDING_DAYS * 86400}
    for i in ids:
        d.setdefault(i, now)
    raw[origin] = dict(sorted(d.items(), key=lambda kv: kv[1])[-ALERT_PENDING_MAX:])
    con.execute("INSERT OR REPLACE INTO meta VALUES (?, ?)", (ALERT_PENDING_KEY, json.dumps(raw)))


def clear_pending_new(con, ids, origin="run"):
    raw = _meta_json(con, ALERT_PENDING_KEY, {})
    if not isinstance(raw, dict) or not isinstance(raw.get(origin), dict):
        return
    drop = set(ids)
    raw[origin] = {i: at for i, at in raw[origin].items() if i not in drop}
    con.execute("INSERT OR REPLACE INTO meta VALUES (?, ?)", (ALERT_PENDING_KEY, json.dumps(raw)))


ALERT_EACH = 5        # tenders that get an alert of their own in one go; any more share one list
ALERT_EACH_SECS = 30  # ... and so do the rest when the push service answers slowly: the cloud run has its save to do


def _notify_each(cfg, more, lines, con, ids, each, **channels):
    """One alert per tender, whose tap opens that tender in the app (owner, 2027-01-01: an alert when a tender opens or
    closes). each: (title, body, official link) beside lines and ids. Returns how many lines were delivered."""
    own, started, sent = len(each) if len(each) <= ALERT_EACH + 1 else ALERT_EACH, time.time(), 0
    for head, body, link in each[:own]:
        if sent and time.time() - started > ALERT_EACH_SECS:
            break
        notify(cfg, head, body, con=con, url=f"/#opp={urllib.parse.quote(ids[sent], safe='')}", link=link,
               tag=ids[sent], **channels)
        sent += 1
    left = len(each) - sent
    return sent + (_notify_chunks(cfg, f"{left} more {more}", lines[sent:], con, ids=ids[sent:], **channels) if left else 0)


def _notify_chunks(cfg, title, lines, con, size=20, max_lines=80, ids=None, each=None, more="tenders", **channels):
    """Send a digest in readable chunks; returns how many lines were delivered. With `each`, every tender gets an
    alert of its own instead (_notify_each) and only what is over its limit is sent as a digest.

    Today's rule shows the first max_lines lines and says how many more there are. With [notify] deliver_all on
    (plan Phase 6 item 4, after the manager's sign-off) every line is delivered, in chunks of at most `size` lines
    and PUSH_BODY_LIMIT characters, so nothing is cut. A tap on the phone alert opens the tender when the digest has
    one, else the alerts inbox (FE-17)."""
    if each:
        return _notify_each(cfg, more, lines, con, ids, each, **channels)
    lines = [ln for ln in lines if ln]
    if not lines:
        return 0
    deliver_all = bool((cfg.get("notify", {}) or {}).get("deliver_all", False))
    total = len(lines)
    shown = lines if deliver_all else lines[:max_lines]
    chunks, cur = [], []
    for ln in shown:
        if cur and (len(cur) >= size or (deliver_all and len("\n".join(cur + [ln])) > PUSH_BODY_LIMIT)):
            chunks.append(cur)
            cur = []
        cur.append(ln)
    if cur:
        chunks.append(cur)
    url = f"/#opp={urllib.parse.quote(ids[0], safe='')}" if ids and len(ids) == 1 else "/#inbox"
    for i, chunk in enumerate(chunks):
        suffix = f" ({i + 1}/{len(chunks)})" if len(chunks) > 1 else ""
        tail = ""
        if i == len(chunks) - 1 and total > len(shown):
            tail = f"\n...and {total - len(shown)} more - open Tender Radar for the full list."
        notify(cfg, title + suffix, "\n".join(chunk) + tail, con=con, url=url, **channels)
    return len(shown)


def alert_worthy(cfg, row):
    """Whether a tender may appear in alerts: not a sale or a notice (plan Phase 5 item 8), and not an overseas
    multilateral notice unless [notify] include_overseas is on (decision D17)."""
    r = dict(row)
    if r.get("id") in lifecycle.RETIRED_IDS or (r.get("kind") or "") in lifecycle.NON_TENDER_KINDS:
        return False
    if r.get("notice_type") and event_switches(cfg)["exclude_notices"]:
        return False  # a corrigendum, result or pre-bid notice is not a new opportunity (Phase 8)
    if (cfg.get("notify", {}) or {}).get("include_overseas", False):
        return True
    text = " ".join(str(r.get(k) or "") for k in ("title", "scope", "authority"))
    return not lifecycle.is_overseas(r.get("source") or "", r.get("location") or "", text)


# ---------------------------------------------------------------- alert policies (plan Phase 6)
# Who gets alerted. The default is P5 since the owner's instruction of 2026-12-05 ("unnecessary bids ... shouldn't be
# the case"): P1 sent every open tender, goods and works included (decision D9 had kept it until a sign-off).
# [notify] policy = "P1" restores it. Definitions as in engineering/baseline-2026-11-28/notes/changes.md (d).
POLICIES = ("P1", "P2", "P3", "P4", "P5")
DEFAULT_POLICY = "P5"
POLICY_TEXT = {
    "P1": "every open tender",
    "P2": "tenders scoring {min} or more",
    "P3": "tenders scoring {min} or more without a works or goods word",
    "P4": "tenders scoring {min} or more without a works or goods word, unless clearly consultancy",
    "P5": "tenders scoring {min} or more without a works or goods word unless clearly consultancy, plus World Bank "
          "consultancy (CS) and UNDP RFP notices that are not for goods",
}
GOODS_NEGATIVE = ["supply of", "supply and installation", "procurement of goods", "hardware", "printing", "books"]
P5_KINDS = {"CS", "RFP - Request for proposal"}
ALERT_COLUMNS = ("id,title,deadline,relevance,alerted_deadline,source,location,scope,authority,kind,first_seen,"
                 "notice_type,parent_id,link_rule,deadline_at,link")
REISSUE_RULES = ("reissue", "same", "stage")  # a row that repeats a procurement already seen (identity.relink)


def event_switches(cfg):
    """[notify.events] (plan Phase 8 item 5): exclude_notices, suppress_reissue, urgent_reduction. exclude_notices is on
    since the owner's word of 2027-01-01 (alerts when a tender opens or closes, "nothing else"): a corrigendum or a
    result is neither. The other two stay off until the manager signs off after the shadow counts."""
    e = ((cfg or {}).get("notify", {}) or {}).get("events", {}) or {}
    return {k: bool(e.get(k, k == "exclude_notices")) for k in ("exclude_notices", "suppress_reissue", "urgent_reduction")}


def policy_eligible(row, policy, min_rel=25):
    """Whether a tender passes an alert policy (P1..P5). Text is title + scope + authority, as scored."""
    if policy == "P1":
        return True
    r = dict(row)
    p2 = int(r.get("relevance") or 0) >= int(min_rel)
    if policy == "P2":
        return p2
    if policy == "P5" and scorer_version() == "v3":
        # what the page shows, no more. Judged again here: right after a change of rules a row may still carry the old
        # score, because a cloud run rescores the store in slices
        return p2 and practice.score_v3(*(r.get(k) or "" for k in ("title", "scope", "authority", "kind", "docs",
                                                                   "source")))[0] >= int(min_rel)
    text = scored_text(r.get("title"), r.get("scope"), r.get("authority")).lower()
    neg = _has(text, NEGATIVE)
    if policy == "P3":
        return p2 and not neg
    p4 = p2 and (not neg or _has(text, STRONG_CONSULTING))
    if policy == "P4":
        return p4
    return p4 or ((r.get("kind") or "") in P5_KINDS and not _has(text, GOODS_NEGATIVE))


def alert_policy(cfg, what="reminders"):
    """(policy, min_relevance) in force for "new" bids or "reminders". [notify] policy (default P5). Only with an
    explicit P1 do the legacy switches still apply: [notify] include_all = false (new bids) or [notify.deadlines]
    include_all = false (reminders) then means P2."""
    n = (cfg or {}).get("notify", {}) or {}
    d = n.get("deadlines", {}) or {}
    min_rel = int(d.get("min_relevance", 25))
    policy = str(n.get("policy", DEFAULT_POLICY)).strip().upper()
    if policy not in POLICIES:
        policy = DEFAULT_POLICY
    if policy == "P1" and not bool((n if what == "new" else d).get("include_all", True)):
        policy = "P2"
    return policy, min_rel


def policy_text(cfg, what="reminders"):
    policy, min_rel = alert_policy(cfg, what)
    if policy == "P5" and scorer_version() == "v3":
        return f"tenders in the six practice areas (scoring {min_rel} or more)"
    return POLICY_TEXT[policy].format(min=min_rel)


def select_new_bids(con, cfg, new_ids, policy=None):
    """The new tenders that get a new-bid alert: open, alert-worthy (alert_worthy) and passing the policy; closing
    soonest first. Shared by refresh(), the preview and the shadow log (plan Phase 6 item 1)."""
    if not new_ids:
        return []
    pol, min_rel = alert_policy(cfg, "new")
    pol = policy or pol
    rows = con.execute(f"SELECT {ALERT_COLUMNS} FROM opp WHERE id IN ({','.join('?' * len(new_ids))}) "
                       "AND status='open' ORDER BY (deadline=''), deadline, relevance DESC", list(new_ids)).fetchall()
    suppress = event_switches(cfg)["suppress_reissue"]
    return [r for r in rows if alert_worthy(cfg, r) and policy_eligible(r, pol, min_rel)
            and not (suppress and (r["link_rule"] or "") in REISSUE_RULES)]


def select_deadline_due(con, cfg, today=None, policy=None, honour_alerted=True):
    """[(days left, row, bucket)] for the deadline-reminder digest: open, alert-worthy, passing the policy, inside a
    days_before bucket and (honour_alerted) not yet reminded at that bucket. Shared by check_deadlines(), the preview
    and the shadow log (plan Phase 6 item 1)."""
    dcfg = (cfg or {}).get("notify", {}).get("deadlines", {}) or {}
    buckets = sorted(int(x) for x in dcfg.get("days_before", [7, 3, 1])) or [3]
    pol, min_rel = alert_policy(cfg)
    pol = policy or pol
    day = date.fromisoformat(today or today_ist())
    due = []
    for row in con.execute(f"SELECT {ALERT_COLUMNS} FROM opp WHERE status='open' AND deadline!=''").fetchall():
        if not alert_worthy(cfg, row) or not policy_eligible(row, pol, min_rel):
            continue
        try:
            left = (datetime.strptime(row["deadline"], "%Y-%m-%d").date() - day).days
        except ValueError:
            continue
        bucket = next((b for b in buckets if 0 <= left <= b), None)
        if bucket is None:
            continue
        if honour_alerted and row["alerted_deadline"] and bucket >= row["alerted_deadline"]:
            continue
        due.append((left, dict(row), bucket))
    due.sort(key=lambda x: (x[0], -int(x[1]["relevance"] or 0)))
    return due


_GEM_CATEGORY = re.compile(r"^(hiring of consultan(ts?|cy services?)|custom bid for services)\s*-\s*"
                           r"(([a-z/ ]+ )?based\s*-\s*)?", re.I)


def short_title(r):
    """The title as the page's lists show it: GeM's category words at the start are left out (listTitle)."""
    title = str(r["title"] or "")
    rest = _GEM_CATEGORY.sub("", title) if r["source"] == "GeM" else title
    return rest[:1].upper() + rest[1:] if len(rest) >= 12 else title


def _closing_words(r):
    """"Mon 4 Jan, 15:00" from a deadline (with the time when the portal gives one), or "" without a date."""
    try:
        d = date.fromisoformat(str(r["deadline"] or "")[:10])
    except ValueError:
        return ""
    at = str(r["deadline_at"] or "")
    return f"{d:%a} {d.day} {d:%b}" + (f", {at[11:16]}" if at[:10] == d.isoformat() and len(at) >= 16 else "")


def _alert_body(r):
    """(what an alert says under its title: the tender and who issued it, the tender's link)."""
    link = str(r["link"] or "").strip()
    who = ", ".join(x for x in (r["authority"] or r["source"], r["location"]) if x)
    return "\n".join(x for x in (short_title(r)[:180], who[:90]) if x), link if re.match(r"https?://", link, re.I) else ""


def new_alert(r):
    """(title, body, official link) of the alert for one new tender."""
    closes = _closing_words(r)
    return (f"New tender, closes {closes}" if closes else "New tender, closing date not given", *_alert_body(r))


def closing_alert(left, r):
    """(title, body, official link) of the closing reminder for one tender, `left` days before its deadline."""
    when = "today" if left == 0 else "tomorrow" if left == 1 else f"in {left} days"
    return (f"Closes {when}: {_closing_words(r)}", *_alert_body(r))


def _told_closing(con, cfg, rows, today=None):
    """A new-tender alert gives the closing date, so the reminder for the days-before step it is already in would say
    the same again within minutes: that step counts as done. The caller commits."""
    days = ((cfg or {}).get("notify", {}) or {}).get("deadlines", {}) or {}
    buckets = sorted(int(x) for x in days.get("days_before", [7, 3, 1])) or [3]
    day = date.fromisoformat(today or today_ist())
    for r in rows:
        try:
            left = (date.fromisoformat(str(r["deadline"] or "")[:10]) - day).days
        except ValueError:
            continue
        bucket = next((b for b in buckets if 0 <= left <= b), None)
        if bucket:
            con.execute("UPDATE opp SET alerted_deadline=? WHERE id=? AND (COALESCE(alerted_deadline, 0)=0 OR "
                        "alerted_deadline>?)", (bucket, r["id"], bucket))


def reminder_line(left, r):
    return f"{'TODAY' if left == 0 else str(left) + 'd'} | {r['deadline']} | {r['title'][:95]} ({r['relevance']})"


def new_bid_line(r):
    return f"{r['deadline'] or 'no date'} | {r['source']} | {r['title'][:95]} ({r['relevance']})"


def check_deadlines(cfg, con=None):
    """One reminder per threshold in [notify.deadlines] days_before (e.g. 7, 3 and 1 days out), sent as a digest.

    alerted_deadline stores the smallest threshold already reminded (0 = none) and resets when the deadline changes.
    Missed days are caught up: a tender 2 days out that was never reminded still gets the 3-day reminder.
    Who is included follows the alert policy (alert_policy; P5 by default, P1 = every open tender). With [notify]
    deliver_all on, every line is delivered and only delivered tenders count as reminded (plan Phase 6 item 4,
    off until the manager signs off: today the digest shows 80 lines and the rest count as reminded, CHG-1)."""
    dcfg = cfg.get("notify", {}).get("deadlines", {})
    if not dcfg.get("enabled", True):
        return 0
    own = con is None
    con = con or db()
    try:
        due = select_deadline_due(con, cfg)
        if not due:
            return 0
        urgent = any(left <= 1 for left, _, _ in due)
        shown = _notify_chunks(cfg, f"{'URGENT: ' if urgent else ''}{len(due)} tender deadline(s) approaching",
                               [reminder_line(left, r) for left, r, _ in due], con, ids=[r["id"] for _, r, _ in due],
                               each=[closing_alert(left, r) for left, r, _ in due], more="closing soon")
        marked = due[:shown] if (cfg.get("notify", {}) or {}).get("deliver_all", False) else due
        con.executemany("UPDATE opp SET alerted_deadline=? WHERE id=?", [(b, r["id"]) for _, r, b in marked])
        con.commit()
        return len(due)
    finally:
        if own:
            con.close()


def reductions_since(con, since):
    """Open tenders whose deadline was brought forward since `since` (opp_change "reduced"), soonest first."""
    return [dict(r) for r in con.execute(
        "SELECT o.id, o.title, o.deadline, o.source, o.relevance, c.old FROM opp_change c JOIN opp o ON o.id = c.opp_id "
        "WHERE c.event='reduced' AND c.at>=? AND o.status='open' GROUP BY o.id ORDER BY o.deadline", (since,))]


def event_shadow(con, cfg, new_ids, since=None):
    """What the [notify.events] switches would change in this run, with the switches as they are now treated as
    off: notices and repeats among the new-bid lines, notices among the reminders, and urgent reduction alerts."""
    off = {**(cfg or {}), "notify": {**((cfg or {}).get("notify", {}) or {}),
                                     "events": dict.fromkeys(event_switches(cfg), False)}}
    new = select_new_bids(con, off, new_ids)
    due = [r for _, r, _ in select_deadline_due(con, off)]
    return {"new_notices": sum(bool(r["notice_type"]) for r in new),
            "new_repeats": sum((r["link_rule"] or "") in REISSUE_RULES for r in new),
            "reminder_notices": sum(bool(r.get("notice_type")) for r in due),
            "reductions": len(reductions_since(con, since)) if since is not None else 0}


def record_shadow(con, cfg, new_ids, keep=60, since=None):
    """Before this run's alerts are sent: how many lines every policy would send (meta "notify_shadow", the last
    `keep` runs), for the week of side-by-side comparison before a policy switch (decision D9), and what the Phase 8
    event switches would change ("events"). Nothing is sent."""
    entry = {"at": time.time(), "policy": {"new": alert_policy(cfg, "new")[0], "reminders": alert_policy(cfg)[0]},
             "new": {p: len(select_new_bids(con, cfg, new_ids, p)) for p in POLICIES},
             "reminders": {p: len(select_deadline_due(con, cfg, policy=p)) for p in POLICIES},
             "events": event_shadow(con, cfg, new_ids, since)}
    row = con.execute("SELECT v FROM meta WHERE k='notify_shadow'").fetchone()
    try:
        hist = json.loads(row["v"]) if row else []
    except ValueError:
        hist = []
    hist = (hist if isinstance(hist, list) else [])[-(keep - 1):] + [entry]
    con.execute("INSERT OR REPLACE INTO meta VALUES ('notify_shadow', ?)", (json.dumps(hist),))
    return entry


def _doc_section(text, starts, stops=(), maxlen=700):
    """First matching section head from document text, cut at the next section."""
    low = text.lower()
    best = -1
    for s in starts:
        i = low.find(s)
        if i != -1 and (best == -1 or i < best):
            best = i
    if best == -1:
        return ""
    seg = text[best:best + maxlen + 400]
    end = len(seg)
    seglow = seg.lower()
    for s in stops:
        j = seglow.find(s, 40)
        if j != -1 and j < end:
            end = j
    seg = re.sub(r"\s+", " ", seg[:end].strip())
    return seg[:maxlen].strip()


def _doc_sentence(text, keywords, maxlen=400):
    low = text.lower()
    for kw in keywords:
        i = low.find(kw)
        if i == -1:
            continue
        a = max(0, text.rfind(". ", 0, i) + 2)
        b = text.find(". ", i)
        sent = text[a:b + 1 if b != -1 else i + maxlen].strip()
        sent = re.sub(r"\s+", " ", sent)
        if 40 <= len(sent) <= maxlen:
            return sent
    return ""


def _deadline_candidate(con, opp_id, pages, url, sha):
    """A deadline found in an RFP's text (dates.find_deadline), stored with its page and the words around it, and
    unconfirmed until a person confirms it in the drawer (plan Phase 7 item 8). It never sets the deadline itself."""
    for i, page in enumerate(pages, 1):
        found = dates.find_deadline(page)
        if not found or found < today_ist():
            continue
        m = dates.DEADLINE_WORDS.search(page)
        evidence = re.sub(r"\s+", " ", page[max(0, m.start() - 40):m.end() + 80] if m else "")[:240]
        con.execute("INSERT OR IGNORE INTO deadline_candidate (opp_id, value, page, evidence, source_url, sha256, "
                    "found_at, state) VALUES (?,?,?,?,?,?,?, 'unconfirmed')", (opp_id, found, i, evidence, url, sha, time.time()))
        return found
    return ""


def deadline_candidates(con, opp_id=None):
    """Unconfirmed deadlines found in documents: {opp_id: row} (or the rows of one tender)."""
    if opp_id:
        return [dict(r) for r in con.execute("SELECT * FROM deadline_candidate WHERE opp_id=? ORDER BY found_at DESC", (opp_id,))]
    return {r["opp_id"]: dict(r) for r in con.execute("SELECT * FROM deadline_candidate WHERE state='unconfirmed'")}


def decide_candidate(con, opp_id, value, accept, actor="pc"):
    """Confirm (the deadline becomes a manual value, with its page as the reason) or reject a deadline candidate."""
    row = con.execute("SELECT * FROM deadline_candidate WHERE opp_id=? AND value=?", (opp_id, value)).fetchone()
    if row is None:
        raise ValueError("no such deadline candidate")
    if accept:
        set_override(con, opp_id, {"deadline": value}, f"found in the document, page {row['page']}", actor)
    con.execute("UPDATE deadline_candidate SET state=? WHERE opp_id=? AND value=?",
                ("confirmed" if accept else "rejected", opp_id, value))


ENRICH_BASE_DAYS = 7  # a document is read again after a week (DOC-8)
ENRICH_MAX_DAYS = 56  # then the wait doubles while nothing new comes of it: 14, 28, 56 days (SRC-23)


def _enrich_due(con, opp_id, url, now):
    """True when the document may be read (again): its attempt's next_due has passed. A document read before
    migration 8 has no attempt row yet and keeps the DOC-8 week through docversions.recently_checked()."""
    row = con.execute("SELECT next_due FROM enrich_attempt WHERE opp_id=? AND url=?", (opp_id, url)).fetchone()
    if row is not None:
        return float(row[0] or 0) <= now
    return not docversions.recently_checked(con, opp_id, url, now=now)


def _enrich_note(con, opp_id, url, result, now=None, reset=False):
    """Record one enrichment attempt (success or failure) and when to try next: ENRICH_BASE_DAYS after the first
    try, doubling up to ENRICH_MAX_DAYS while the document gives nothing new. reset=True (a new version was captured,
    or fields were filled) starts the wait at a week again."""
    now = time.time() if now is None else now
    row = con.execute("SELECT attempts FROM enrich_attempt WHERE opp_id=? AND url=?", (opp_id, url)).fetchone()
    n = 1 if reset or row is None else int(row[0] or 0) + 1
    days = min(ENRICH_BASE_DAYS * 2 ** min(max(n - 1, 0), 4), ENRICH_MAX_DAYS)
    con.execute("INSERT OR REPLACE INTO enrich_attempt (opp_id, url, attempts, last_at, next_due, last_result) "
                "VALUES (?,?,?,?,?,?)", (opp_id, url, n, now, now + days * 86400, str(result)[:60]))
    con.commit()


def enrich_from_docs(progress=lambda m, f: None, cfg=None):
    """Fill empty eligibility/JV/scope from the captured RFP/bid PDFs.

    Downloads each document (<=8MB, text layer only), extracts the qualifying-
    requirements / scope-of-work sections and stores concise excerpts. Rows
    already filled are skipped, so each run covers new ground. Caps per run.
    A document is tried again after a week (DOC-8); attempts, failures included, are recorded in enrich_attempt and
    the wait doubles (up to 8 weeks) while nothing new comes of the file (SRC-23).
    """
    cfg = cfg or {}
    serverless = bool(os.environ.get("VERCEL") or os.environ.get("AWS_LAMBDA_FUNCTION_NAME"))
    cap = 4 if serverless else 12
    try:
        from pypdf import PdfReader
    except ImportError:
        return []
    import io as _io
    import docfetch
    con = db()
    now = time.time()
    rows = con.execute(
        "SELECT id, title, scope, eligibility, jv, docs, deadline FROM opp WHERE status='open' "
        "AND docs<>'' AND docs<>'{}' AND (eligibility='' OR jv='' OR deadline='') "
        "ORDER BY relevance DESC").fetchall()
    picked, gate = [], GEM_GATE or GemGate()
    no_gem = lambda: gate.closed or gate.failures  # a failure a moment ago asks for a longer wait than these extras are worth
    for r in rows:
        docs = docversions.parse(r["docs"])
        role = "rfp" if docs.get("rfp") else "bid"
        url = docs.get(role) or ""
        if url and not ("gem.gov.in/" in url and no_gem()) and _enrich_due(con, r["id"], url, now):
            picked.append((r, role, url))
        if len(picked) >= cap:
            break
    done = []
    for n, (r, role, url) in enumerate(picked):
        if RUN_END and time.time() > RUN_END - LATE_LEAVES:
            break
        gem = "gem.gov.in/" in url
        if gem and no_gem():
            continue
        time.sleep(GEM_PACE if n or gem else 0)
        progress(f"Enriching {r['id']}", n / max(len(picked), 1))
        fresh = False  # a new document version was captured on this try
        try:
            # through docfetch: allowlisted hosts and a public address on every redirect, like /api/doc (SEC)
            got = docfetch.fetch(url, cfg, serverless=SERVERLESS, verify=__import__("tls").verify_for)
            if got[0] != "file":
                _enrich_note(con, r["id"], url, "too large for this run")
                continue
            body = got[1]
            did = docversions.doc_id(con, r["id"], role, url)
            _ver, fresh = docversions.add_version(con, did, hashlib.sha256(body).hexdigest(), len(body), got[2],
                                                  final_url=got[4], validation="ok")
            con.commit()
            if len(body) < 5000 or len(body) > 8 * 1024 * 1024 or body[:5] != b"%PDF-":
                _enrich_note(con, r["id"], url, "not a readable PDF", reset=fresh)
                continue
            rd = PdfReader(_io.BytesIO(body))
            pages = [(p.extract_text() or "") for p in rd.pages[:15]]
            text = "\n".join(pages)
            if len(text.strip()) < 500:
                _enrich_note(con, r["id"], url, "no text layer", reset=fresh)
                continue
            if not (r["deadline"] or "").strip():
                _deadline_candidate(con, r["id"], pages, url, hashlib.sha256(body).hexdigest())
                con.commit()
            upd, vals = [], []
            if not (r["eligibility"] or "").strip():
                elig = _doc_section(text,
                    ["qualifying requirement", "pre-qualification criteria",
                     "prequalification criteria", "minimum eligibility criteria",
                     "eligibility criteria", "bidder should have", "bidder must have"],
                    ["instruction to bidder", "general condition", "scope of work",
                     "bid submission", "evaluation methodology", "complete set of bidding",
                     "e-tender portal", "digital signature", "enrol", "download",
                     "transfer of bidding"])
                if len(elig) > 120:
                    upd.append("eligibility=?")
                    vals.append(elig)
            if not (r["jv"] or "").strip():
                jv = _doc_sentence(text, ["consortium", "joint venture", "unincorporated joint"])
                if jv:
                    upd.append("jv=?")
                    vals.append("JV: " + jv if not jv.lower().startswith("jv") else jv)
            scope_now = (r["scope"] or "").strip()
            title_now = (r["title"] or "").strip()
            if (not scope_now or scope_now == title_now or len(scope_now) < 60):
                scope = _doc_section(text,
                    ["scope of work", "scope of contract", "scope of supply",
                     "description of work", "brief scope of work", "scope of services"],
                    ["eligibility", "qualifying requirement", "instruction to bidder",
                     "general condition", "payment terms"], maxlen=500)
                if len(scope) > 100:
                    upd.append("scope=?")
                    vals.append(scope)
            if upd:
                vals.append(r["id"])
                con.execute(f"UPDATE opp SET {', '.join(upd)} WHERE id=?", vals)
                con.commit()
                done.append(r["id"])
                _enrich_note(con, r["id"], url, "updated", reset=True)
            else:
                _enrich_note(con, r["id"], url, "nothing new", reset=fresh)
        except Exception as e:
            gate.closed = gate.closed or gem  # one failure is enough here: these files are an extra
            try:
                _enrich_note(con, r["id"], url, f"error: {type(e).__name__}", reset=fresh)
            except Exception:
                pass
    con.close()
    progress(f"Enriched {len(done)} notices from their documents", 1.0)
    return len(done)  # rows updated (refresh() records it as the step count)


def _money_fields(html):
    """EMD / tender value from a tender notice page. Returns (emd, value)."""
    import html as _h
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", _h.unescape(html or "")))
    emd = val = ""
    m = re.search(r"(?i)(?:EMD(?:\s*Cost)?|Earnest Money(?: Deposit)?)[^:\d₹]{0,20}:?\s*(?:Rs\.?|INR|₹)?\s*([\d,]+(?:\.\d{1,2})?)", text)
    if m and len(m.group(1)) >= 3:
        emd = "₹" + m.group(1)
    m = re.search(r"(?i)(?:Estimated (?:Cost|Value|Project Cost)|Tender (?:Cost|Value)|Project Cost)[^:\d₹]{0,30}:?\s*(?:Rs\.?|INR|₹)?\s*([\d,]+(?:\.\d{1,2})?)", text)
    if m and len(m.group(1)) >= 4:
        val = "₹" + m.group(1)
    return emd, val


MONEY_RETRY_DAYS = 14  # a notice page that was read for its EMD and value is not read again for this long


def enrich_money(progress=lambda m, f: None, cfg=None):
    """Fill empty EMD/value from tender notice pages (capped per run).

    Only a field that is empty is filled: a value already stored, or set by hand, is never replaced (until 2026-12-24
    a row with one of the two empty had both rewritten). A page that was read is not read again for MONEY_RETRY_DAYS
    (meta "money_tried"), so the cap is spent on new rows instead of on the same most relevant ones every run. Pages
    that cannot hold the fields are skipped: documents, the CPPP list page that every CPPP row links to, and GeM's bid
    pages (none of 8,223 stored GeM bids ever got a field from them)."""
    serverless = bool(os.environ.get("VERCEL") or os.environ.get("AWS_LAMBDA_FUNCTION_NAME"))
    cap = 8 if serverless else 20
    con = db()
    now = time.time()
    tried = _meta_json(con, "money_tried", {})
    tried = {i: at for i, at in (tried.items() if isinstance(tried, dict) else [])
             if isinstance(at, (int, float)) and now - at < MONEY_RETRY_DAYS * 86400}
    rows = [r for r in con.execute(
        "SELECT id, link, emd, value FROM opp WHERE status='open' AND link LIKE 'http%' AND link NOT LIKE "
        "'%/nicgep/app%' AND link NOT LIKE 'https://eprocure.gov.in/cppp/%' AND source IS NOT 'GeM' AND (emd='' OR value='') "
        "ORDER BY relevance DESC").fetchall()
        if r["id"] not in tried and not re.search(r"(?i)\.(pdf|zip|rar|docx?|xlsx?|jpe?g|png)(\?|#|$)", r["link"])]
    done = 0
    for n, r in enumerate(rows[:cap]):
        if RUN_END and time.time() > RUN_END - LATE_LEAVES:
            break
        time.sleep(1 if n else 0)
        progress(f"Money fields {r['id']}", n / max(len(rows[:cap]), 1))
        tried[r["id"]] = now
        try:
            t = requests.get(r["link"], headers=UA, timeout=25, verify=True).text
            emd, val = _money_fields(t)
            manual = {x[0] for x in con.execute("SELECT field FROM opp_override WHERE id=?", (r["id"],))}
            upd, vals = [], []
            if emd and not r["emd"] and "emd" not in manual:
                upd.append("emd=?")
                vals.append(emd)
            if val and not r["value"] and "value" not in manual:
                upd.append("value=?")
                vals.append(val)
            if upd:
                vals.append(r["id"])
                con.execute(f"UPDATE opp SET {', '.join(upd)} WHERE id=?", vals)
                con.commit()
                done += 1
        except Exception:
            continue
    con.execute("INSERT OR REPLACE INTO meta VALUES ('money_tried', ?)",
                (json.dumps(dict(sorted(tried.items(), key=lambda kv: kv[1])[-4000:])),))
    con.commit()
    con.close()
    progress(f"Money fields filled for {done} notices", 1.0)
    return done  # rows updated (refresh() records it as the step count)


def captcha_api_key(cfg):
    """The key the CAPTCHA solver server expects in X-API-Key (its API_KEY): the CAPTCHA_API_KEY environment
    variable, else config.local.toml [captcha] api_key, else config.toml [captcha] api_key; "" when none is set.
    Nothing here logs or returns the key anywhere else (SEC-12)."""
    key = os.environ.get("CAPTCHA_API_KEY", "").strip()
    if not key:
        local = os.path.join(HERE, "config.local.toml")
        if os.path.exists(local):
            try:
                with open(local, "rb") as f:
                    key = str((tomllib.load(f).get("captcha") or {}).get("api_key") or "").strip()
            except Exception:
                key = ""
    if not key:
        key = str(((cfg or {}).get("captcha") or {}).get("api_key") or "").strip()
    return key


def captcha_api_headers(cfg):
    """{"X-API-Key": key} for requests to the CAPTCHA solver, or {} without a key."""
    key = captcha_api_key(cfg)
    return {"X-API-Key": key} if key else {}


def push_settings(cfg):
    """(live_url, push_key) for the PC's pushes to production (plan 9.3, step 1). The key comes from the
    TENDER_PUSH_KEY environment variable, else config.local.toml [push].push_key (git- and Vercel-ignored), else
    config.toml as before. Nothing here logs or returns the key anywhere else."""
    push_cfg = (cfg or {}).get("push", {}) or {}
    live = (push_cfg.get("live_url") or "").strip()
    key = os.environ.get("TENDER_PUSH_KEY", "").strip()
    if not key:
        local = os.path.join(HERE, "config.local.toml")
        if os.path.exists(local):
            try:
                with open(local, "rb") as f:
                    key = str((tomllib.load(f).get("push") or {}).get("push_key") or "").strip()
            except Exception:
                key = ""
    if not key:
        key = str(push_cfg.get("push_key") or "").strip()
    return live, key


def push_health_to_live(con, cfg):
    """PC only: send this machine's source health to the live app (POST /api/push_health, plan Phase 2 item 12,
    REV-4), so the cloud dashboard also shows the sources only the PC fetches (GeP through a browser, the browser
    portals, GeM documents with a login). Does nothing when pushes are not set up. Raises on a failed push."""
    live_url, push_key = push_settings(cfg)
    if not live_url or not push_key:
        return 0
    rows = [health_view(r) for r in con.execute("SELECT * FROM source_health")]
    import urllib.request as _url
    req = _url.Request(live_url.rstrip("/") + "/api/push_health", data=json.dumps({"rows": rows}).encode(),
                       headers={"Content-Type": "application/json", "X-Push-Key": push_key})
    with _url.urlopen(req, timeout=60) as r:
        json.load(r)
    return len(rows)


def _post_json(url, payload, key, attempts=3, waits=(5, 20), sleep=None):
    """POST JSON to the live app with retries and backoff for failures that can pass (network, 5xx, 429). A refused
    key or a bad request raises at once: retrying would not change the answer."""
    import urllib.error
    import urllib.request as _url
    sleep = sleep or time.sleep
    last = None
    for attempt in range(attempts):
        try:
            req = _url.Request(url, data=json.dumps(payload).encode(),
                               headers={"Content-Type": "application/json", "X-Push-Key": key})
            with _url.urlopen(req, timeout=180) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code < 500 and e.code != 429:
                raise
            last = e
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
            last = e
        if attempt + 1 < attempts:
            sleep(waits[min(attempt, len(waits) - 1)])
    raise last


def _meta_json(con, key, default):
    row = con.execute("SELECT v FROM meta WHERE k=?", (key,)).fetchone()
    try:
        return json.loads(row[0]) if row else default
    except ValueError:
        return default


PUSH_BATCH = 500  # the live app takes at most 500 rows per request
SEEN_BATCH = 5000


def push_rows(con, cfg, since_run=None, full=False, sleep=None):
    """The one path from this PC to the live app (plan Phase 10 item 4, SYNC-19).

    Sends the rows that are new or changed since the last acknowledged push, and only the ids of rows seen again
    unchanged (the live app moves their last_seen, so its stale sweep stays right). Every [push] mirror_every_days
    (default 7), or with full=True, it sends the whole open book instead, as mirror_all did on every run. Each request
    is retried with backoff; the acknowledgement (meta push_state.ack) moves only when every request succeeded, so a
    failed run is simply resent by the next one (pushes are idempotent). Returns the totals, or None when no live app
    is configured."""
    if SERVERLESS:
        return None
    live_url, push_key = push_settings(cfg)
    if not live_url:
        return None
    if not push_key:
        raise RuntimeError("no push key configured (TENDER_PUSH_KEY, config.local.toml or config.toml [push])")
    pcfg = cfg.get("push", {}) or {}
    state = _meta_json(con, "push_state", {})
    ack, now = float(state.get("ack") or 0), time.time()
    every = float(pcfg.get("mirror_every_days", 7)) * 86400
    mirror = full or (bool(pcfg.get("mirror_all", True)) and now - float(state.get("mirror_at") or 0) >= every)
    # _seen/_changed: when this PC last saw and last changed the row. The live app keeps its own newer values and
    # its own last_seen when the PC's copy is older (a PC that was off for weeks used to overwrite both).
    cols = f"id,{','.join(FIELDS)},last_seen AS _seen,last_changed AS _changed"
    if mirror:
        rows = con.execute(f"SELECT {cols} FROM opp WHERE status='open' OR last_seen>=? ORDER BY last_seen DESC",
                           (now - 120 * 86400,)).fetchall()
        seen = []
    else:
        rows = con.execute(f"SELECT {cols} FROM opp WHERE first_seen>? OR last_changed>? ORDER BY last_seen DESC",
                           (ack, ack)).fetchall()
        seen = [r[0] for r in con.execute("SELECT id FROM opp WHERE last_seen>? AND first_seen<=? AND "
                                          "COALESCE(last_changed, 0)<=?", (ack, ack, ack))]
    items = [dict(r) for r in rows]
    totals = {"mode": "mirror" if mirror else "changes", "sent": 0, "seen": 0, "new": 0, "updated": 0,
              "unchanged": 0, "total": 0, "requests": 0}
    url = live_url.rstrip("/") + "/api/push_tenders"
    batches = [{"items": items[i:i + PUSH_BATCH]} for i in range(0, len(items), PUSH_BATCH)]
    for i in range(0, len(seen), SEEN_BATCH):
        if i // SEEN_BATCH < len(batches):
            batches[i // SEEN_BATCH]["seen"] = seen[i:i + SEEN_BATCH]
        else:
            batches.append({"items": [], "seen": seen[i:i + SEEN_BATCH]})
    for payload in batches:
        res = _post_json(url, payload, push_key, sleep=sleep)
        totals["requests"] += 1
        totals["sent"] += len(payload["items"])
        totals["seen"] += int(res.get("seen") or 0)
        for k in ("new", "updated", "unchanged"):
            totals[k] += int(res.get(k) or 0)
        totals["total"] = int(res.get("total") or totals["total"])
    state["ack"] = since_run if since_run is not None else now
    if mirror:
        state["mirror_at"] = now
    state["last"] = {**totals, "at": now}
    con.execute("INSERT OR REPLACE INTO meta VALUES ('push_state', ?)", (json.dumps(state),))
    con.commit()
    return totals


def mirror_all(con, cfg):
    """Push the complete local book of business to the live app now (the full form of push_rows)."""
    return push_rows(con, cfg, full=True) or {"sent": 0, "new": 0, "updated": 0, "unchanged": 0, "total": 0}


# ---------------------------------------------------------------- source health (plan Phase 2 items 1 and 4)
# The vocabulary and the pure bookkeeping (FAILURE_OUTCOMES, next_health, health_view, ...) live in outcomes.py and are
# imported at the top, so tenders.FAILURE_OUTCOMES and tenders.next_health keep working for existing callers.
GEM_SESSION = os.path.join(HERE, "gem_session.json")  # a saved GeM login (gem_login.py) enables the login pass
_HEALTH_COLUMNS = ("outcome", "count", "new", "error", "secs", "last_attempted", "last_successful",
                   "last_new_tender", "consecutive_failures", "consecutive_zero_results")


def captcha_automation(cfg):
    """Automated CAPTCHA solving for the NIC-GeP state portals: ON unless config.toml [captcha] automation is
    explicitly off. The owner decided on 2026-11-29 that automated solving is the purpose of the app (decision D7,
    revised). "off" pauses the CAPTCHA route, which then says so in the automation table; what needs no CAPTCHA is
    still read (CPPP's public lists, and the rebuilt state portals' public lists while [stategep] public is on)."""
    v = str(((cfg or {}).get("captcha", {}) or {}).get("automation", "on")).strip().lower()
    return v not in ("off", "false", "no", "0")


def save_health(con, rows):
    """Persist (name, record) pairs from next_health() into source_health, one UPSERT per row; the caller commits.

    Only these columns are written, so a column added later (by a migration or another phase) keeps its value.
    reason and ran (migration 2) are written when the table has them. On a table without a reason column the reason
    goes back to its Phase 1 place, a "[reason] " prefix of the error text, which outcomes.health_view() reads."""
    have = {r[1] for r in con.execute("PRAGMA table_info(source_health)")}
    cols = list(_HEALTH_COLUMNS) + [c for c in ("reason", "ran") if c in have]
    names = ", ".join(f'"{c}"' for c in ["name"] + cols)
    updates = ", ".join(f'"{c}"=excluded."{c}"' for c in cols)
    sql = (f"INSERT INTO source_health ({names}) VALUES ({', '.join('?' * (len(cols) + 1))}) "
           f"ON CONFLICT(name) DO UPDATE SET {updates}")
    for name, h in rows:
        rec = dict(h)
        rec["reason"] = str(rec.get("reason") or "")
        rec["ran"] = 1 if rec.get("ran", True) else 0
        if "reason" not in have and rec["reason"]:
            rec["error"] = f"[{rec['reason']}] {rec.get('error') or ''}"
        rec["error"] = str(rec.get("error") or "")[:300]
        con.execute(sql, [name] + [rec.get(c, 0) for c in cols])


# ---------------------------------------------------------------- slice rotation (plan Phase 2 item 6; SRC-4, SYNC-5)
# Serverless runs fetch a slice of the static portals, the GeP portals and the CPPP keywords. The slice used to start
# at the day of the year, so both cron runs of a day fetched the same slice and a portal was fetched on a few days in
# a row and then not for weeks. Now each run starts where the previous one stopped: meta "rotation" keeps one cursor
# per group, and a fetcher that rotates reports where the next run should start (cursor["next"]).
ROTATION_KEY = "rotation"
ROTATION_GROUPS = {"Static portals": "static", "State portals (GeP)": "gep", "CPPP": "cppp"}


def load_rotation(con):
    """{group: next start index} from meta (empty when there is none or it cannot be read)."""
    try:
        row = con.execute("SELECT v FROM meta WHERE k=?", (ROTATION_KEY,)).fetchone()
        data = json.loads(row[0]) if row else {}
        return {k: int(v) for k, v in data.items() if isinstance(v, (int, float))} if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_rotation(con, rotation):
    con.execute("INSERT OR REPLACE INTO meta VALUES (?, ?)", (ROTATION_KEY, json.dumps(rotation, sort_keys=True)))


def cppp_detailed_ids():
    """Ids of stored CPPP rows that already have their detail (a link to the publishing portal, a value or an EMD):
    fetch_cppp2 does not ask for those details again."""
    con = db()
    try:
        return {r[0] for r in con.execute(
            "SELECT id FROM opp WHERE source='CPPP' AND (value!='' OR emd!='' OR "
            "(link!='' AND link NOT LIKE 'https://eprocure.gov.in/cppp/%'))")}
    finally:
        con.close()


def cppp_ours(item):
    """Whether a row of CPPP's public lists is for one of the six areas (its keywords would miss some of them)."""
    return practice.score_v3(item.get("title") or "", "", item.get("authority") or "", "", "", "CPPP")[0] >= 25


def refresh_steps(cfg, cursors=None):
    """The refresh steps as (name, enabled, fn) tuples. Names are unique: they are keys in meta.last_refresh and
    source_health. fn(progress) returns opportunity dicts (a list or outcomes.Partial), or an int for steps that update
    stored rows in place. cursors: {group: cursor dict} for the rotating steps (see rotate_slice)."""
    cursors = cursors if cursors is not None else {}
    # with [captcha] automation off the GeP pass still reads the rebuilt portals' public lists (no CAPTCHA there) and
    # leaves the CAPTCHA route alone; the argument is only sent then
    gep_kw = {} if captcha_automation(cfg) else {"captcha": False}
    gem_on = cfg.get("gem", {}).get("enabled", True)
    steps = [
        ("World Bank", True, lambda p: fetch_worldbank(p, days=int(cfg.get("worldbank_days", 60)))),
        ("ADB", True, lambda p: fetch_adb(p, cfg)),
        ("UNDP", True, lambda p: fetch_undp(p, cfg)),
        ("GeM", gem_on, lambda p: fetch_gem_step(p, cfg, cursors.get("gem"))),
        ("GeM documents", gem_on, lambda p: fetch_gem_docs_public(p, cfg, alone=(cursors.get("gem") or {}).get("alone"))),
        ("Static portals", cfg.get("static", {}).get("enabled", True),
         lambda p: __import__("fetch_static").fetch_static_all(
             p, cfg, cursor=cursors.get("static"), **({"deadline": RUN_END} if SERVERLESS and RUN_END else {}))),
        # CPPP was rebuilt (seen 2026-12-24): its old search page with a CAPTCHA is gone (HTTP 404). The step now
        # reads the new site's public lists, which need no CAPTCHA and run the same on the PC and in the cloud
        # (fetch_cppp2.py). fetch_cppp() below is the retired fetcher for the old page.
        ("CPPP", cfg.get("cppp", {}).get("enabled", True),
         lambda p: __import__("fetch_cppp2").fetch_cppp_public(
             p, cfg, deadline_ts=(RUN_END or float("inf")) if SERVERLESS else None,
             known=cppp_detailed_ids(), **({"ours": cppp_ours} if scorer_version() == "v3" else {}))),
    ]
    if not SERVERLESS:
        # NIC GeP state portals: headless-browser + captcha-solver worker (local machine only)
        steps.append(("State portals (GeP)", bool(cfg.get("stategep", {}).get("portals")),
                      lambda p: __import__("fetch_stategep").fetch_stategep_all(p, cfg, cursor=cursors.get("gep"),
                                                                                **gep_kw)))
        # GeM bid documents (login-gated on GeM; needs a saved session via gem_login.py). It returns the number of
        # rows it updated, which is the step's count (DOC-9: the count used to be thrown away)
        steps.append(("GeM documents (login)", os.path.exists(GEM_SESSION),
                      lambda p: 0 if GEM_GATE.closed else __import__("fetch_gem_docs").fetch_gem_docs(p, cfg)))
    else:
        # NIC GeP state portals, serverless edition: plain-HTTP Tapestry flow +
        # bundled int8 GeP specialist (2 portals/run; local browser worker covers the rest)
        steps.append(("State portals (GeP)", bool(cfg.get("stategep", {}).get("portals")),
                      lambda p: __import__("fetch_stategep").fetch_stategep_serverless_all(
                          p, cfg, cursor=cursors.get("gep"), deadline=RUN_END, **gep_kw)))
    # Document enrichment: pull eligibility/scope/JV from captured RFP/bid PDFs into empty tab fields (capped per run;
    # filled rows are skipped next time). Without pypdf it is reported as not run, never as an empty success.
    steps.append(("Document enrichment", True,
                  lambda p: require_module("pypdf", "PDF text extraction") or enrich_from_docs(p, cfg)))
    # Money fields: EMD/value scraped from notice pages into empty tab fields
    steps.append(("Money fields", True, lambda p: enrich_money(p, cfg)))
    return steps


def _portal_runs(module):
    """The per-portal records a fetch module left in its LAST_RUN dict for this run ({} if it keeps none)."""
    runs = getattr(sys.modules.get(module), "LAST_RUN", None)
    return {k: v for k, v in runs.items() if isinstance(v, dict)} if isinstance(runs, dict) else {}


def _clear_portal_runs(module):
    """Empty a fetch module's LAST_RUN before its step, so a step that fails early never reports the last run's
    portals as this run's (warm serverless instances and the PC app keep module globals between refreshes)."""
    runs = getattr(sys.modules.get(module), "LAST_RUN", None)
    if isinstance(runs, dict):
        runs.clear()


def _portal_health_rows(prefix, runs, health, step_new):
    """source_health rows for one step's portals ('Static: bhel', ...), from the fetch module's LAST_RUN records.

    new is counted from each record's "ids" against the ids this step's upserts created. Returns (rows, failed,
    attempted): failed lists "key (reason)" for portals that ran and failed; portals that did not run (no browser
    here) are neither failures nor attempts."""
    rows, failed, attempted = [], [], 0
    for key, run in runs.items():
        name = f"{prefix}{key}"
        outcome, reason, ran = run.get("outcome") or "INTEGRATION_ERROR", run.get("reason") or "", run_ran(run)
        new = sum(1 for i in (run.get("ids") or ()) if i in step_new)
        rows.append((name, next_health(health.get(name), outcome, reason=reason, count=run.get("count", 0), new=new,
                                       error=run.get("error", ""), secs=run.get("secs", 0.0), ran=ran)))
        if ran:
            attempted += 1
            if outcome in FAILURE_OUTCOMES:
                failed.append(f"{key} ({reason or outcome.lower()})")
    return rows, failed, attempted


# ---------------------------------------------------------------- refresh
LATE_STEPS = ("Document enrichment", "Money fields")  # left out first when time is short
RUN_END = None  # during a budgeted refresh: when its steps must be done (CPPP and the cloud GeP pass stop there)
WRAP_SECS = 250  # serverless: the wrap-up (rescore, links) stops by run start + this, leaving time for alerts and the save
LATE_RESERVE = 60  # seconds a late step needs before the budget's end
LATE_LEAVES = 30  # ... and it starts no page or file in the last ones: each may take as long to answer


def refresh_budget(cfg):
    """Seconds a refresh may spend on its steps before the wrap-up (scores, links, alerts, the save), or None. Vercel
    stops a function at 300 s and a run stopped there loses everything, so serverless runs default to 190 s (220 s
    was not enough on 2026-11-30: the last step ran past it and the first full rescore did not fit);
    [refresh] budget_secs overrides it (0 = none)."""
    v = float(((cfg or {}).get("refresh", {}) or {}).get("budget_secs", 190 if SERVERLESS else 0) or 0)
    return v if v > 0 else None


def record_attempt(con, now=None):
    """meta last_refresh_attempt at the start of a run: when, and how many runs in a row have not finished (the
    scheduler backs off on them instead of retrying every minute, SYNC-13)."""
    now = now or time.time()
    prev = _meta_json(con, "last_refresh_attempt", {})
    done = _meta_json(con, "last_refresh", {})
    unfinished = float(prev.get("at") or 0) > float((done or {}).get("at") or 0)
    entry = {"at": now, "failures": int(prev.get("failures") or 0) + 1 if unfinished else 0,
             "error": prev.get("error", "") if unfinished else ""}
    con.execute("INSERT OR REPLACE INTO meta VALUES ('last_refresh_attempt', ?)", (json.dumps(entry),))
    con.commit()
    return entry


MESSAGE_ALWAYS = ("GeM", "CPPP")  # our main sources: the page names them whatever the failure was
CATCHUP_FULL_HOURS = 8  # a catch-up finding no completed run this recent reads every site: the daily run was missed


def unread_sources(last, health=None):
    """The sites the last run (its meta last_refresh record) could not read, for the page's message and the catch-up
    updates: [{name, at, last_ok, again}]. again: worth asking again in an hour or two (outcomes.is_passing, or the
    run had no time left for it). A site that refuses this server every day (ADB) is left to the Settings page. GeM
    counts as unread while one of its main words is due ("main_due": {word: last read}), whatever became of the others."""
    out = []
    for s in (last or {}).get("sources") or []:
        if not s.get("enabled") or s.get("role") != "discovery":
            continue
        failed, due = s.get("outcome") in FAILURE_OUTCOMES, s.get("main_due")
        left_out = (s.get("ran") is False and s.get("reason") == "budget") or (bool(due) and not failed)
        if due == {} or not (left_out or failed):
            continue
        again = (left_out or is_passing(s.get("outcome"), s.get("reason"))) and not s.get("refused")
        if again or s["name"] in MESSAGE_ALWAYS:
            out.append({"name": s["name"], "at": s.get("at") or last.get("at"), "again": again,
                        "last_ok": min((due or {"": 0}).values()) or ((health or {}).get(s["name"]) or {}).get("last_successful") or 0})
    return out


def catchup_plan(con, now=None):
    """What a catch-up update has to do: None (nothing), "all" (the daily run was missed) or the steps to read again."""
    last = _meta_json(con, "last_refresh", {}) or {}
    if (now or time.time()) - float(last.get("at") or 0) > CATCHUP_FULL_HOURS * 3600:
        return "all"
    names = [s["name"] for s in unread_sources(last) if s["again"]]
    gem = next((s for s in last.get("sources") or [] if s.get("name") == "GeM"), {})
    no = gem.get("refused") or (gem.get("outcome") in FAILURE_OUTCOMES and not is_passing(gem["outcome"], gem.get("reason")))
    if "GeM" not in names and "main_due" in gem and not no:  # nothing to tell, but are words or older pages left?
        lists = (_meta_json(con, GEM_LISTS_KEY, {}) or {}).get("words") or {}
        if gem_due(lists, now or time.time()) or gem_older(lists, now or time.time()):
            names.append("GeM")
    if "GeM" in names:
        names.append("GeM documents")  # the files of the bids it brings
    return names or None


def merge_catchup(last, run, names):
    """The daily run's record with a catch-up's results for `names` put in. "at" stays the daily run's time."""
    redone = {s["name"]: s for s in run["sources"]}
    a, b = last.get("summary") or {}, run["summary"]
    summary = {k: int(a.get(k) or 0) + int(b.get(k) or 0) for k in ("new", "updated", "unchanged")}
    summary["new_ids"] = list(dict.fromkeys((a.get("new_ids") or []) + b["new_ids"]))
    not_run = [n for n in last.get("not_run") or [] if n not in names] + run["not_run"]
    return {**last, "summary": summary,
            "sources": [redone.get(s["name"], s) for s in last.get("sources") or []],
            "errors": [e for e in last.get("errors") or [] if not e.startswith(tuple(f"{n}:" for n in names))] + run["errors"],
            "not_run": not_run, "partial": bool(not_run), "caught_up": {"at": run["at"], "names": list(names)}}


def refresh(progress=lambda msg, frac: None, notify_new=False, only=None, hold=False):
    """Fetch every automated source, store changes, re-score, close expired items and send reminders.

    only: a catch-up of the last run reads just these steps and puts their results into that run's record; reminders
    stay with the daily runs. hold: at night, new tenders are stored and their alert waits for the next daily run.

    Every enabled step, and every portal of a step that reports per portal, gets exactly one outcome (outcomes.py).
    meta.last_refresh.sources keeps one entry per step with name/enabled/ok/count/new/secs/error, plus outcome,
    reason, ran and role; source_health keeps the history per step and per portal (plan Phase 2 items 1 and 4).
    A Partial with reason "partial" is listed in errors; reason "budget" is not (serverless slices are by design)."""
    with closing(db()) as con:  # closed after a crash too: its open write would lock out this process's next run
        return _refresh(con, progress, notify_new, only, hold)


def _refresh(con, progress, notify_new, only, hold):
    cfg = load_config()
    run_started = time.time()
    if not only:
        record_attempt(con, run_started)
    budget = refresh_budget(cfg)
    budget_end = run_started + budget if budget else None
    wrap_end = run_started + WRAP_SECS if budget_end is not None else None
    over_budget, deferred = [], []
    global RUN_END, GEM_GATE
    RUN_END, GEM_GATE = budget_end, GemGate(closed=not cfg.get("gem", {}).get("enabled", True))
    summary, errors, sources, new_ids = {"new": 0, "updated": 0, "unchanged": 0}, [], [], []
    import tls
    tls.configure(cfg)
    # [notify] reminders_first (plan Phase 6 item 6, after the manager's sign-off): deadline reminders go out before
    # the portals are read, so a long or timed-out run cannot delay or drop them
    reminders_first = bool((cfg.get("notify", {}) or {}).get("reminders_first", False))
    if reminders_first and not only and not hold:
        try:
            check_deadlines(cfg, con)
        except Exception as e:
            errors.append(f"Notifications: {type(e).__name__}: {e}"[:200])
    automation = captcha_automation(cfg)
    rotation = load_rotation(con)
    cursors = {group: {"start": rotation.get(group, 0)} for group in ROTATION_GROUPS.values()}
    cursors["gem"] = {"alone": bool(only)}
    steps = refresh_steps(cfg, cursors)
    if only:
        steps = sorted((s for s in steps if s[0] in only), key=lambda s: s[0].startswith("GeM"))  # it takes what is left
    if budget_end is not None:
        # steps the budget left out last time go first this time (the late steps stay last), so a slow GeM or
        # static pass cannot keep CPPP and GeP from ever running in the cloud
        skipped_last = set((_meta_json(con, "last_refresh", {}) or {}).get("not_run") or []) - {"GeM documents"}  # after GeM
        steps = [s for _, s in sorted(enumerate(steps), key=lambda e: (e[1][0] in LATE_STEPS,
                                                                        e[1][0] not in skipped_last, e[0]))]
    # portals behind a CAPTCHA (plan decision D7). CPPP left this set on 2026-12-24: its public lists need none.
    # The GeP step leaves it too while [stategep] public is on: the pass then reads only the rebuilt portals' public
    # lists and records every other portal as switched off (fetch_stategep._pass, captcha=False).
    gated = set() if (cfg.get("stategep", {}) or {}).get("public", True) else {"State portals (GeP)"}
    try:
        health = {r["name"]: dict(r) for r in con.execute("SELECT * FROM source_health").fetchall()}
    except Exception:
        health = {}
    health_rows = []  # (name, record) persisted below: one per step that took part, plus one per portal

    for i, (name, enabled, fn) in enumerate(steps):
        rec = {"name": name, "enabled": bool(enabled), "ok": None, "count": 0, "new": 0, "error": "", "secs": 0.0,
               "outcome": None, "reason": "", "ran": False, "role": step_role(name), "at": time.time()}
        sources.append(rec)
        if not enabled:
            # switched off in config.toml: no outcome, and no source_health write, so its row keeps the last real run
            rec["reason"] = "disabled"
            continue
        if budget_end is not None:
            left = budget_end - time.time()
            took = float((health.get(name) or {}).get("secs") or 0)  # how long it took last time
            # the GeM steps stop by themselves: a catch-up that read for minutes must not keep them out of the daily run
            if left <= 0 or (name in LATE_STEPS and left < LATE_RESERVE) or (took > left + 15 and not name.startswith("GeM")):
                # by design, like a disabled step: no outcome and no source_health write; the next run tries again
                rec.update(reason="budget", ran=False,
                           error=f"Not run: this run's time budget ({budget:.0f} s) was used up; the next run tries again")
                over_budget.append(name)
                continue
        if name in gated and not automation:
            rec.update(ok=False, outcome="CAPTCHA_UNAVAILABLE", reason="switched_off",
                       error="Not searched: automated CAPTCHA solving is switched off ([captcha] automation in "
                             "config.toml). Check this portal by hand.")
            health_rows.append((name, next_health(health.get(name), "CAPTCHA_UNAVAILABLE", reason="switched_off",
                                                  error=rec["error"])))
            continue
        sub = lambda msg, f, i=i: progress(msg, (i + min(max(f, 0), 1)) / len(steps))
        group = PORTAL_GROUPS.get(name)  # (fetch module, row prefix) for the steps that report per portal
        if group:
            _clear_portal_runs(group[0])
        step_new, raised, read = set(), False, False
        t0 = time.time()
        try:
            result = fn(sub)
            read = True
            # an outcomes.Partial says why the run is incomplete; read it before "result or []" (an empty one is falsy)
            reason = str(getattr(result, "reason", "") or "")
            error = str(getattr(result, "error", "") or "")[:300]
            if isinstance(result, int):  # steps that update rows in place report how many they changed
                count, items = result, []
            else:
                items = result or []
                count = len(items)
            bad = []
            for it in items:
                try:
                    res = upsert(con, it)
                except (ValueError, TypeError) as e:  # half an emoji in its title: this one cannot be stored, the others can
                    bad.append(f"{it.get('id')}: {describe_exception(e)}")
                    continue
                summary[res] += 1
                if res == "new":
                    rec["new"] += 1
                    new_ids.append(it["id"])
                    step_new.add(it["id"])
            if notify_new:
                add_pending_new(con, step_new)  # in the same commit as the rows: a stopped run still alerts them
            con.commit()
            rec["count"] = count
            if bad:
                errors.append(f"{name}: {len(bad)} of {count} could not be stored, first {bad[0]}"[:300])
            outcome, ran = ("SUCCESS_WITH_RESULTS" if count > 0 else "SUCCESS_EMPTY"), True
            if reason in ("partial", "unfiltered") and error:  # "budget" is by design and stays off the banner
                errors.append(f"{name}: {error}")
        except Exception as e:
            raised = True
            outcome, reason = ("INTEGRATION_ERROR", "not_stored") if read else classify_exception(e)
            error = describe_exception(e)
            ran = ran_for(reason)
            errors.append(f"{name}: {error}")
        rec["secs"] = round(time.time() - t0, 1)
        if group:
            # per-portal outcomes left by the fetch module (plan items 1, 2.1-2.2): a failing portal is listed, never
            # hidden inside an "OK" step, and the step's own outcome follows its portals
            runs = _portal_runs(group[0])
            rows, failed, attempted = _portal_health_rows(group[1], runs, health, step_new)
            health_rows += rows
            if runs and not raised:
                outcome, reason, ran = aggregate_outcome(runs.values())
                if reason == "switched_off" and not ran and not error:  # no portal could be read without a CAPTCHA
                    error = next((r.get("error") for r in runs.values() if r.get("error")), "")
            if failed:
                errors.append(f"{name}: {len(failed)} of {attempted} failed: {', '.join(failed)}"[:300])
                error = error or errors[-1]
        rec.update(outcome=outcome, reason=reason, ran=ran, ok=outcome not in FAILURE_OUTCOMES, error=error)
        idle = name == "GeM" and cursors["gem"].get("asked") == [0, 0] and (cursors["gem"].get("report") or {}).get("older") == []
        if not idle:  # every GeM word was read today, so none was asked for: its row keeps the last real run
            health_rows.append((name, next_health(health.get(name), outcome, reason=reason, count=rec["count"],
                                                  new=rec["new"], error=error, secs=rec["secs"], ran=ran)))
        if name == "GeM" and "lists" in cursors["gem"] and reason != "not_stored":  # the words of lost bids stay due
            # what GeM still holds unread, how many bids it has for each word, how far they were read (GEM_LISTS_KEY)
            report, lists = cursors["gem"].pop("report", None), cursors["gem"].pop("lists")
            if report is not None:
                rec.update(unread=report.get("unread") or [], older=report.get("older") or [],
                           totals={w: e["total"] for w, e in sorted(lists["words"].items()) if "total" in e},
                           refused=bool(report.get("refused")))
            con.execute("INSERT OR REPLACE INTO meta VALUES (?, ?)", (GEM_LISTS_KEY, json.dumps(lists, sort_keys=True)))
        if name == "GeM" and any(cursors["gem"].get("asked") or ()):  # how GeM treats us, run by run
            drops = _meta_json(con, GEM_DROPS_KEY, {}) or {}
            drops[time.strftime("%Y-%m-%d %H:%MZ", time.gmtime(run_started))] = cursors["gem"]["asked"]
            rec["drops"] = dict(sorted(drops.items())[-30:])
            con.execute("INSERT OR REPLACE INTO meta VALUES (?, ?)", (GEM_DROPS_KEY, json.dumps(rec["drops"])))
        con.commit()  # "GeM documents" comes next and writes with a connection of its own
        rgroup = ROTATION_GROUPS.get(name)
        if rgroup and "next" in cursors[rgroup]:  # the fetcher rotated: the next run continues after this slice
            rotation[rgroup] = int(cursors[rgroup]["next"])

    gem = next((s for s in sources if s["name"] == "GeM" and s["enabled"]), None)
    if gem and scorer_version() == "v3":  # for unread_sources(): the main words that are due, and when each was last read
        words = (_meta_json(con, GEM_LISTS_KEY, {}) or {}).get("words") or {}
        gem["main_due"] = {w: (words.get(w) or {}).get("seen") or 0 for w in gem_due(words, gem["at"]) if w in GEM_MAIN}

    # Persist source health and the rotation cursors
    try:
        save_health(con, health_rows)
        save_rotation(con, rotation)
        con.commit()
    except Exception as e:
        errors.append(f"Source health persist: {type(e).__name__}: {e}"[:200])

    RUN_END = GEM_GATE = None
    progress("re-scoring and checking deadlines", 0.99)
    rescore_if_rules_changed(con, deadline=wrap_end - 20 if wrap_end else None)
    con.execute("UPDATE opp SET status='closed' WHERE status='open' AND deadline!='' AND deadline<?", (today_ist(),))
    sql, params = lifecycle.stale_sql(time.time())  # decision D11: unseen for 21 days on a fully read portal
    con.execute(sql, params)
    con.commit()
    try:
        if wrap_end is not None and time.time() > wrap_end - 15:
            deferred.append("notice links")  # the next run does them; the save must not be missed
        else:
            identity.relink(con)  # notice types, strong identifiers, links and flags (plan Phase 8)
            con.commit()
    except Exception as e:
        con.rollback()
        errors.append(f"Notice links: {type(e).__name__}: {e}"[:200])
    if not SERVERLESS:
        try:
            progress("sending changes to the live app", 0.995)
            push_rows(con, cfg, since_run=run_started)  # changes since the last acknowledged push; weekly in full
        except Exception as e:
            errors.append(f"Push to live: {type(e).__name__}: {e}"[:200])
    if not SERVERLESS:
        try:
            push_health_to_live(con, cfg)
        except Exception as e:
            errors.append(f"Health push to live: {type(e).__name__}: {e}"[:200])
    try:
        record_shadow(con, cfg, new_ids if notify_new else [], since=run_started)  # what every policy would send (D9)
        con.commit()
    except Exception as e:
        errors.append(f"Alert shadow log: {type(e).__name__}: {e}"[:200])
    try:
        if notify_new and not hold:  # held: they stay in pending_new
            # every new bid the alert policy lets through, closing soonest first: this run's, and any that an
            # earlier, stopped run stored without alerting
            waiting = pending_new(con)
            mine = list(dict.fromkeys(waiting["run"] + new_ids))
            latest = select_new_bids(con, cfg, mine)
            if latest:
                _notify_chunks(cfg, f"Tender Radar: {len(latest)} new bid{'s' if len(latest) != 1 else ''}",
                               [new_bid_line(h) for h in latest], con, ids=[h["id"] for h in latest],
                               each=[new_alert(h) for h in latest], more="new tenders")
                _told_closing(con, cfg, latest)
            clear_pending_new(con, mine)
            # tenders the PC sent here: the PC has already alerted on its own channels, but only this app knows
            # the phones (push_sub), so they get the phone alert and the in-app inbox entry, nothing else
            pushed = [i for i in waiting["push"] if i not in set(mine)]
            from_pc = select_new_bids(con, cfg, pushed)
            if from_pc:
                _notify_chunks(cfg, f"Tender Radar: {len(from_pc)} new bid{'s' if len(from_pc) != 1 else ''}",
                               [new_bid_line(h) for h in from_pc], con, ids=[h["id"] for h in from_pc],
                               each=[new_alert(h) for h in from_pc], more="new tenders", desktop=False, telegram=False)
                _told_closing(con, cfg, from_pc)
            clear_pending_new(con, pushed, "push")
            con.commit()
        if not reminders_first and not only and not hold:
            check_deadlines(cfg, con)
        if event_switches(cfg)["urgent_reduction"]:
            cut = reductions_since(con, run_started)
            if cut:
                _notify_chunks(cfg, f"URGENT: {len(cut)} deadline(s) brought forward",
                               [f"{r['old']} -> {r['deadline']} | {r['title'][:95]} ({r['relevance']})" for r in cut],
                               con, ids=[r["id"] for r in cut])
    except Exception as e:
        errors.append(f"Notifications: {type(e).__name__}: {e}")
    record = {"at": time.time(), "summary": {**summary, "new_ids": new_ids}, "errors": errors,
              "sources": sources, "partial": bool(over_budget), "not_run": over_budget, "deferred": deferred,
              "secs": round(time.time() - run_started, 1)}
    if only:
        record = merge_catchup(_meta_json(con, "last_refresh", {}) or {}, record, only)
    con.execute("INSERT OR REPLACE INTO meta VALUES ('last_refresh', ?)", (json.dumps(record),))
    con.commit()
    progress("done", 1.0)
    return summary, errors


def notify_preview(cfg, con=None, today=None, compare="P5", fresh=False):
    """What the alerts would contain under every policy, without sending anything (plan Phase 6 items 1 and 3).

    Reminders: the digest the next refresh would send on `today` (India date by default), honouring what was already
    reminded unless fresh. New bids: the last refresh's new tenders. compare: the policy whose lines are listed
    against the one in force (what it would drop and add). shadow: the per-run counts of the last runs."""
    own = con is None
    con = con or db()
    try:
        row = con.execute("SELECT v FROM meta WHERE k='last_refresh'").fetchone()
        try:
            last = json.loads(row["v"]) if row else {}
        except ValueError:
            last = {}
        new_ids = (last.get("summary") or {}).get("new_ids") or []
        cur_new, min_rel = alert_policy(cfg, "new")
        cur_rem, _ = alert_policy(cfg)
        compare = compare if compare in POLICIES else "P5"
        due_by, new_by, policies = {}, {}, {}
        for p in POLICIES:
            due_by[p] = select_deadline_due(con, cfg, today=today, policy=p, honour_alerted=not fresh)
            new_by[p] = select_new_bids(con, cfg, new_ids, p)
            buckets = {}
            for _, _, b in due_by[p]:
                buckets[str(b)] = buckets.get(str(b), 0) + 1
            policies[p] = {"text": POLICY_TEXT[p].format(min=min_rel), "reminders": len(due_by[p]),
                           "by_bucket": buckets, "new_bids": len(new_by[p])}
        rem_ids = {p: {r["id"] for _, r, _ in due_by[p]} for p in (cur_rem, compare)}
        new_ids_by = {p: {r["id"] for r in new_by[p]} for p in (cur_new, compare)}
        hist = con.execute("SELECT v FROM meta WHERE k='notify_shadow'").fetchone()
        try:
            shadow = json.loads(hist["v"])[-14:] if hist else []
        except ValueError:
            shadow = []
        return {
            "today": today or today_ist(), "min_relevance": min_rel, "honours_already_reminded": not fresh,
            "policy": {"new": cur_new, "reminders": cur_rem},
            "rule": {"new": policy_text(cfg, "new"), "reminders": policy_text(cfg)},
            "deliver_all": bool((cfg.get("notify", {}) or {}).get("deliver_all", False)), "max_lines": 80,
            "new_bids_from": last.get("at"), "policies": policies,
            "compare": {
                "policy": compare, "reminders_against": cur_rem, "new_against": cur_new,
                "reminders_dropped": [reminder_line(l, r) for l, r, _ in due_by[cur_rem] if r["id"] not in rem_ids[compare]][:50],
                "reminders_added": [reminder_line(l, r) for l, r, _ in due_by[compare] if r["id"] not in rem_ids[cur_rem]][:50],
                "reminders_kept": [reminder_line(l, r) for l, r, _ in due_by[compare] if r["id"] in rem_ids[cur_rem]][:50],
                "new_dropped": [new_bid_line(r) for r in new_by[cur_new] if r["id"] not in new_ids_by[compare]][:50],
                "new_added": [new_bid_line(r) for r in new_by[compare] if r["id"] not in new_ids_by[cur_new]][:50],
            },
            "shadow": shadow,
        }
    finally:
        if own:
            con.close()
