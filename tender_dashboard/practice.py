"""Practice-area relevance (scorer "v3"): only tenders for the six solution workstreams the team works in.

Owner, 2026-12-28, with a slide ("Enablers - Solution Workstreams"): "we need tenders of only these nothing else".
v2 (relevance_v2.py) asked "is this consulting work?" and gave any consultancy 55 points, so architects, soil tests,
NABL accreditation and accounting advisers passed. v3 asks two questions, and both must be answered yes:

  1. SUBJECT  does the title (or scope) name something from one of the six areas on the slide?
  2. WORK     is it advisory work (consultancy, study, strategy, evaluation, PMU, transaction advice ...)?

How the subject counts:
  * CORE words name an area on their own ("investment promotion", "ease of doing business", "free trade agreement");
  * BROAD words need more care ("policy", "export", "capacity building", "impact assessment"): they count only when the
    title has nothing from OFF_TOPIC (roads, power plants, hospitals ...);
  * OFF_ALWAYS (architects, soil tests, certificates, audits, recruitment, software ...) is never ours, whatever else
    the title says;
  * GeM titles are often only a category ("Hiring of Consultants - ... - Management Consultants; Project Management").
    When such a title names no subject at all, the BUYER may: a consultancy for an industries, MSME, startup, skills,
    planning, commerce or investment department is shown with a low score (BUYER_SCORE).

Goods, works and non-consulting services are left out with v2's own word lists. The score orders "Best match"; the
page and the alerts use the same threshold as before (25). Scores and areas say why in `detail()`.
"""
import functools
import json
import re

import relevance_v2 as v2

VERSION = "rel-3"
COMPETE = "Global Economic Competitiveness"
ENABLE = "Business Enabling Environment"
STARTUP = "Entrepreneurship Ecosystem"
INDUSTRY = "Industrial Development"
INVEST = "Investment Attraction"
TRADE = "Global Trade & Tax"
AREAS = (COMPETE, ENABLE, STARTUP, INDUSTRY, INVEST, TRADE)   # in the slide's order

