"""Tender opportunity tracker: sources, relevance scoring, storage and change tracking.

Automated, permitted sources only:
  * World Bank procurement notices for India - official public API (search.worldbank.org)
  * GeM public bid listing (bidplus.gem.gov.in/all-bids), keyword search - no login, no CAPTCHA
  * manual entries (for portals behind CAPTCHA / login, checked by a person)
Coverage panel lists every portal and how it is covered (api / alerts / manual).
"""
import hashlib
import html
import json
import os
import re
import sqlite3
import sys
import time
import tomllib
from datetime import date, datetime, timedelta

import requests
import urllib3

from docfetch import valid_doc_value  # module level: an import problem must fail loudly, never blank documents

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


def get_db_path():
    """Returns writable SQLite path: TENDER_DB if set (e.g. a persistent volume), else local / serverless default."""
    global DB_ORIGIN
    if os.environ.get("TENDER_DB"):
        return os.environ["TENDER_DB"]
    if os.environ.get("VERCEL") or os.environ.get("AWS_LAMBDA_FUNCTION_NAME"):
        tmp_db = SERVERLESS_DB
        if not os.path.exists(tmp_db):
            # cold start: the saved copy from the private Blob store, else the public seed snapshot (make_seed.py)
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


def _has(t, words):
    return any(re.search(rf"\b{re.escape(k)}\b", t) for k in words)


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


# ---------------------------------------------------------------- storage
FIELDS = ["source", "title", "authority", "reference", "scope", "location", "published", "deadline", "prebid",
          "value", "emd", "eligibility", "jv", "link", "docs", "kind", "status"]
TRACKED = ["title", "deadline", "prebid", "status", "value", "emd", "eligibility", "jv", "docs"]


def db():
    con = sqlite3.connect(get_db_path(), timeout=15)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")  # the dashboard can read while a refresh writes
    con.execute("""CREATE TABLE IF NOT EXISTS opp (
        id TEXT PRIMARY KEY, source TEXT, title TEXT, authority TEXT, reference TEXT, scope TEXT, location TEXT,
        published TEXT, deadline TEXT, prebid TEXT, value TEXT, emd TEXT, eligibility TEXT, jv TEXT, link TEXT,
        kind TEXT, status TEXT, relevance INTEGER, themes TEXT, flags TEXT, changes TEXT,
        first_seen REAL, last_seen REAL, last_changed REAL, reviewed_at REAL, notes TEXT, manual INTEGER DEFAULT 0)""")
    for col in ("alerted_deadline INTEGER DEFAULT 0", "starred INTEGER DEFAULT 0", "docs TEXT DEFAULT ''"):
        try:
            con.execute(f"ALTER TABLE opp ADD COLUMN {col}")
        except sqlite3.OperationalError:
            pass
    con.execute("CREATE TABLE IF NOT EXISTS portal_check (name TEXT PRIMARY KEY, checked_at REAL, note TEXT)")
    con.execute("CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT)")
    con.execute("""CREATE TABLE IF NOT EXISTS schedule (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        cron TEXT,
        enabled INTEGER DEFAULT 1,
        last_run REAL,
        next_run REAL,
        notify_telegram INTEGER DEFAULT 0,
        notify_desktop INTEGER DEFAULT 1,
        created_at REAL
    )""")
    con.execute("CREATE TABLE IF NOT EXISTS push_sub (endpoint TEXT PRIMARY KEY, sub TEXT, device TEXT, created REAL)")
    con.execute("""CREATE TABLE IF NOT EXISTS notify_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        at REAL,
        channel TEXT,
        title TEXT,
        body TEXT,
        ok INTEGER
    )""")
    con.execute("""CREATE TABLE IF NOT EXISTS source_health (
        name TEXT PRIMARY KEY,
        outcome TEXT,
        count INTEGER DEFAULT 0,
        new INTEGER DEFAULT 0,
        error TEXT DEFAULT '',
        secs REAL DEFAULT 0,
        last_attempted REAL DEFAULT 0,
        last_successful REAL DEFAULT 0,
        last_new_tender REAL DEFAULT 0,
        consecutive_failures INTEGER DEFAULT 0,
        consecutive_zero_results INTEGER DEFAULT 0
    )""")
    return con


FLAG_WORDS = {"corrigendum": "corrigendum", "addendum": "corrigendum", "amendment": "corrigendum",
              "extension": "extension", "extended": "extension", "cancel": "cancellation", "withdrawn": "cancellation",
              "re-tender": "re-tender", "retender": "re-tender"}


def upsert(con, item, now=None):
    now = now or time.time()
    item = {k: (item.get(k) or "") for k in FIELDS} | {"id": item["id"]}
    if item["link"] and not re.match(r"(?i)https?://", item["link"]):
        item["link"] = ""  # only web links (no javascript: etc.)
    try:
        _dj = json.loads(item["docs"]) if item["docs"] else {}
        if not isinstance(_dj, dict):
            item["docs"] = ""
        else:
            # documents may only be web links or the one bundled file (SEC-5): anything else is dropped here,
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
    text = " ".join(str(item[k]) for k in ("title", "scope", "authority"))
    rel, themes = score(text, item.get("kind", ""))
    rel = _rfp_boost(rel, item.get("docs", ""))
    flags = sorted({v for k, v in FLAG_WORDS.items() if k in text.lower()})
    if not item["location"]:
        item["location"] = detect_region(item["title"], item["authority"], item["scope"])
    old = con.execute("SELECT * FROM opp WHERE id=?", (item["id"],)).fetchone()
    if old is None:
        con.execute(f"INSERT INTO opp (id,{','.join(FIELDS)},relevance,themes,flags,changes,first_seen,last_seen,last_changed) "
                    f"VALUES (?,{','.join('?' * len(FIELDS))},?,?,?,?,?,?,?)",
                    [item["id"]] + [item[k] for k in FIELDS] + [rel, json.dumps(themes), json.dumps(flags), "[]", now, now, now])
        return "new"
    if old["manual"]:
        con.execute("UPDATE opp SET last_seen=? WHERE id=?", (now, item["id"]))
        return "unchanged"
    changes = json.loads(old["changes"] or "[]")
    diff = [(k, old[k], item[k]) for k in TRACKED if item[k] and str(old[k] or "") != str(item[k])]
    for k, a, b in diff:
        kind = "extension" if k == "deadline" and a and b and b > a else ""
        if k == "eligibility":
            kind = "eligibility_change"
        elif k == "jv":
            kind = "jv_change"
        elif k == "docs":
            kind = "documents"
        if k == "docs":
            # docs arriving is routine (every refresh scans for them): keep it in
            # history but don't raise the "changed" alert box or badge over it
            changes.append({"at": now, "field": "docs", "from": "", "to": "captured", "kind": kind})
            continue
        changes.append({"at": now, "field": k, "from": a, "to": b, "kind": kind})
        if kind:
            flags.append(kind)
    if item["status"] == "cancelled":
        flags.append("cancellation")
    flags = sorted(set(flags) | set(json.loads(old["flags"] or "[]")))
    con.execute(f"UPDATE opp SET {','.join(f'{k}=?' for k in FIELDS)}, relevance=?, themes=?, flags=?, changes=?, last_seen=?"
                + (", last_changed=?" if diff else "") + " WHERE id=?",
                [item[k] or old[k] for k in FIELDS] + [rel, json.dumps(themes), json.dumps(flags), json.dumps(changes[-20:]), now]
                + ([now] if diff else []) + [item["id"]])
    if any(k == "deadline" for k, _, _ in diff):
        con.execute("UPDATE opp SET alerted_deadline=0 WHERE id=?", (item["id"],))  # new date -> new reminders
    return "updated" if diff else "unchanged"


