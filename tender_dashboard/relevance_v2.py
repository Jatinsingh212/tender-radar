"""Relevance scorer v2 (plan Phase 9), in shadow next to tenders.score() (v1) until the manager signs off.

Ported from engineering/baseline-2026-11-28/relevance/revised_scorer_frozen_v2.py (sha256 5e675ead...), the version
frozen before the blind holdout was drawn; compiled word patterns are cached (same matches, about ten times faster).
One rule was added after the freeze, R10 below (REL-16). On the labelled holdout every score and theme is unchanged
(one goods row's explanation gains the R10 label), and tests/test_phase9.py checks that against the frozen file.

Original notes:

Same building blocks as tenders.score(): themes (+25), consulting signal (+55 strong / +15 solicitation),
multilateral consulting group (+15), goods/works negatives, captured-RFP boost (+10). Changes:
  R1  only the subject (title + scope) earns points; the buyer/authority name is context, never evidence
  R2  search-keyword echoes ("Matched keyword: X", CPPP) are stripped before scoring
  R3  text normalisation: hyphen/underscore/slash -> space, camelCase split, plural/spelling variants
  R4  themes split into ASSIGNMENT themes (what kind of work) and SECTOR themes (topic); a sector theme earns
      +25 only with assignment context (strong word, assignment theme, or solicitation without negatives); else +5
  R5  generic procurement verbs (hiring of / selection of / engagement of / agency for / empanelment / firm /
      expert / bare policy) are no longer consulting evidence
  R6  goods/works gate: a notice classified as goods/works/non-consulting service is capped at 10 unless the
      TITLE has a strong consulting word or an assignment theme (then only -10); hard negatives
      (manpower outsourcing, vehicle hire, catering, sale/auction ...) cap at 10 regardless
  R7  structural signals: GeM bids whose category has no service marker are goods; World Bank procurement
      group GO/CW/NC and UNDP ITB are goods/works; World Bank CS, UNDP RFP and multilateral (R)EOIs get +15
  R8  the +10 RFP-document boost only re-ranks items that already score >= 25 (it never creates relevance)
  R9  development-agency feeds (UNDP/UNIDO/GIZ/ITC/ADB/AIIB, WB CS) count as assignment context; result/list
      notices ('List of empanelled ...', 'Result of ...') are capped at 10 (not opportunities)
  R10 (REL-16, 2026-12) two wordings of state-portal tenders: "supply" followed by installation, delivery, erection,
      fixing, fitting, laying, testing or commissioning is goods wording whatever joins the words (", " / "&" /
      "and"), except after water/power/gas/energy/electricity ("water supply and ..." names a sector); and "PMC"
      next to a municipal word ("PMC schools", "PMC limits", "Municipal Corporation (PMC)") is the corporation,
      not project-management consultancy
"""
import functools
import json
import re

CONSULTANCY_THEME = "Consultancy"

ASSIGN_THEMES = {
    "Studies & research": [
        "study", "studies", "research study", "research studies", "market research", "policy research",
        "action research", "research and analysis", "research and documentation", "research agency",
        "research services", "baseline survey", "socio economic survey", "household survey", "sample survey",
        "survey agency", "survey agencies", "needs assessment", "diagnostic", "baseline", "feasibility",
        "dpr", "detailed project report", "sector analysis", "market assessment", "assessment of",
        "market systems analysis", "gap analysis", "mapping of"],
    "Programme evaluation": [
        "evaluation", "impact assessment", "third party monitoring", "mid term review", "end line", "endline",
        "monitoring and evaluation", "m&e", "third party verification", "independent verification",
        "verification agency", "verification agent", "results verification", "mrv", "concurrent monitoring"],
    "PMU & programme management": [
        "project management unit", "programme management unit", "program management unit",
        "project monitoring unit", "programme monitoring unit", "pmu consultant", "pmu consultants",
        "pmu consultancy", "pmu support", "hiring of pmu", "setting up of pmu", "establishment of pmu", "pmu for",
        "pmc", "project management consultancy", "programme management", "program management",
        "technical support unit", "state support unit", "project preparation", "epcm", "epmc"],
    "Policy, strategy & capacity building": [
        "strategy", "strategic plan", "roadmap", "road map", "action plan", "master plan", "vision document",
        "policy advisory", "policy advocacy", "policy formulation", "policy study", "policy review",
        "policy analysis", "policy framework", "policy support", "policy paper", "formulation of policy",
        "preparation of policy", "institutional strengthening", "institutional development",
        "capacity building", "capacity development", "training needs assessment", "concept note"],
}
SECTOR_THEMES = {
    "Investment promotion": ["investment promotion", "investor", "investment facilitation", "fdi", "investment summit",
                             "investment policy", "investment attraction", "investment mobilisation",
                             "investment mobilization", "sustainable investment", "investment opportunities"],
    "Exports & trade": ["export", "exports", "trade facilitation", "foreign trade", "market access", "trade policy",
                        "dgft", "export promotion"],
    "Industrial development & manufacturing": ["industrial development", "industrial policy", "manufacturing",
                                               "industrial park", "industrial corridor", "sez", "industrial estate",
                                               "make in india"],
    "MSME & clusters": ["msme", "msmes", "mse", "mses", "cluster development", "industrial cluster", "msme cluster",
                        "cluster based", "enterprise development", "entrepreneurship", "sme", "micro small", "udyam"],
    "Value chains": ["value chain", "value chains", "supply chain", "agri value chain", "commodity value chain",
                     "market systems", "commodity board"],
    "Logistics": ["logistics", "warehousing", "multimodal", "freight", "transport planning", "gati shakti"],
    "Standards & quality infrastructure": ["standardisation", "standardization", "standards development",
                                           "national standards", "technical regulation", "technical regulations",
                                           "quality infrastructure", "accreditation", "conformity assessment",
                                           "quality control order", "metrology", "zed certification", "zed"],
}
STRONG = ["consultancy", "consultancies", "consultant", "consultants", "consulting", "advisory", "advisor", "advisors",
          "adviser", "advisers", "transaction advisor", "transaction adviser", "knowledge partner",
          "management consultant", "technical assistance", "due diligence", "deloitte", "kpmg", "pwc",
          "pricewaterhousecoopers", "ernst & young", "ernst and young"]