# Text is normalised first (v2._norm): lower case, "-", "/" and "_" become spaces.
CORE = {
    COMPETE: [
        r"competitiveness", r"global innovation index", r"b ready", r"business ready (index|report|project)",
        r"(global|international|state|district) rankings?", r"ranking (framework|of states|of districts)",
        r"economic (growth|diversification|modell?ing|outlook|transformation|valuation|master ?plan|advisory|policy|"
        r"development (strategy|plan|policy|roadmap|framework))",
        r"macro ?economic\w*", r"econometric\w*", r"gdp", r"gsdp", r"gross (state |district )?domestic product",
        r"trillion (dollar |usd )?economy", r"viksit \w+( 2047)?", r"vision (document|2030|2036|2040|2047|plan)",
    ],
    ENABLE: [
        r"ease of doing (business|research)", r"eodb", r"doing business", r"brap",
        r"business reforms?( action plan)?",
        r"business (enabling|regulatory) (environment|reforms?|framework)",
        r"regulatory (reforms?|impact|frameworks?|simplification|guillotine|burden|review|assessment)",
        r"cost of regulation", r"compliance (burden|reduction)", r"decriminali[sz]ation", r"deregulation",
        r"single window (system|clearance|portal|mechanism)",
        r"policy (formulation|development|framework|design|reforms?|drafting|advisory|support|research|unit|cell)",
        r"(formulation|drafting|preparation|development|design|review|revision) of [a-z0-9 &,]{0,60}polic(y|ies)",
        r"governance (reforms?|framework|integration|improvement|advisory|strategy)", r"good governance",
        r"(public |citizen )?service delivery (improvement|framework|reforms?|assessment|system)",
        r"institutional (strengthening|development|reforms?|capacity)",
        r"public financ(e|ial) (management|reforms?)",
        r"(industrial|fiscal|sectoral|investment) (incentives?|stimulus)", r"incentives? (policy|framework|scheme)",
        r"grants? (management|administration|making)",
    ],
    STARTUP: [
        r"start ?ups?", r"entrepreneur\w*", r"incubat(ion|ors?|ees?)",
        r"accelerat(or|ion) (programme|program|support)s?",
        r"social enterprises?", r"venture (capital|fund)s?", r"fund of funds", r"seed fund",
        r"fund manage(r|ment)s?", r"niif", r"swamih",
        r"(sme|startup|innovation|alternative investment|credit guarantee) funds?",
        r"innovation (hub|ecosystem|policy|mission|cent(re|er)|fund|challenge|strategy)",
        r"skill gap", r"skill(s|ing)? (strategy|policy|plan|ecosystem|mission)", r"employability",
        r"sc st hub", r"job creation", r"employment (generation|strategy|policy)", r"livelihoods?",
        r"(out|labour|labor|rural|distress|reverse) migration", r"student (success|start ?ups?)",
    ],
    INDUSTRY: [
        r"value chains?",
        r"industrial (parks?|estates?|corridors?|areas?|clusters?|zones?|townships?|regions?|cit(y|ies)|"
        r"nodes?|polic(y|ies)|development|infrastructure|strategy|master ?plan|promotion|land bank|sector)",
        r"special economic zones?", r"sez", r"special investment (zones?|regions?)",
        r"economic (zones?|corridors?|regions?)", r"free trade (and )?(warehousing )?zones?", r"ftwz",
        r"manufacturing (zones?|clusters?|polic(y|ies)|hubs?|ecosystem|strategy|sector|competitiveness)",
        r"make in india", r"production linked incentive", r"pli scheme", r"msmes?", r"mses?",
        r"micro small( and| &)? medium", r"cluster (development|based|stud(y|ies)|mapping|diagnostics?)", r"common facility cent(re|er)",
        r"enterprise development", r"smart cit(y|ies)", r"ppp", r"public private partnerships?",
        r"transaction ((cum|and) [a-z]+ )?advis(or|er|ory)s?( services)?", r"transaction structuring", r"viability gap",
        r"asset moneti[sz]ation", r"(setting up|establish\w*)( [a-z0-9]+){0,8} gift city",
        r"(logistics|textile|apparel|food|pharma|bulk drug|medical devices?|electronics|jewellery|agro|toy|leather|"
        r"chemical|plastic|film|mega|plug and play|petrochemical|semiconductor) (parks?|cit(y|ies)|hubs?)",
        r"capital (programmes?|programs?|projects?) (advisory|management|monitoring)",
        r"infrastructure (advisory|pipeline|master ?plan|strategy|investment plan)",
    ],
    INVEST: [
        r"investment (promotion|facilitation|attraction|summit|polic(y|ies)|climate|strategy|outreach|reali[sz]ation|"
        r"retention|aftercare|opportunit(y|ies)|mobili[sz]ation|pipeline|ecosystem|readiness|proposals?)",
        r"investors? (summit|outreach|facilitation|meets?|roadshows?|connect|aftercare|grievance)",
        r"fdi", r"foreign (direct )?investments?",
        r"(sustainable|green|climate|impact) (investment|investing|finance)",
        r"location (advisory|assessment|analysis|strategy)", r"site selection", r"road ?shows?",
    ],
    TRADE: [
        r"trade (polic(y|ies)|facilitation|agreements?|reforms?|promotion|performance|corridors?|logistics|"
        r"diversification|competitiveness|strategy|remed(y|ies)|integration|negotiations?|barriers?|analysis|data)",
        r"free trade agreements?", r"fta", r"ftas", r"cepa", r"ceca", r"wto", r"non tariff( measures?| barriers?)?",
        r"ntms?", r"sps( and tbt)? (measures?|compliance)", r"technical barriers", r"rules of origin",
        r"(foreign|international|external|cross border|global|bilateral) trade",
        r"exports? (promotion|strategy|polic(y|ies)|competitiveness|diversification|potential|development|hubs?|readiness|"
        r"preparedness|markets?|ecosystem|action plan|plan|basket|credit study)", r"districts? as export hubs?",
        r"market access", r"global markets?( opportunities)?", r"time release stud(y|ies)",
        r"customs (reforms?|moderni[sz]ation|procedures?|advisory|tariff)",
        r"logistics (polic(y|ies)|performance|efficiency|master ?plan|strategy|costs?|action plan|plan|ease)",
        r"city logistics", r"gati ?shakti", r"multi ?modal logistics", r"business process analysis",
        r"import substitution",
        r"(indirect tax|customs duty|tariff) (advisory|reforms?|structure|rationali[sz]ation)",
    ],
}
BROAD = {
    COMPETE: [r"economic"],
    ENABLE: [r"polic(y|ies)", r"governance", r"reforms?", r"capacity (building|development)",
             r"impact (assessment|evaluation)", r"third party evaluation", r"(mid|end) (term|line) evaluation",
             r"(evaluation|assessment|review) (study )?of [a-z0-9 ,&'()]{0,80}(schemes?|programmes?|programs?|mission|yojana|"
             r"polic(y|ies)|act|order)", r"(scheme|programme|program|policy) (evaluation|assessment|review)",
             r"(programme|program|project) (management|monitoring) unit", r"pmu", r"technical support unit",
             r"state support unit", r"stimulus", r"subsid(y|ies)", r"schemes?", r"yojana"],
    STARTUP: [r"skill (development|training)", r"skilling", r"employment", r"innovation", r"apprenticeship",
              r"funds?"],
    INDUSTRY: [r"industr(y|ies)", r"manufacturing", r"supply chains?", r"urban (transformation|economy|development)",
               r"tourism (polic(y|ies)|master ?plan|strategy|circuit)"],
    INVEST: [r"investments?", r"investors?"],
    TRADE: [r"exports?", r"exporters?", r"trade", r"logistics", r"customs"],
}
# What the work must be. Strong words are advisory on their own; weak ones say "a study or plan is wanted".
WORK_STRONG = [
    r"consultan(t|ts|cy|cies)", r"consulting", r"advis(or|ors|er|ers|ory)", r"knowledge partners?",
    r"technical assistance", r"transaction advis(or|er|ory)", r"pmu", r"pmc", r"think ?tank",
    r"(project|programme|program) (management|monitoring) (unit|consultan\w+|agency|services|support)",
    r"(technical|state) support unit",
]
WORK = WORK_STRONG + [
    r"stud(y|ies)", r"survey", r"research", r"evaluation", r"assessments?", r"diagnostics?", r"(pre )?feasibility",
    r"dpr",
    r"detailed project report", r"strateg(y|ies|ic)", r"road ?maps?",
    r"(action|master|business|strategic|perspective) ?plan",
    r"mapping", r"analysis", r"benchmarking", r"framework", r"capacity (building|development)", r"white ?paper",
    r"policy (formulation|drafting|support|unit|cell|research|advisory|review|design|development|framework|study)",
    r"(formulation|drafting|preparation|review|revision) of", r"institutional strengthening",
    r"programme management", r"program management",
    r"terms of reference", r"operations? (and|&) management", r"implementation (agency|partner|support)",
]
# These only say that bids are invited. Enough for a subject like "investors summit" or "startup policy"; not for a
# THIN one, which also names a place or a way of paying ("RFP for a hotel on PPP basis", "road in an industrial area").
SOLICIT = [
    r"expressions? of interest", r"r?eoi", r"rfp", r"requests? for proposals?",
    r"(selection|engagement|hiring|appointment|empanell?ment|onboarding) of (an? |the )?([a-z]+ ){0,3}"
    r"(agency|agencies|firms?|partners?|institutions?|organi[sz]ations?|experts?|managers?|incubators?)",
]
THIN = re.compile(r"ppp|public private partnerships?|smart cit(y|ies)|msmes?|mses?|micro small.*|sez|make in india|"
                  r"special economic zones?|industrial (parks?|estates?|areas?|clusters?|zones?|townships?|regions?|cit(y|ies)|"
                  r"nodes?|infrastructure|sector)|[a-z ]+ (parks?|cit(y|ies)|hubs?)")