def _rfp_boost(rel, docs_json):
    """Bids with a captured RFP rank higher: the RFP is the user's main focus."""
    try:
        has = bool((json.loads(docs_json or "{}") or {}).get("rfp"))
    except Exception:
        has = False
    return min(100, rel + 10) if has else rel


def rescore(con):
    """Re-apply the current relevance rules and region detection to every stored row."""
    for r in con.execute("SELECT id,title,scope,authority,kind,location,source,manual,docs FROM opp").fetchall():
        rel, themes = score(" ".join(str(r[k] or "") for k in ("title", "scope", "authority")), r["kind"] or "")
        rel = _rfp_boost(rel, r["docs"])
        loc = r["location"]
        if not r["manual"]:
            loc = detect_region(r["title"], r["authority"], r["scope"]) or ("India" if r["source"] == "World Bank" else "")
        con.execute("UPDATE opp SET relevance=?, themes=?, location=? WHERE id=?", (rel, json.dumps(themes), loc, r["id"]))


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
    out, since = [], date.today() - timedelta(days=days)
    for page in range(max_pages):
        progress(f"World Bank API: page {page + 1}", page / max_pages)
        try:
            r = requests.get(WB_API, params={"format": "json", "project_ctry_name_exact": "India", "rows": 100,
                                             "os": page * 100, "srt": "noticedate", "order": "desc"}, headers=UA, timeout=60)
            r.raise_for_status()
            pn = r.json().get("procnotices") or []
            items = list(pn.values()) if isinstance(pn, dict) else pn
            if not items:
                break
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
                          "closed" if deadline and deadline < date.today().isoformat() else "open")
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
                break
            time.sleep(1)
        except Exception:
            if page == 0:
                raise  # nothing fetched: report it instead of silently returning 0 notices
            break
    return out




def _slugkey(s):
    return re.sub(r"\W+", "", s or "")[:24]
def fetch_undp(progress, cfg=None):
    """UNDP procurement notices for India (procurement-notices.undp.org).

    No CAPTCHA, no login: the search page is server-rendered with per-notice
    detail pages (ref, country, process, deadline, posted, title). Negotiation
    documents live in a SharePoint browser that needs interaction, so docs
    stay empty - the notice link carries the RFP. Runs on serverless too.
    """
    UNDP = "https://procurement-notices.undp.org"
    out = []
    try:
        progress("UNDP: fetching search", 0)
        r = requests.get(f"{UNDP}/search.cfm", headers=UA, timeout=60)
        if r.status_code != 200 or not r.text:
            return out
        text = r.text
    except Exception:
        return out
    marks = [(m.start(), m.group(1)) for m in
             re.finditer(r"(view_notice\.cfm\?notice_id=\d+|view_negotiation\.cfm\?nego_id=\d+)", text)]
    today = date.today().isoformat()
    for i, (pos, rel) in enumerate(marks):
        seg = text[pos:marks[i + 1][0] if i + 1 < len(marks) else pos + 4000]
        blob = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "|", seg))
        if "INDIA" not in blob.upper():
            continue
        ref = re.search(r"Ref No\s*\|[\s|]*([^|]{3,40})", blob)
        ref = ref.group(1).strip(" |") if ref else ""
        title = re.search(r"Title\s*\|[\s|]*([^|]{8,220})", blob)
        title = title.group(1).strip(" |") if title else ""
        if len(title) < 8:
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
        key = ref or rel.split("=")[-1]
        progress(f"UNDP: {len(out) + 1} India notices", min(i / max(len(marks), 1), 0.99))
        out.append({
            "id": "undp:" + _slugkey(key), "source": "UNDP",
            "title": title, "authority": "UNDP India", "reference": ref,
            "scope": f"{proc} | {title}"[:600] if proc else title[:600],
            "location": "India", "published": published, "deadline": deadline,
            "kind": proc, "link": f"{UNDP}/{rel}", "status": "open",
        })
        if len(out) >= 120:
            break
    return out


def fetch_adb(progress, cfg=None):
    """ADB procurement notices: institutional-notices table via Safari TLS fingerprint.

    ADB's Cloudflare challenges Chrome fingerprints (403) but passes Safari.
    Falls back to the public RSS on any failure; never fails the refresh.
    """
    out = []
    try:
        progress("ADB: institutional procurement notices", 0.2)
        try:
            from curl_cffi import requests as cr
            s = cr.Session(impersonate="safari15_5", verify=True)
            s.headers.update({"Accept": "text/html,application/xhtml+xml",
                              "Accept-Language": "en-US,en;q=0.9"})
            t = s.get("https://www.adb.org/business/institutional-procurement/notices",
                      timeout=35).text
        except Exception:
            t = ""
        if t and "<tr" in t:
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
                            "location": "India", "published": pub, "deadline": dl,
                            "link": href or "https://www.adb.org/business/institutional-procurement/notices",
                            "docs": _json.dumps(docs), "status": "open"})
                if len(out) >= 25:
                    break
            if out:
                return out
        progress("ADB: trying public feed", 0.4)
        import xml.etree.ElementTree as ET
        feeds = [
            "https://www.adb.org/rss.xml",
            "https://www.adb.org/projects/tenders",
        ]
        for url in feeds:
            try:
                r = requests.get(url, headers=UA, timeout=20)
                if r.status_code != 200 or not r.text:
                    continue
                if "<rss" in r.text[:2000] or "<feed" in r.text[:2000]:
                    root = ET.fromstring(r.text)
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
                        ref = re.sub(r"\W+", "", title)[:12] or str(abs(hash(title)) % 10**8)
                        out.append({
                            "id": f"adb:{ref}", "source": "ADB",
                            "title": title[:220], "authority": "Asian Development Bank",
                            "reference": "", "scope": title[:400],
                            "location": detect_region(title, "", "") or "India",
                            "published": "", "deadline": "",
                            "link": link or "https://www.adb.org/projects/tenders",
                            "status": "open",
                        })
                    if out:
                        break
            except Exception:
                continue
    except Exception:
        return []
    return out