SOLICIT = ["eoi", "reoi", "expression of interest", "expressions of interest", "rfp", "request for proposal",
           "request for proposals", "terms of reference"]
# goods / works / non-consulting services: gate (cap 10 unless the title carries a strong word or assignment theme)
NEGATIVE = [
    # works
    "construction", "civil work", "civil works", "works contract", "repair", "repairs", "repairing", "renovation",
    "road work", "building work", "electrical work", "plumbing", "painting", "roofing", "drainage work",
    "pipeline work", "earthwork", "dredging", "borewell", "erection", "cc road", "bituminous", "resurfacing",
    # goods
    "supply of", "supply and installation", "supply installation", "sitc", "procurement of goods",
    "procurement of", "purchase of", "spares", "spare parts", "fabrication of", "furniture", "laptops",
    "licences", "licenses", "software licence", "software license", "consumables", "printing", "books",
    "hardware", "stationery",
    # maintenance / operations
    "maintenance of", "annual maintenance", "amc", "camc", "cmc", "operation and maintenance", "o&m",
    "overhauling", "calibration services", "calibration", "testing services", "fitness for service",
    "inspection agency", "pre shipment inspection", "third party inspection",
    # non-consulting services
    "custom house agent", "water tanker", "soil investigation", "provn of", "sanitation", "waste collection",
    "garbage", "horticulture", "gardening", "pest control", "health checkup", "health check up", "courier",
    "managed print", "photocopier", "photocopy", "cloud services", "leased line", "leased lines",
    "dark fiber", "dark fibre", "social media", "creative design", "audio visual", "video production",
    "media agency", "call centre", "call center", "helpline", "travel services", "exhibition", "expo",
    "trade fair", "stand contractor", "tableau", "conference facilities", "pigging", "drill", "drilling",
    "drillship", "charter hire", "wellbore", "rig", "vendor", "vendors", "supplier", "suppliers",
    "insurance", "mediclaim", "disposal", "hotel", "travel", "translation", "interpretation services",
]
# never consulting, even when the word 'consultant' appears (manpower recruitment consultant, vehicle with driver ...)
HARD_NEGATIVE = [
    "manpower", "manpower outsourcing", "outsourcing of manpower", "off roll", "data entry operator",
    "security guards", "security guard", "security services", "security agency", "housekeeping", "catering",
    "hiring of vehicle", "hiring of vehicles", "vehicle hiring", "vehicle hire", "with driver", "along with driver",
    "diesel vehicle", "closed body", "car rental", "passenger vehicles", "transporter", "taxi", "cab",
    "sale of", "auction", "e auction", "tentage", "event management",
    "running of", "license basis", "licence basis", "transfer of technology",
    # IT build work is not consulting (product definition)
    "website development", "web development", "portal development", "software development",
    "application development", "development of management information system", "mis development",
    "development of mis",
]
# org-name and goods idioms that contain theme words but say nothing about the assignment
NEUTRALISE = [
    r"\bstudy (table|tables|chair|chairs|desk|lamp|material|materials|tour|centre|center|room|kit)s?\b",
    r"\bto study\b",
    r"\b(evaluation|development) (board|boards|kit|kits)\b",
    r"\b(technical|bid|financial) evaluation\b", r"\bevaluation (criteria|result|results)\b",
    r"\bresult of\b[^.]*\bevaluation\b",
    r"\bresearch (station|centre|center|institute|council|laboratory|lab|organisation|organization|fellow|associate|vessel)\b",
    r"\bexport promotion (council|department)\b", r"\bindustrial development (corporation|department|authority)\b",
    r"\bfor export\b", r"\bmatched keyword: [^|;]*",
    # R10: "PMC" as a municipal corporation (Pune, Panvel, Patna ...)
    r"\bmunicipal\s+corporation\s*\(?\s*pmc\b\s*\)?",
    r"\bpmc\s+(schools?|hospitals?|dispensar(y|ies)|wards?|prabhag|zones?|areas?|limits?|jurisdiction|gardens?|"
    r"propert(y|ies)|elections?|employees|main building|premises)\b",
]
# R10: goods wording the NEGATIVE phrases miss when a comma, "&" or another step sits between the words ("Supply,
# Installation and Commissioning of ...", "Supply & fixing", "Supply and delivery")
GOODS_IDIOM = re.compile(
    r"(?<!water )(?<!power )(?<!gas )(?<!energy )(?<!electricity )(?<![a-z0-9])suppl(?:y|ying) ?(?:,|&|and)? ?"
    r"(?:delivery|installation|erection|fixing|fitting|laying|testing|commissioning)(?![a-z0-9])")