# Advice on a deal stays ours when it comes with legal work or is about buying a share of a company (2027-01-01: a
# shipyard's "transaction cum legal advisory services" was left out).
DEAL = re.compile(r"\btransaction ((cum|and) [a-z]+ )?advis(or|er|ory)")
DEAL_WORDS = ("legal", "equity stake")
# A training provider or an NGO does the work itself; with a strong word of WORK (consultants, a PMU) advice is wanted too.
PROVIDERS = [
    r"(empanell?ment|selection|engagement|hiring) of (an? )?([a-z]+ )?(training partners?|ngos?|non governmental organi[sz]ations?)",
    r"^ ?training partners?",
]
OFF_ALWAYS = [
    # engineering, buildings and ground surveys
    r"architects?", r"architectural", r"arch drg", r"structural", r"soil", r"geo ?technical", r"geological",
    r"topographical",
    r"bathymetr\w+", r"hydro ?(graph|geolog|log(?!y project))\w+", r"contour", r"land survey", r"interior (design|works?)", r"landscap\w+",
    r"mep",
    r"engineering (design|consultan\w+|services)", r"design (and|&) engineering", r"epcm?", r"epmc",
    r"vetting of (design|drawing)s?",
    r"drawings?", r"boq",
    # environment clearances, certificates, tests
    r"eia", r"environmental? (impact|clearance|base ?line|audit|monitoring)", r"environmental consultan\w+",
    r"social impact (assessment|evaluation)",
    r"cumulative impact", r"esia", r"esmp", r"haccp", r"nabl", r"nabh",
    r"iso( iec)? ?\d{4,5}", r"iso certification", r"certification (agency|body|service)", r"accreditation",
    r"calibration",
    r"api ?\d{3}", r"hazop", r"non destructive",
    # audits, accounts, law, staff
    r"audit\w*", r"chartered accountants?", r"ind as", r"accounting",
    r"book ?keeping", r"gst (return|filing|consultant|compliance|audit)", r"income tax", r"tds", r"actuar\w+",
    r"valuers?",
    r"legal", r"law firms?", r"advocates?", r"arbitration", r"hr", r"recruitment", r"payroll",
    r"executive search", r"assessment cent(re|er)", r"equity stake", r"merchant bankers?", r"registrar and share",
    r"reali[sz]able value", r"pension fund", r"provident fund", r"gratuity", r"mutual funds?", r"sinking fund",
    r"treasury",
    # IT build and operation
    r"software", r"erp", r"sap", r"cyber", r"data cent(re|er)s?", r"cloud", r"websites?", r"mobile app(lication)?s?",
    r"data (migration|protection|privacy)", r"personal data", r"enterprise architect\w*",
    r"it (strategy|consultan\w+|infrastructure)", r"hpc", r"server",
    # other goods-like or commercial wording
    r"content creation", r"creative (agency|design)", r"promotional (activities|material)", r"conferences?",
    r"cargo terminals?",
    r"anchor industry partner", r"master franchisee", r"concession(aire)?s?", r"(private |project )?developers?",
    r"office space", r"premises required", r"on lease", r"lease (of|or)",
    r"land lease", r"parking", r"canteen", r"advertis\w+", r"insurance", r"liability", r"tariff bid",
    r"investment casting",
    r"investment (material|powder)",
    r"(bod|co2|shaking|shaker|neonatal|infant|egg|laboratory|lab|bacteriological) incubators?",
    r"incubators? (shaker|shaking|bod|bacteriological)",
    r"trade (fair|licen[cs]e|test|apprentice|union|waste|mark)s?",
    r"custom house agent", r"freight", r"export of [a-z ]{0,30}(barrels|containers|cargo|consignments?)",
    r"data export",
    r"raw data", r"pmu (and|&) relay", r"phasor", r"interview|walk in",
]
OFF_TOPIC = [
    r"roads?", r"highways?", r"bridges?", r"flyovers?", r"tunnels?", r"railway siding", r"railways?", r"metro rail",
    r"runway",
    r"(?<!capacity )(?<!skill )(?<!skills )(?<!institution )(?<!team )buildings?", r"staff quarters", r"hostels?",
    r"sewer\w*", r"sewage", r"stp", r"drainage", r"water supply", r"drinking water",
    r"irrigation", r"reservoir", r"dams?", r"canals?", r"barrage", r"legacy waste", r"solid waste",
    r"electrification",
    r"sub ?stations?", r"transmission", r"pumping", r"e governance", r"thermal", r"boilers?", r"turbines?",
    r"pipelines?", r"tanks?", r"refinery",
    r"compressors?", r"coal", r"min(es?|ing)", r"nuclear", r"hydro(power| power| electric)?", r"solar",
    r"wind power", r"ammonia",
    r"urea", r"fertili[sz]er", r"petroleum", r"vessels?", r"ships?", r"lighthouse", r"aircraft", r"ammunition",
    r"plant",
    r"machinery", r"equipment", r"radiators?", r"hospitals?", r"medical", r"clinical", r"disease", r"health",
    r"vaccine",
    r"nutrition", r"ncd", r"forest\w*", r"wildlife", r"tiger", r"biodiversity", r"village level",
    r"circular economy", r"csr",
    r"technology consultants?", r"building and construction", r"iron ore",
    r"stock survey", r"volumetric", r"sanitation", r"elections?", r"tourist (guest|bungalow)",
]
# A document or a list on a portal's page, not something to bid for.
NOT_A_TENDER = [r"(final|annual|evaluation|assessment|study|draft) reports? (\d|for the year|of 20)",
                r"final report", r"annual report",
                r"start ?up policy( 20\d\d)?", r"minutes of", r"procurement plan", r"general procurement notice",
                r"holiday list",
                r"(citizen|citizens) charter", r"award of (contract|work)", r"contract awarded", r"cancell?ation of"]