def fetch_gem(progress, cfg):
    """Search GeM (bidplus.gem.gov.in) for consulting/study bids using the AJAX API."""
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
    out, seen = [], set()

    try:
        progress("GeM: connecting", 0)
        s = requests.Session()
        s.headers["User-Agent"] = "Mozilla/5.0 (tender-dashboard; bid alerts)"
        page_html = s.get(f"{GEM}/all-bids", timeout=30).text
        # Extract CSRF token (GeM uses a hidden 'chash' field)
        m = re.search(r'id="chash"\s+value="([0-9a-f]+)"', page_html)
        token = m.group(1) if m else ""
        if not token:
            # Fallback: try meta tag
            m = re.search(r'name="csrf-token"\s+content="([^"]+)"', page_html)
            token = m.group(1) if m else ""
        if not token:
            raise RuntimeError("GeM listing did not return a search token (site changed or check page shown) - skipped")

        for ki, kw in enumerate(kws):
            for page in range(1, pages_per_kw + 1):
                progress(f"GeM: {kw} (p{page})", (ki * pages_per_kw + page) / (len(kws) * pages_per_kw))
                payload = {
                    "page": page,
                    "param": {"searchBid": kw, "searchType": "fullText"},
                    "filter": {"bidStatusType": "ongoing_bids", "byType": "all", "highBidValue": "",
                               "byEndDate": {"from": "", "to": ""}, "sort": "Bid-Start-Date-Latest"},
                }
                docs = []
                for attempt in range(2):
                    if not token:
                        try:
                            p_html = s.get(f"{GEM}/all-bids", timeout=30).text
                            m = re.search(r'id="chash"\s+value="([0-9a-f]+)"', p_html)
                            token = m.group(1) if m else ""
                        except Exception:
                            break
                    if not token:
                        break
                    try:
                        r = s.post(f"{GEM}/all-bids-data", timeout=30,
                                   data={"payload": json.dumps(payload), "csrf_bd_gem_nk": token})
                        data = r.json()
                        docs = data.get("response", {}).get("response", {}).get("docs", [])
                        break
                    except Exception:
                        token = ""  # token expired; re-fetch on next attempt
                if not docs:
                    continue
                fresh = 0
                for d in docs:
                    bid_no = _gem_first(d, "b_bid_number")
                    if not bid_no or bid_no in seen:
                        continue
                    seen.add(bid_no)
                    fresh += 1
                    is_ra = "/R/" in bid_no
                    doc_id = _gem_first(d, "b_id_parent") if is_ra else _gem_first(d, "b_id")
                    end_dt = _gem_first(d, "final_end_date_sort")
                    start_dt = _gem_first(d, "final_start_date_sort")
                    ministry = _gem_first(d, "ba_official_details_minName")
                    dept = _gem_first(d, "ba_official_details_deptName")
                    category = _gem_first(d, "bd_category_name") or _gem_first(d, "b_category_name")
                    qty = _gem_first(d, "b_total_quantity")
                    authority = " / ".join(x for x in (ministry, dept) if x)
                    deadline = _d(end_dt[:10]) if end_dt else ""
                    published = _d(start_dt[:10]) if start_dt else ""
                    out.append({
                        "id": f"gem:{bid_no}", "source": "GeM",
                        "title": f"{category or 'Bid'} ({bid_no})",
                        "authority": authority,
                        "reference": bid_no,
                        "scope": f"Category: {category}; Qty: {qty}" if category else "",
                        "published": published,
                        "deadline": deadline,
                        "link": f"{GEM}/showbidDocument/{doc_id}" if doc_id else f"{GEM}/all-bids",
                        "status": "open",
                    })
                if fresh == 0:
                    break  # newest-first: nothing new means stop paging
                time.sleep(2)  # be polite to GeM
    except Exception:
        if not out:
            raise  # report the failure; keep partial results otherwise
    return out


def fetch_gem_docs_public(progress=lambda m, f: None, cfg=None):
    """Capture GeM bid/RFP PDFs without any login (public links, no CAPTCHA).

    Each GeM showbidDocument page embeds its document URLs server-side
    (buyer docs + bid docs as direct .pdf links). This pass fetches the pages
    with plain requests, extracts the PDFs and stores them as opp.docs JSON -
    the same shape the CPPP scanner produces - so every GeM popup offers
    working Bid document + RFP download buttons via /api/doc.
    Writes the DB directly and returns [] (nothing for the upsert loop).
    Runs on serverless too (smaller per-run cap).
    """
    import sqlite3
    cfg = cfg or {}
    per_run = int(cfg.get("gem", {}).get("docs_per_run", 0) or (10 if SERVERLESS else 30))
    con = sqlite3.connect(get_db_path())
    con.row_factory = sqlite3.Row
    rows = con.execute(
        "SELECT id, link, docs FROM opp WHERE source='GeM' AND status='open' "
        "AND link LIKE '%showbidDocument%' ORDER BY deadline DESC").fetchall()
    targets, recheck = [], []
    day = date.today().timetuple().tm_yday
    for r in rows:
        try:
            docs = json.loads(r["docs"] or "{}")
        except Exception:
            docs = {}
        if not docs.get("bid") or not docs.get("rfp"):
            targets.append({"id": r["id"], "link": r["link"], "have": docs, "recheck": False})
        elif abs(hash(r["id"])) % 7 == day % 7:
            recheck.append({"id": r["id"], "link": r["link"], "have": docs, "recheck": True})
    # missing docs first, then a daily ~1/7 slice of complete rows (link rot check)
    targets = (targets + recheck)[:per_run]
    if not targets:
        con.close()
        return []
    GEM = "https://bidplus.gem.gov.in"
    updated = 0
    s = requests.Session()
    s.headers["User-Agent"] = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126 Safari/537.36"

    class _Different(Exception):
        """Control flow: the two candidate files are proven different, keep both."""

    def _alive(url):
        """A stored doc URL is good only if it still serves a real file."""
        try:
            h = s.head(url, timeout=20, allow_redirects=True)
            if h.status_code == 200:
                ct = h.headers.get("Content-Type", "")
                ln = int(h.headers.get("Content-Length") or 0)
                if ("pdf" in ct or "octet" in ct) and (ln == 0 or ln > 2000):
                    return True
            r = s.get(url, timeout=30)
            ct = r.headers.get("Content-Type", "")
            return r.status_code == 200 and len(r.content) > 2000 and ("pdf" in ct or "octet" in ct or r.content[:5] == b"%PDF-")
        except Exception:
            return False
    for i, tg in enumerate(targets):
        progress(f"GeM docs: {i + 1}/{len(targets)}", i / max(len(targets), 1))
        try:
            r = s.get(tg["link"], timeout=30)
            if r.status_code != 200 or not r.text:
                continue
            pdfs = sorted(set(
                m.group(0)
                for m in re.finditer(r"https?://bidplus\.gem\.gov\.in[^\s\"'()]+?\.(?:pdf|xlsx?|docx?|zip|rar)|/(?:bidding|resources)/[^\s\"'()]+?\.(?:pdf|xlsx?|docx?|zip|rar)", r.text, re.I)
            ))
            docs = {"bid": "", "rfp": ""}
            for h in pdfs:
                if h.startswith("/"):
                    h = GEM + h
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
            if docs["bid"] and docs["rfp"]:
                # GeM serves the same file under both endpoints: prove identity by
                # content (cheap HEAD length gate first, GET+hash when unknown)
                # and keep a single button
                try:
                    hb = s.head(docs["bid"], timeout=15, allow_redirects=True)
                    hr = s.head(docs["rfp"], timeout=15, allow_redirects=True)
                    lb = int(hb.headers.get("Content-Length") or 0)
                    lr = int(hr.headers.get("Content-Length") or 0)
                    if lb != lr and lb and lr:
                        raise _Different()
                    if max(lb, lr) > 15 * 1024 * 1024:
                        raise _Different()
                    bb = s.get(docs["bid"], timeout=60).content
                    br = s.get(docs["rfp"], timeout=60).content
                    import hashlib as _hl
                    if _hl.md5(bb).hexdigest() == _hl.md5(br).hexdigest():
                        # identical file: keep the stable static URL, drop the expiring one
                        if "downloadbuyer" in docs["rfp"].lower() and "upload_nas" in docs["bid"].lower():
                            docs["rfp"] = ""
                        elif "downloadbuyer" in docs["bid"].lower() and "upload_nas" in docs["rfp"].lower():
                            docs["bid"] = docs["rfp"]
                            docs["rfp"] = ""
                        else:
                            docs["rfp"] = ""
                except _Different:
                    pass
                except Exception:
                    pass
            if docs["bid"] or docs["rfp"]:
                if tg["recheck"]:
                    # drop rotted links (verified above only when missing from the
                    # fresh page); keep the row honest instead of serving dead files
                    for w in ("bid", "rfp"):
                        if docs[w] and docs[w] not in pdfs and not _alive(docs[w]):
                            docs[w] = ""
                if json.dumps(docs, sort_keys=True) != json.dumps(tg["have"], sort_keys=True):
                    con.execute("UPDATE opp SET docs=? WHERE id=?", (json.dumps(docs), tg["id"]))
                    con.commit()
                    updated += 1
            elif tg["recheck"] and tg["have"]:
                # page lost all docs and stored links are dead: clear honestly
                if not any(_alive(tg["have"].get(w, "")) for w in ("bid", "rfp") if tg["have"].get(w)):
                    con.execute("UPDATE opp SET docs=? WHERE id=?", ("", tg["id"]))
                    con.commit()
                    updated += 1
            time.sleep(1)  # polite: GeM rate-limits aggressive crawling
        except Exception:
            continue
    con.close()
    progress(f"GeM docs: captured for {updated}/{len(targets)}", 1.0)
    return updated  # rows updated (refresh() records it as the step count)