GOODS_IDIOM_LABEL = "supply + installation/delivery wording"
MULTILATERAL = {"World Bank", "ADB", "UNDP", "AIIB", "UNIDO", "ITC", "GIZ India"}
# result / list notices are not opportunities
NON_OPPORTUNITY = ["list of empaneled", "list of empanelled", "shortlisted agencies", "shortlisted firms",
                   "result of", "results of", "final result"]
# development-agency feeds procure mostly consulting: their notices give sector themes assignment context
DEV_AGENCY = {"UNDP", "UNIDO", "GIZ India", "ITC", "ADB", "AIIB"}
GEM_SERVICE = re.compile(r"servic|hiring|consultan|custom bid|survey", re.I)
GEM_REF = re.compile(r"\s*\(GEM/\d{4}/[BR]/\d+\)\s*$", re.I)


def _norm(text):
    t = re.sub(r"([a-z])([A-Z])", r"\1 \2", text or "")          # CapacityBuilding -> Capacity Building
    t = t.lower().replace("’", "'")
    t = re.sub(r"[-_/–—]+", " ", t)
    for pat in NEUTRALISE:
        t = re.sub(pat, " ", t)
    return " " + re.sub(r"\s+", " ", t) + " "


@functools.lru_cache(maxsize=None)
def _word(k):
    return re.compile(rf"(?<![a-z0-9]){re.escape(k)}(?![a-z0-9])")


@functools.lru_cache(maxsize=None)
def _any(words):
    """One pass for a whole list: it finds a match exactly when one of the words matches, so a text without any of
    them skips the word-by-word checks (most rows, for most lists)."""
    return re.compile("(?<![a-z0-9])(?:" + "|".join(re.escape(k) for k in words) + ")(?![a-z0-9])")


def _hits(t, words):
    words = tuple(words)
    if not words or not _any(words).search(t):
        return []
    return [k for k in words if _word(k).search(t)]


def _subject(title, scope):
    title = title or ""
    scope = scope or ""
    if scope.strip().lower().startswith("matched keyword:"):
        scope = ""
    if scope and (scope[:60] == title[:60] or scope.startswith("Category: ")):
        scope = ""          # duplicates of the title (static sources, GeM 'Category: ...; Qty: ...')
    return title, scope