# Every buyer's boilerplate says these (MSE exemption, startup relaxation, Make in India preference): not a subject.
_BOILERPLATE = re.compile(r"\b(make in india|ppp|mii|mses?|msmes?|start ?ups?|udyam|nsic|micro (and )?small[a-z ]*enterprises?)\b")
# A buyer whose consultancies are ours when the title names no subject (the owner's six areas again).
BUYERS = [
    (TRADE, r"foreign trade|dgft|export|department of commerce|customs|trade promotion"),
    (INVEST, r"invest(ment)? |investment promotion|invest india|economic affairs"),
    (STARTUP, r"start ?up|skill|entrepreneur|innovation (council|mission)|employment|livelihood"),
    (INDUSTRY, r"msme|micro small|small industr|industrial (development|infrastructure|corridor)|industries|industry|"
               r"internal trade|smart city|textiles|heavy industries"),
    (COMPETE, r"planning (department|board|commission)|niti aayog|economics|statistics"),
    (ENABLE, r"administrative reforms|good governance|general administration|programme implementation"),
]
BUYER_SCORE = 35
# A company under such a ministry (BHEL under Heavy Industries) buys engineering advice, unless it is a promotion body.
_COMPANY = re.compile(r"\b(limited|ltd)\b")
_PROMOTER = re.compile(r"invest|industrial|export|smart city|skill|msme|small industr|start ?up")