def _gem_first(d, key, default=""):
    """GeM Solr docs may return values as lists or scalars."""
    v = d.get(key, default)
    return v[0] if isinstance(v, list) and v else (v if v != [] else default)


def fetch_cppp(progress, cfg, solver_url="http://127.0.0.1:8000", deadline_ts=None):
    c = cfg.get("cppp", {})
    if not c.get("enabled", True):
        return []

    solver = c.get("solver_url", solver_url)
    mode = c.get("mode", "cppp")   # cppp = the CPPP-fine-tuned model; the general fast ensemble outvotes it on cppp-style CAPTCHAs
    solver_mode = c.get("solver_mode", "")   # "" | "inline" - inline skips the HTTP solver entirely
    max_retries = c.get("max_retries", 8)
    fetch_details = c.get("fetch_details", True)   # server-side: resolve per-tender document links
    keywords = list(c.get("keywords", ["consultancy", "study", "research", "PMU", "evaluation", "MSME", "export promotion", "investment promotion", "industrial development"]))
    if deadline_ts:
        # serverless budget: rotate the starting keyword daily, so successive cron runs
        # cover the whole list even when each run only fits a few keywords
        start = date.today().timetuple().tm_yday % len(keywords)
        keywords = keywords[start:] + keywords[:start]

    # where to solve captchas: the local HTTP solver (fast 3-vote ensemble) when reachable,
    # otherwise the bundled int8 specialist running in-process (serverless deploys)
    import solver_inline

    def solve_captcha(img_bytes, session):
        if solver_mode != "inline":
            try:
                r = requests.post(f"{solver}/solve?mode={mode}", files={"image": img_bytes}, timeout=8)
                r.raise_for_status()
                return r.json().get("text", "")
            except Exception:
                if not solver_inline.available():
                    return ""
        return solver_inline.solve_png(img_bytes)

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

    for kw_idx, kw in enumerate(keywords):
        if deadline_ts and time.time() > deadline_ts:
            progress("CPPP: time budget reached", kw_idx / max(len(keywords), 1))
            break
        progress(f"CPPP: '{kw}'", kw_idx / max(len(keywords), 1))

        for attempt in range(max_retries):
            if deadline_ts and time.time() > deadline_ts:
                break
            try:
                session = requests.Session()
                session.verify = True
                
                url = "https://eprocure.gov.in/cppp/latestactivetendersnew/cpppdata"
                r = session.get(url, headers=UA, timeout=15)
                html_text = r.text
                
                form_build_id = re.search(r'name="form_build_id"\s+value="([^"]+)"', html_text)
                captcha_sid = re.search(r'name="captcha_sid"\s+value="([^"]+)"', html_text)
                captcha_token = re.search(r'name="captcha_token"\s+value="([^"]+)"', html_text)
                img_path = re.search(r'<img[^>]*src="(/cppp/image-captcha-generate/[^"]+)"', html_text)
                
                if not (form_build_id and captcha_sid and captcha_token and img_path):
                    break
                
                img_url = "https://eprocure.gov.in" + img_path.group(1)
                img_r = session.get(img_url, headers=UA, timeout=10)
                
                try:
                    # CPPP validates the answer CASE-SENSITIVELY (portal change 2026-10): it renders the code
                    # in uppercase, our model answers lowercase - submit uppercase
                    captcha_text = solve_captcha(img_r.content, session).upper()
                except Exception:
                    return out
                
                if not captcha_text:
                    time.sleep(2)
                    continue
                
                payload = {
                    "s_keyword": kw,
                    "s_state": "",
                    "s_prod_type": "",
                    "captcha_sid": captcha_sid.group(1),
                    "captcha_token": captcha_token.group(1),
                    "captcha_response": captcha_text,
                    "form_build_id": form_build_id.group(1),
                    "form_id": "latestactivetendersnew_form",
                    "op": "Search"
                }
                
                res = session.post(url, data=payload, headers=UA, timeout=15)
                if "the answer you entered for the captcha was not correct" in res.text.lower() or "math question" in res.text.lower():
                    time.sleep(2)
                    continue

                # the portal accepted our answer, so (image, captcha_text) is REAL labelled
                # training data - save it via the solver's /feedback for the next fine-tune
                try:
                    requests.post(f"{solver}/feedback", files={"image": img_r.content},
                                  data={"text": captcha_text}, timeout=5)
                except Exception:
                    pass

                tbody = re.search(r'<tbody>(.*?)</tbody>', res.text, re.DOTALL | re.IGNORECASE)
                if tbody:
                    for row in re.findall(r'<tr[^>]*>(.*?)</tr>', tbody.group(1), re.DOTALL | re.IGNORECASE):
                        cols = [re.sub(r'<[^>]+>', ' ', c).strip() for c in re.findall(r'<td[^>]*>(.*?)</td>', row, re.DOTALL | re.IGNORECASE)]
                        cols = [re.sub(r'\s+', ' ', c) for c in cols]
                        if len(cols) >= 6:
                            published = cols[1].split(' ')[0] if len(cols) > 1 else ""
                            deadline = cols[2].split(' ')[0] if len(cols) > 2 else ""
                            try:
                                if published: published = datetime.strptime(published, "%d-%b-%Y").strftime("%Y-%m-%d")
                            except: pass
                            try:
                                if deadline: deadline = datetime.strptime(deadline, "%d-%b-%Y").strftime("%Y-%m-%d")
                            except: pass

                            title_ref = cols[4] if len(cols) > 4 else ""
                            auth = cols[5] if len(cols) > 5 else "CPPP"

                            tid_match = re.search(r'(202\d_[A-Z0-9_]+)', title_ref)
                            tid = tid_match.group(1) if tid_match else hashlib.md5(title_ref.encode()).hexdigest()[:12]
                            tid = f"cppp:{tid}"

                            # the row links to the per-tender detail page; resolve document links there (server-side)
                            link = "https://eprocure.gov.in/cppp/latestactivetendersnew/cpppdata"
                            docs = {"bid": "", "rfp": ""}
                            detail = next((h for h in re.findall(r'href="([^"]+)"', row, re.IGNORECASE)
                                           if "tendersfullview" in h or "tenderdetails" in h), "")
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
                                "scope": f"Matched keyword: {kw}",
                                "published": published,
                                "deadline": deadline,
                                "link": link,
                                "docs": json.dumps(docs) if (docs["bid"] or docs["rfp"]) else "",
                                "status": "open"
                            })
                break
            except Exception:
                pass
            
            time.sleep(2)
    return out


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