def score_v2(title, scope="", authority="", kind="", docs="", source=""):
    """Returns (relevance 0-100, themes, breakdown). authority is accepted only to show it is NOT scored."""
    title, scope = _subject(title, scope)
    tt = _norm(title)
    t = _norm(title + " " + scope)
    assign = {th: _hits(t, kws) for th, kws in ASSIGN_THEMES.items()}
    assign = {k: v for k, v in assign.items() if v}
    sector = {th: _hits(t, kws) for th, kws in SECTOR_THEMES.items()}
    sector = {k: v for k, v in sector.items() if v}
    strong = _hits(t, STRONG)
    solicit = _hits(t, SOLICIT)
    neg = _hits(t, NEGATIVE)
    if GOODS_IDIOM.search(t) and not any(k in ("supply and installation", "supply installation") for k in neg):
        neg = neg + [GOODS_IDIOM_LABEL]
    hard = _hits(t, HARD_NEGATIVE)
    kind = (kind or "").strip()
    gem_goods = source == "GeM" and not GEM_SERVICE.search(GEM_REF.sub("", title))
    kind_goods = kind in ("GO", "CW", "NC") or kind.upper().startswith("ITB")
    multilateral_eoi = source in MULTILATERAL and bool(_hits(t, ["expression of interest", "expressions of interest", "reoi"]))
    group_bonus = 15 if (kind == "CS" or kind.upper().startswith("RFP") or multilateral_eoi) else 0
    title_assign = bool(_hits(tt, STRONG)) or any(_hits(tt, kws) for kws in ASSIGN_THEMES.values())
    nonopp = _hits(tt, NON_OPPORTUNITY)
    dev_ctx = (source in DEV_AGENCY or kind == "CS") and not neg and not hard and not kind_goods
    context = bool(strong or assign or (solicit and not neg and not hard) or dev_ctx)
    s = 25 * len(assign) + (25 if context else 5) * len(sector)
    s += 55 if strong else 15 if solicit else 0
    s += group_bonus
    gate = ""
    if nonopp:
        gate = "result/list notice cap 10"
        s = min(s, 10)
    elif hard:
        gate = "hard-negative cap 10"
        s = min(s, 10)
    elif gem_goods or kind_goods or neg:
        if title_assign:
            gate = "goods/works -10 (consulting wording in title)"
            s -= 10
        else:
            gate = "goods/works cap 10"
            s = min(s, 10)
    base = max(0, min(100, s))
    try:
        has_rfp = bool((json.loads(docs or "{}") or {}).get("rfp"))
    except Exception:
        has_rfp = False
    final = min(100, base + 10) if (has_rfp and base >= 25) else base
    themes = ([CONSULTANCY_THEME] if strong and not hard and not (gate == "goods/works cap 10") else []) + \
        list(assign) + (list(sector) if context and final >= 25 else [])
    bd = {"assign": assign, "sector": sector, "sector_pts_each": 25 if context else 5, "strong": strong,
          "solicit": solicit if not strong else [], "group_bonus": group_bonus, "negative": neg, "hard": hard,
          "gem_goods": gem_goods, "kind_goods": kind_goods, "dev_ctx": dev_ctx, "nonopp": nonopp, "gate": gate, "raw": s, "rfp_boost": final - base,
          "final": final}
    return final, themes, bd


def drivers_v2(bd):
    out = []
    for th, ws in bd["assign"].items():
        out.append(f"+25 {th}[{','.join(ws)}]")
    for th, ws in bd["sector"].items():
        out.append(f"+{bd['sector_pts_each']} {th}[{','.join(ws)}]")
    if bd["strong"]:
        out.append(f"+55 strong[{','.join(bd['strong'])}]")
    elif bd["solicit"]:
        out.append(f"+15 solicit[{','.join(bd['solicit'])}]")
    if bd["group_bonus"]:
        out.append("+15 group")
    if bd["gate"]:
        why = bd["nonopp"] or bd["hard"] or bd["negative"] or (["GeM goods category"] if bd["gem_goods"] else ["procurement type"])
        out.append(f"{bd['gate']}[{','.join(why[:4])}]")
    if bd["rfp_boost"]:
        out.append("+10 rfp-doc")
    return " ".join(out) or "(no signal)"


# ---------------------------------------------------------------- additions for the app (not part of the frozen scorer)
def ptype(bd, kind=""):
    """A derived procurement type for display and the shadow view; it never overwrites `kind` (plan Phase 9 item 2)."""
    kind = (kind or "").strip().upper()
    if bd["nonopp"]:
        return "notice"
    if bd["hard"]:
        return "non-consulting service"
    if bd["kind_goods"]:
        return {"GO": "goods", "CW": "works", "NC": "non-consulting service"}.get(kind, "goods or works")
    if bd["gem_goods"]:
        return "goods"
    if bd["negative"]:
        return "goods or works"
    if bd["strong"] or bd["assign"] or kind == "CS" or bd["group_bonus"]:
        return "consulting"
    return ""


def detail(final, bd, kind=""):
    """The compact explanation stored in opp.score_detail: version, score, the words that gave or removed points."""
    return {"v": "rel-2", "score": final, "drivers": drivers_v2(bd), "gate": bd["gate"], "ptype": ptype(bd, kind),
            "rfp_boost": bd["rfp_boost"]}