# GeM's service categories: the words before the dash describe the category, not the tender.
_GEM_ADVISORY = re.compile(r"^\s*(hiring of consultants?|hiring of consultancy services?|consultants?|"
                           r"survey or market research services?[^-]*|csr project monitoring[^-]*)\s*"
                           r"(-\s*(milestone/deliverable|percentage|lump ?sum|manpower|per person per month)[^-]*based\s*)?-\s*", re.I)
_GEM_NEXT = re.compile(r",\s*hiring of consultan(ts|cy services?)\s*-\s*[a-z/ ]{0,40}based\s*-\s*", re.I)  # a second post of the bid
_GEM_PLAIN = re.compile(r"(custom bid for services|facility management services?\s*-\s*lump ?sum based|"
                        r"hiring of third[- ]party inspection agency|financial advisory services?|outsourcing delivery of public service as a project)\s*-\s*", re.I)
_GEM_REVENUE = re.compile(r"revenue based services|h1 evaluation", re.I)
# Words of a title that name no subject: "as per RFP", and the choices of GeM's own form (kind of consultant, field of
# work, place, qualification). A bid of DPIIT made only of these was left out until 2027-01-01.
_VAGUE = re.compile(r"(?<![a-z])(?:consultan(?:cy|ts?)(?: services?| support)?|consulting|management|managment|projects?|program(?:me)?s?|"
                    r"program design|strategy consultants?|organi[sz]ation(?:al)?(?: restructuring| change| design)*|"
                    r"market(?: research)?(?: analysts?)?|research analysts?|contract management|financial management|procurement|"
                    r"team leader|support staff|(?:senior|mid|junior) level|(?:post )?graduate|domain|knowledge|expertise|with|"
                    r"subject matter|functional|experts?|as per|scope of work|scope|rfp|rfq|nit|atc|tor|t&c|terms and conditions|tender|"
                    r"enclosed|specified|hybrid|onsite|offsite|on site|off site|yes|no|na|undefined|not applicable|others?|"
                    r"quantitative|qualitative|buyer|bid|documents?|attached|details?|of|and|in|the|for|preparation|process|"
                    r"dpr|services?|hiring|agency|firms?)(?![a-z])|[^a-z ]", re.I)