def send_push(con, title, body, url="/", device=None):
    """Web push to every subscribed phone/browser (works with the app closed), or only to one device type
    (e.g. "Android"). Expired subscriptions are removed."""
    subs = con.execute("SELECT endpoint, sub FROM push_sub" + (" WHERE device=?" if device else ""),
                       (device,) if device else ()).fetchall()
    if not subs:
        return []
    from pywebpush import WebPushException, webpush
    payload = json.dumps({"title": title, "body": body[:1500], "url": url})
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


def notify(cfg, title, body, con=None, desktop=None, telegram=None, push=None):
    """Send desktop, Telegram and phone push notifications and log the outcome. Returns [(channel, ok, error)].

    Every alert is always written to the in-app inbox (channel "app") so the notification is never lost when
    an external channel is not configured or a phone has not subscribed yet."""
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
                              data={"chat_id": chat, "text": f"<b>{html.escape(title)}</b>\n{html.escape(body)}",
                                    "parse_mode": "HTML", "disable_web_page_preview": "true"})
            ok = bool(r.ok and r.json().get("ok", False))
            results.append(("telegram", ok, "" if ok else f"HTTP {r.status_code}: {r.text[:120]}"))
        except Exception as e:
            results.append(("telegram", False, type(e).__name__))
    own = con is None
    con = con or db()
    if VAPID_PRIVATE and (push is None or push):
        results += send_push(con, title, body)
    try:
        for ch, ok, err in results:
            con.execute("INSERT INTO notify_log (at, channel, title, body, ok) VALUES (?, ?, ?, ?, ?)",
                        (time.time(), ch, title, (body if ok else f"{body}\n[failed: {err}]")[:500], 1 if ok else 0))
        con.commit()
    finally:
        if own:
            con.close()
    return results


def _notify_chunks(cfg, title, lines, con, size=20, max_lines=80):
    """Send a digest in readable chunks instead of silently dropping everything after the first ten rows."""
    lines = [ln for ln in lines if ln]
    if not lines:
        return 0
    total = len(lines)
    shown = lines[:max_lines]
    chunks = [shown[i:i + size] for i in range(0, len(shown), size)]
    for i, chunk in enumerate(chunks):
        suffix = f" ({i + 1}/{len(chunks)})" if len(chunks) > 1 else ""
        tail = ""
        if i == len(chunks) - 1 and total > len(shown):
            tail = f"\n...and {total - len(shown)} more - open Tender Radar for the full list."
        notify(cfg, title + suffix, "\n".join(chunk) + tail, con=con)
    return total


def check_deadlines(cfg, con=None):
    """One reminder per threshold in [notify.deadlines] days_before (e.g. 7, 3 and 1 days out), sent as a digest.

    alerted_deadline stores the smallest threshold already reminded (0 = none) and resets when the deadline changes.
    Missed days are caught up: a tender 2 days out that was never reminded still gets the 3-day reminder.
    By default every open tender is included (not only relevance>=25); set include_all=false to filter."""
    dcfg = cfg.get("notify", {}).get("deadlines", {})
    if not dcfg.get("enabled", True):
        return 0
    buckets = sorted(int(d) for d in dcfg.get("days_before", [7, 3, 1])) or [3]
    min_rel = int(dcfg.get("min_relevance", 25))
    include_all = bool(dcfg.get("include_all", True))
    own = con is None
    con = con or db()
    try:
        today = date.today()
        due = []
        sql = ("SELECT id,title,deadline,relevance,alerted_deadline FROM opp WHERE status='open' "
               "AND deadline!=''" + ("" if include_all else " AND relevance>=?"))
        params = () if include_all else (min_rel,)
        for row in con.execute(sql, params).fetchall():
            try:
                left = (datetime.strptime(row["deadline"], "%Y-%m-%d").date() - today).days
            except ValueError:
                continue
            bucket = next((b for b in buckets if 0 <= left <= b), None)
            if bucket is not None and (not row["alerted_deadline"] or bucket < row["alerted_deadline"]):
                due.append((left, dict(row), bucket))
        if not due:
            return 0
        due.sort(key=lambda x: (x[0], -x[1]["relevance"]))
        lines = [f"{'TODAY' if left == 0 else str(left) + 'd'} | {r['deadline']} | "
                 f"{r['title'][:95]} ({r['relevance']})" for left, r, _ in due]
        urgent = any(left <= 1 for left, _, _ in due)
        _notify_chunks(cfg, f"{'URGENT: ' if urgent else ''}{len(due)} tender deadline(s) approaching",
                       lines, con)
        con.executemany("UPDATE opp SET alerted_deadline=? WHERE id=?", [(b, r["id"]) for _, r, b in due])
        con.commit()
        return len(due)
    finally:
        if own:
            con.close()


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