_CLEAN = [(re.compile(p), " ") for p in (
    r"\bsocio economic\b", r"\btechno (economic|commercial|financial)\b",
    r"\b(for|under|through|of) (the )?gem portal\b",
    r"\bpolicy (no|number|period|holder)\b", r"\bprocurement policy\b(?! for ms)", r"\bplanning and advisory\b")]


@functools.lru_cache(maxsize=None)
def _rx(words):
    return re.compile(r"(?<![a-z0-9])(?:" + "|".join(words) + r")(?![a-z0-9])")


def _find(words, text):
    return sorted({m.group(0).strip() for m in _rx(tuple(words)).finditer(text)})


def _text(raw):
    t = v2._norm(raw)
    for rx, to in _CLEAN:
        t = rx.sub(to, t)
    return re.sub(r"\s+", " ", t)


def score_v3(title, scope="", authority="", kind="", docs="", source="", base=None):
    """(relevance 0-100, areas, breakdown). 25 or more means the tender is for one of the six areas. base: the v2
    breakdown of the same tender when the caller already has it. Stops at the first check that settles it: most stored
    rows are goods, and a full rescore has to fit into a cloud run."""
    base = base or v2.score_v2(title, scope, authority, kind, docs, source)[2]
    title, scope = v2._subject(title, scope)
    bd = {"areas": [], "words": {}, "work": [], "why_not": "", "buyer": False, "rfp_boost": 0, "final": 0}

    def out(why, score=0):
        bd.update(why_not=why, final=score)
        return score, [], bd

    gem_advisory = bool(source == "GeM" and _GEM_ADVISORY.search(title))
    # GeM: a service names its category first; a long list of articles may still contain the word "service" somewhere
    gem_list = source == "GeM" and not gem_advisory and not v2.GEM_SERVICE.search(title[:80])
    if base["nonopp"]:
        return out("a result, report or plan, not a tender")
    if _GEM_REVENUE.search(title):
        return out("revenue contract (shop, parking, lease)")
    if base["hard"] or base["kind_goods"] or base["gem_goods"] or gem_list:
        return out("goods, works or a non-consulting service")
    bare = _GEM_NEXT.sub("; ", _GEM_PLAIN.sub("", _GEM_ADVISORY.sub("", v2.GEM_REF.sub("", title))))
    tt = _text(bare)
    if _find(NOT_A_TENDER, tt):
        return out("a result, report or plan, not a tender")
    if off := [w for w in _find(OFF_ALWAYS, tt) if not (w in DEAL_WORDS and DEAL.search(tt))]:
        return out("not our work: " + ", ".join(off[:3]))
    if (off := _find(PROVIDERS, tt)) and not _find(WORK_STRONG, tt):
        return out("not our work: " + off[0])

    t = tt + _BOILERPLATE.sub(" ", _text(scope))
    off_topic, strong = _find(OFF_TOPIC, tt), _find(WORK_STRONG, t)
    dev = kind == "CS" or (kind or "").upper().startswith("RFP") or source in v2.DEV_AGENCY
    study = strong or _find(WORK, t) or (["category"] if gem_advisory else [])
    work = study or _find(SOLICIT, t) or (["agency notice"] if dev else [])
    core = {a: h for a in AREAS if (h := _find(CORE[a], tt))}
    thin = []
    if core and (off_topic or not study) and all(THIN.fullmatch(w) for h in core.values() for w in h):
        core, thin = {}, sorted(w for h in core.values() for w in h)
    broad = {} if core else {a: h for a in AREAS if (h := _find(BROAD[a], tt))}
    in_scope = {} if core or broad else {a: h for a in AREAS if (h := _find(CORE[a], t))}
    subject = core or broad or in_scope
    # a goods or works word (not one from GeM's category name): only a named area with advisory work outweighs it
    if work and (subject or strong or gem_advisory) and not (core and (strong or gem_advisory)):
        if negative := v2.score_v2(bare, scope, "", kind, "", source)[2]["negative"]:
            return out("goods or works wording: " + ", ".join(negative[:3]))
    s = 0
    if core and work:
        areas, s = list(core), 70
    elif thin:
        return out("only a place or a payment model: " + ", ".join(thin[:3]))
    elif subject and off_topic:
        return out("off topic: " + ", ".join(off_topic[:3]))
    elif subject and work:
        areas, s = list(subject), 50 if broad else 45
    elif subject:
        return out("names an area but no advisory work")
    elif (gem_advisory or strong) and not off_topic and len(_VAGUE.sub(" ", tt).split()) <= 1:
        buyer = " " + (authority or "").lower() + " "
        body = buyer.rsplit("/", 1)[-1]
        areas = [] if _COMPANY.search(body) and not _PROMOTER.search(body) else \
            [a for a, rx in BUYERS if re.search(rx, buyer)][:1]
        if not areas:
            return out("a consultancy without a stated subject", 10)
        bd["buyer"] = True
    else:
        return out("advisory work outside the six areas" if work else "")
    s = BUYER_SCORE if bd["buyer"] else s + (10 if strong or gem_advisory else 0) + 5 * min(2, len(areas) - 1)
    try:
        bd["rfp_boost"] = 10 if (json.loads(docs or "{}") or {}).get("rfp") else 0
    except Exception:
        pass
    final = min(100, s + bd["rfp_boost"])
    bd.update(areas=areas, words=subject, work=work[:4], final=final)
    return final, areas, bd