def enrich_from_docs(progress=lambda m, f: None, cfg=None):
    """Fill empty eligibility/JV/scope from the captured RFP/bid PDFs.

    Downloads each document (<=8MB, text layer only), extracts the qualifying-
    requirements / scope-of-work sections and stores concise excerpts. Rows
    already filled are skipped, so each run covers new ground. Caps per run.
    """
    cfg = cfg or {}
    serverless = bool(os.environ.get("VERCEL") or os.environ.get("AWS_LAMBDA_FUNCTION_NAME"))
    cap = 4 if serverless else 12
    try:
        from pypdf import PdfReader
    except ImportError:
        return []
    import io as _io
    con = db()
    rows = con.execute(
        "SELECT id, title, scope, eligibility, jv, docs FROM opp WHERE status='open' "
        "AND docs<>'' AND docs<>'{}' AND (eligibility='' OR jv='') "
        "ORDER BY relevance DESC").fetchall()
    done = []
    for n, r in enumerate(rows[:cap]):
        try:
            docs = json.loads(r["docs"] or "{}")
        except Exception:
            continue
        url = docs.get("rfp") or docs.get("bid") or ""
        if not url:
            continue
        progress(f"Enriching {r['id']}", n / max(len(rows[:cap]), 1))
        try:
            req = requests.get(url, headers=UA, timeout=45, verify=True)
            body = req.content or b""
            if len(body) < 5000 or len(body) > 8 * 1024 * 1024 or body[:5] != b"%PDF-":
                continue
            rd = PdfReader(_io.BytesIO(body))
            text = "\n".join((p.extract_text() or "") for p in rd.pages[:15])
            if len(text.strip()) < 500:
                continue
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
        except Exception:
            continue
        time.sleep(1)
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


def enrich_money(progress=lambda m, f: None, cfg=None):
    """Fill empty EMD/value from tender notice pages (capped per run)."""
    serverless = bool(os.environ.get("VERCEL") or os.environ.get("AWS_LAMBDA_FUNCTION_NAME"))
    cap = 8 if serverless else 20
    con = db()
    rows = con.execute(
        "SELECT id, link FROM opp WHERE status='open' AND link LIKE 'http%' "
        "AND (emd='' OR value='') ORDER BY relevance DESC").fetchall()
    done = 0
    for n, r in enumerate(rows[:cap]):
        progress(f"Money fields {r['id']}", n / max(len(rows[:cap]), 1))
        try:
            t = requests.get(r["link"], headers=UA, timeout=25, verify=True).text
            emd, val = _money_fields(t)
            upd, vals = [], []
            if emd:
                upd.append("emd=?")
                vals.append(emd)
            if val:
                upd.append("value=?")
                vals.append(val)
            if upd:
                vals.append(r["id"])
                con.execute(f"UPDATE opp SET {', '.join(upd)} WHERE id=?", vals)
                con.commit()
                done += 1
        except Exception:
            continue
        time.sleep(1)
    con.close()
    progress(f"Money fields filled for {done} notices", 1.0)
    return done  # rows updated (refresh() records it as the step count)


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


def mirror_all(con, cfg):
    """Push the complete local book of business to the live app.

    The cloud worker only ever sees the sources it can reach and never receives rows that were first
    harvested on this PC. Pushing every open/recent row (not just the ones that changed this run) keeps
    the production dashboard in step with the full local database, including latest and closing-soon bids.
    """
    if SERVERLESS:
        return {"sent": 0, "new": 0, "updated": 0, "unchanged": 0, "total": 0}
    live_url, push_key = push_settings(cfg)
    if not live_url:
        return {"sent": 0, "new": 0, "updated": 0, "unchanged": 0, "total": 0}
    if not push_key:
        raise RuntimeError("no push key configured (TENDER_PUSH_KEY, config.local.toml or config.toml [push])")
    import urllib.request as _url
    cutoff = time.time() - 120 * 86400
    rows = con.execute(
        f"SELECT id,{','.join(FIELDS)} FROM opp WHERE status='open' OR last_seen>=? ORDER BY last_seen DESC",
        (cutoff,)).fetchall()
    items = [dict(r) for r in rows]
    totals = {"sent": 0, "new": 0, "updated": 0, "unchanged": 0, "total": 0}
    live = live_url.rstrip("/")
    for i in range(0, len(items), 200):
        req = _url.Request(
            live + "/api/push_tenders",
            data=json.dumps({"items": items[i:i + 200]}).encode(),
            headers={"Content-Type": "application/json", "X-Push-Key": push_key})
        with _url.urlopen(req, timeout=180) as r:
            res = json.load(r)
        totals["sent"] += len(items[i:i + 200])
        for k in ("new", "updated", "unchanged"):
            totals[k] += int(res.get(k) or 0)
        totals["total"] = int(res.get("total") or totals["total"])
    return totals


# ---------------------------------------------------------------- source health (plan items 2.1 and 2.4)
FAILURE_OUTCOMES = {"NETWORK_FAILURE", "TIMEOUT", "ACCESS_RESTRICTED", "INTEGRATION_ERROR", "PARSE_FAILURE",
                    "CAPTCHA_UNAVAILABLE"}


def captcha_automation(cfg):
    """Automated CAPTCHA solving for CPPP and NIC-GeP: ON unless config.toml [captcha] automation is explicitly off.
    The owner decided on 2026-11-29 that automated solving is the purpose of the app (decision D7, revised).
    "off" pauses both portals, which then say so in the automation table."""
    v = str(((cfg or {}).get("captcha", {}) or {}).get("automation", "on")).strip().lower()
    return v not in ("off", "false", "no", "0")


def next_health(prev, outcome, reason="", count=0, new=0, error="", secs=0.0, now=None):
    """The next source_health record, from the previous one and this run's result. A pure function.

    * last_successful is the last run that returned results, and last_new_tender the last run that added a tender.
      Both carry forward otherwise (the 11-28 version reset them to 0 after any empty run).
    * An empty run is not a failure, and not proof of health either: it extends consecutive_zero_results.
    * Until a reason column exists (plan Phase 2), the reason is kept at the start of the error text."""
    now = now or time.time()
    prev = prev or {}
    rec = {"outcome": outcome, "count": int(count or 0), "new": int(new or 0), "secs": float(secs or 0.0),
           "error": ((f"[{reason}] " if reason else "") + (error or ""))[:300],
           "last_attempted": now,
           "last_successful": prev.get("last_successful") or 0,
           "last_new_tender": prev.get("last_new_tender") or 0,
           "consecutive_failures": int(prev.get("consecutive_failures") or 0),
           "consecutive_zero_results": int(prev.get("consecutive_zero_results") or 0)}
    if outcome == "SUCCESS_WITH_RESULTS":
        rec.update(last_successful=now, consecutive_failures=0, consecutive_zero_results=0)
    elif outcome == "SUCCESS_EMPTY":
        rec.update(consecutive_failures=0, consecutive_zero_results=rec["consecutive_zero_results"] + 1)
    else:
        rec["consecutive_failures"] += 1
    if rec["new"] > 0:
        rec["last_new_tender"] = now
    return rec