def drivers(bd):
    if not bd["areas"]:
        return bd["why_not"] or "(no signal)"
    if bd["buyer"]:
        return f"{bd['areas'][0]}: from the buyer, the title names no subject"
    return "; ".join(f"{a}[{', '.join(bd['words'].get(a, [])[:4])}]" for a in bd["areas"]) + f" + work[{', '.join(bd['work'][:3])}]" \
        + (" + rfp-doc" if bd["rfp_boost"] else "")


def judge(title, scope="", authority="", kind="", docs="", source="", base=None):
    """(relevance, areas, {"v3", "areas", "why"}): the score and the short explanation stored in opp.score_detail."""
    final, areas, bd = score_v3(title, scope, authority, kind, docs, source, base)
    return final, areas, {"v3": final, "areas": areas, "why": drivers(bd)}


# What GeM is searched for, always ONE word. GeM finds a bid when ANY word of the search stands, as a whole word, in the
# bid's title or the buyer's name (seen on 2,200 stored bids, 2027-01-01). "hiring of consultants" therefore brought taxis,
# buses and trucks (9 of 77 were consultancies), and "skill development" or "smart city" nothing of theirs, while all
# 126 bids of "consultancy" have that word. Singular and plural are different words to GeM.
# {word: pages of new bids a run reads at most}. EVERY run searches the first list: the words of GeM's own categories
# ("Hiring of Consultants", "Hiring of Consultancy Services", "... Program evaluation or assessment survey ...",
# "Financial Advisory Services"). A cloud run takes a slice of the second list, and the next run goes on from there.
SEARCH_ALWAYS = {"consultants": 6, "consultancy": 6, "consultant": 4, "evaluation": 4, "advisory": 2, "study": 3, "PMU": 2}
CLOUD_SLICE = 10   # words of SEARCH_ROTATE per cloud run
SEARCH_ROTATE = [
    "investment", "policy", "startup", "transaction", "DPR", "feasibility", "strategy", "MSME", "PPP", "export",
    "advisor", "consulting", "assessment", "investor", "economic", "incubation", "entrepreneurship", "cluster", "trade",
    "RFP",
    "investors", "startups", "innovation", "logistics", "governance", "regulatory", "roadmap", "livelihood", "SEZ",
    "commerce",
    "competitiveness", "reforms", "summit", "roadshow", "exports", "skilling", "institutional", "grant", "knowledge",
    "empanelment", "schemes", "economy", "benchmarking", "agency",
]


def gem_searches(take=None, start=0):
    """({word: most pages of new bids} of this run, where the next run starts). take=None is every word (the PC, no time
    budget)."""
    n = len(SEARCH_ROTATE)
    take = n if take is None else max(1, min(int(take), n))
    start = int(start or 0) % n
    return {**SEARCH_ALWAYS, **dict.fromkeys((SEARCH_ROTATE[start:] + SEARCH_ROTATE[:start])[:take], 3)}, (start + take) % n