# ---------------------------------------------------------------- refresh
def refresh(progress=lambda msg, frac: None, notify_new=False):
    """Fetch every automated source, store changes, re-score, close expired items and send reminders.

    Each source's outcome (count / new / error / duration) is recorded so the dashboard can show source health."""
    cfg = load_config()
    con = db()
    summary, errors, sources, new_ids = {"new": 0, "updated": 0, "unchanged": 0}, [], [], []
    changed_items = []  # local runs mirror new/updated rows to production (browser-gated
    # sources like UNIDO/ITC/ADB never run serverless, so without this they go stale)
    import tls
    tls.configure(cfg)
    automation = captcha_automation(cfg)
    steps = [
        ("World Bank", True, lambda p: fetch_worldbank(p, days=int(cfg.get("worldbank_days", 60)))),
        ("ADB", True, lambda p: fetch_adb(p, cfg)),
        ("UNDP", True, lambda p: fetch_undp(p, cfg)),
        ("GeM", cfg.get("gem", {}).get("enabled", True), lambda p: fetch_gem(p, cfg)),
        ("GeM documents", cfg.get("gem", {}).get("enabled", True), lambda p: fetch_gem_docs_public(p, cfg)),
        ("Static portals", cfg.get("static", {}).get("enabled", True),
         lambda p: __import__("fetch_static").fetch_static_all(p, cfg)),
        # serverless cron runs cap at ~60s: give CPPP a time budget (keywords rotate daily so
        # the whole list gets covered across runs) - local runs have no budget
        ("CPPP", cfg.get("cppp", {}).get("enabled", True),
         lambda p: fetch_cppp(p, cfg, deadline_ts=time.time() + float(cfg.get("cppp", {}).get("serverless_budget", 35))) if SERVERLESS else fetch_cppp(p, cfg)),
    ]
    if not SERVERLESS:
        # NIC GeP state portals: headless-browser + captcha-solver worker (local machine only)
        steps.append(("State portals (GeP)", bool(cfg.get("stategep", {}).get("portals")),
                      lambda p: __import__("fetch_stategep").fetch_stategep_all(p, cfg)))
        # GeM bid documents (login-gated on GeM; needs a saved session via gem_login.py)
        steps.append(("GeM documents (login)", os.path.exists(os.path.join(HERE, "gem_session.json")),
                      lambda p: (__import__("fetch_gem_docs").fetch_gem_docs(p, cfg), [])[1]))
    else:
        # NIC GeP state portals, serverless edition: plain-HTTP Tapestry flow +
        # bundled int8 GeP specialist (2 portals/run; local browser worker covers the rest)
        steps.append(("State portals (GeP)", bool(cfg.get("stategep", {}).get("portals")),
                      lambda p: __import__("fetch_stategep").fetch_stategep_serverless_all(p, cfg)))
    # Document enrichment: pull eligibility/scope/JV from captured RFP/bid PDFs
    # into empty tab fields (capped per run; filled rows are skipped next time)
    steps.append(("Document enrichment", True, lambda p: enrich_from_docs(p, cfg)))
    # Money fields: EMD/value scraped from notice pages into empty tab fields
    steps.append(("Money fields", True, lambda p: enrich_money(p, cfg)))
    gated = {"CPPP", "State portals (GeP)"}  # portals behind a CAPTCHA (plan decision D7)
    try:
        health = {r["name"]: dict(r) for r in con.execute("SELECT * FROM source_health").fetchall()}
    except Exception:
        health = {}
    health_rows = []  # (name, record) persisted below: one per step, plus one per static portal

    for i, (name, enabled, fn) in enumerate(steps):
        rec = {"name": name, "enabled": bool(enabled), "ok": None, "count": 0, "new": 0, "error": "", "secs": 0.0}
        sources.append(rec)
        if not enabled:
            continue
        if name in gated and not automation:
            rec.update(ok=False, outcome="CAPTCHA_UNAVAILABLE",
                       error="Not searched: automated CAPTCHA solving is switched off ([captcha] automation in "
                             "config.toml). Check this portal by hand.")
            health_rows.append((name, next_health(health.get(name), "CAPTCHA_UNAVAILABLE", reason="switched_off",
                                                  error=rec["error"])))
            continue
        sub = lambda msg, f, i=i: progress(msg, (i + min(max(f, 0), 1)) / len(steps))
        t0 = time.time()
        try:
            items = fn(sub)
            if isinstance(items, int):  # steps that update rows in place report how many they changed
                count, items = items, []
            else:
                items = items or []
                count = len(items)
            for it in items:
                res = upsert(con, it)
                summary[res] += 1
                if res == "new":
                    rec["new"] += 1
                    new_ids.append(it["id"])
                if not SERVERLESS and res in ("new", "updated"):
                    changed_items.append(it)
            con.commit()
            outcome = "SUCCESS_WITH_RESULTS" if count > 0 else "SUCCESS_EMPTY"
            rec.update(outcome=outcome, count=count, ok=True, error="", secs=round(time.time() - t0, 1))
            health_rows.append((name, next_health(health.get(name), outcome, count=count, new=rec["new"],
                                                  secs=rec["secs"])))
        except Exception as e:
            err_msg = f"{type(e).__name__}: {e}"[:300]
            tls_error = tls.is_tls_error(e)
            outcome = ("NETWORK_FAILURE" if tls_error else "TIMEOUT" if "Timeout" in type(e).__name__
                       else "INTEGRATION_ERROR")
            rec.update(outcome=outcome, ok=False, error=err_msg, secs=round(time.time() - t0, 1))
            errors.append(f"{name}: {err_msg}")
            health_rows.append((name, next_health(health.get(name), outcome, reason="tls" if tls_error else "",
                                                  error=err_msg, secs=rec["secs"])))
        if name == "Static portals":
            # per-portal outcomes recorded by fetch_static_all (plan items 2.1-2.2): a failing portal is listed,
            # never hidden inside an "OK" step
            portal_runs = getattr(sys.modules.get("fetch_static"), "LAST_RUN", None) or {}  # no re-import outside the try
            failed = []
            for key, run in portal_runs.items():
                pname = f"Static: {key}"
                health_rows.append((pname, next_health(health.get(pname), run["outcome"], reason=run.get("reason", ""),
                                                       count=run.get("count", 0), error=run.get("error", ""),
                                                       secs=run.get("secs", 0.0))))
                if run["outcome"] in FAILURE_OUTCOMES:
                    failed.append(f"{key} ({run.get('reason') or run['outcome'].lower()})")
            if failed:
                errors.append(f"Static portals: {len(failed)} of {len(portal_runs)} failed: {', '.join(failed)}"[:300])
                rec["error"] = errors[-1]

    # Persist source health
    try:
        for hname, h in health_rows:
            con.execute("""INSERT OR REPLACE INTO source_health
                (name, outcome, count, new, error, secs, last_attempted, last_successful,
                 last_new_tender, consecutive_failures, consecutive_zero_results)
                VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                (hname, h["outcome"], h["count"], h["new"], h["error"], h["secs"], h["last_attempted"],
                 h["last_successful"], h["last_new_tender"], h["consecutive_failures"], h["consecutive_zero_results"]))
        con.commit()
    except Exception as e:
        errors.append(f"Source health persist: {type(e).__name__}: {e}"[:200])


    if not SERVERLESS and changed_items:
        live_url, push_key = push_settings(cfg)
        if live_url and not push_key:
            errors.append("Push to live skipped: no push key configured (TENDER_PUSH_KEY, config.local.toml or config.toml [push])")
        elif live_url:
            try:
                import urllib.request as _url
                live = live_url.rstrip("/")
                for i in range(0, len(changed_items), 200):
                    _req = _url.Request(
                        live + "/api/push_tenders",
                        data=json.dumps({"items": changed_items[i:i + 200]}).encode(),
                        headers={"Content-Type": "application/json",
                                 "X-Push-Key": push_key})
                    with _url.urlopen(_req, timeout=120) as _r:
                        json.load(_r)
            except Exception as e:
                errors.append(f"Push to live: {type(e).__name__}: {e}"[:200])

    progress("re-scoring and checking deadlines", 0.99)
    rescore(con)
    con.execute("UPDATE opp SET status='closed' WHERE status='open' AND deadline!='' AND deadline<?", (date.today().isoformat(),))
    con.commit()
    if not SERVERLESS and cfg.get("push", {}).get("mirror_all", True):
        try:
            progress("mirroring the full book to the live app", 0.995)
            mirror_all(con, cfg)
        except Exception as e:
            errors.append(f"Full mirror to live: {type(e).__name__}: {e}"[:200])
    try:
        if notify_new and new_ids:
            dcfg = cfg.get("notify", {}).get("deadlines", {})
            min_rel = int(dcfg.get("min_relevance", 25))
            include_all = bool(cfg.get("notify", {}).get("include_all", True))
            placeholders = ','.join('?' * len(new_ids))
            # Every new open bid, closing soon first so the digest leads with what matters
            sql = (f"SELECT id,title,deadline,relevance,source,first_seen FROM opp WHERE id IN ({placeholders}) "
                   "AND status='open'" + ("" if include_all else " AND relevance>=?") +
                   " ORDER BY (deadline=''), deadline, relevance DESC")
            params = list(new_ids) + ([] if include_all else [min_rel])
            latest = con.execute(sql, params).fetchall()
            if latest:
                lines = [f"{h['deadline'] or 'no date'} | {h['source']} | {h['title'][:95]} ({h['relevance']})"
                         for h in latest]
                _notify_chunks(cfg, f"Tender Radar: {len(latest)} new bid{'s' if len(latest) != 1 else ''}", lines, con)
        check_deadlines(cfg, con)
    except Exception as e:
        errors.append(f"Notifications: {type(e).__name__}: {e}")
    con.execute("INSERT OR REPLACE INTO meta VALUES ('last_refresh', ?)",
                (json.dumps({"at": time.time(), "summary": {**summary, "new_ids": new_ids}, "errors": errors, "sources": sources}),))
    con.commit()
    con.close()
    progress("done", 1.0)
    return summary, errors


def notify_preview(cfg, con=None):
    """Preview which notifications would be sent, without actually sending.

    Returns a dict with current-config and relevance-filtered counts and samples.
    Used to evaluate notification relevance before changing production settings.
    """
    own = con is None
    con = con or db()
    try:
        dcfg = cfg.get("notify", {})
        deadlines_cfg = dcfg.get("deadlines", {})
        min_rel = int(deadlines_cfg.get("min_relevance", 25))
        include_all = bool(dcfg.get("include_all", True))

        # New bid notifications (from the most recent refresh)
        meta = con.execute("SELECT v FROM meta WHERE k='last_refresh'").fetchone()
        new_ids = []
        if meta:
            try:
                mv = json.loads(meta["v"])
                new_ids = mv.get("summary", {}).get("new_ids", [])
            except Exception:
                pass

        # Count what would be notified under current config
        if include_all:
            sql_cur = "SELECT id,title,deadline,relevance,source FROM opp WHERE status='open' AND id IN (%s)" % ",".join("?" * len(new_ids)) if new_ids else "SELECT id,title,deadline,relevance,source FROM opp WHERE 1=0"
            params_cur = list(new_ids) if new_ids else []
        else:
            sql_cur = "SELECT id,title,deadline,relevance,source FROM opp WHERE status='open' AND relevance>=? AND id IN (%s)" % ",".join("?" * len(new_ids)) if new_ids else "SELECT id,title,deadline,relevance,source FROM opp WHERE 1=0"
            params_cur = [min_rel] + list(new_ids) if new_ids else [min_rel]

        cur_rows = con.execute(sql_cur, params_cur).fetchall() if new_ids or min_rel else []
        cur_count = len(cur_rows)

        # Count what would be notified under relevance-filtered config
        sql_filt = "SELECT id,title,deadline,relevance,source FROM opp WHERE status='open' AND relevance>=? AND id IN (%s)" % ",".join("?" * len(new_ids)) if new_ids else "SELECT id,title,deadline,relevance,source FROM opp WHERE 1=0"
        params_filt = [min_rel] + list(new_ids) if new_ids else [min_rel]
        filt_rows = con.execute(sql_filt, params_filt).fetchall() if new_ids else []
        filt_count = len(filt_rows)

        # Deadline reminders
        today = date.today()
        buckets = sorted(int(d) for d in deadlines_cfg.get("days_before", [7, 3, 1])) or [3]
        deadline_cur = con.execute(
            "SELECT id,title,deadline,relevance FROM opp WHERE status='open' AND deadline!=''"
        ).fetchall()
        deadline_filt = con.execute(
            "SELECT id,title,deadline,relevance FROM opp WHERE status='open' AND deadline!='' AND relevance>=?",
            (min_rel,)
        ).fetchall()

        def count_due(rows):
            due = 0
            for r in rows:
                try:
                    left = (datetime.strptime(r["deadline"], "%Y-%m-%d").date() - today).days
                except ValueError:
                    continue
                if any(0 <= left <= b for b in buckets):
                    due += 1
            return due

        deadline_cur_count = count_due(deadline_cur)
        deadline_filt_count = count_due(deadline_filt)

        return {
            "current_config": {
                "include_all": include_all,
                "min_relevance": min_rel,
                "new_bid_notifications": cur_count,
                "deadline_reminders": deadline_cur_count,
                "new_bid_samples": [dict(r) for r in cur_rows[:10]],
            },
            "relevance_filtered": {
                "include_all": False,
                "min_relevance": min_rel,
                "new_bid_notifications": filt_count,
                "deadline_reminders": deadline_filt_count,
                "new_bid_samples": [dict(r) for r in filt_rows[:10]],
            },
            "recommendation": (
                "Set include_all=false to filter notifications by relevance (>=%d). "
                "This would reduce new-bid notifications from %d to %d "
                "and deadline reminders from %d to %d."
                % (min_rel, cur_count, filt_count, deadline_cur_count, deadline_filt_count)
            ),
        }
    finally:
        if own:
            con.close()
