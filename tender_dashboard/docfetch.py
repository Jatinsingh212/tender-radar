"""Safe document download for /api/doc (plan Phase 1 item 1: SEC-2, SEC-4, SEC-5, DOC-5, DOC-10, DOC-11, DOC-12).

A stored document URL is fetched only when:
  * the scheme is https, or http for a host listed in HTTP_HOSTS;
  * it has no user name or password and uses the default port;
  * its host is on the allowlist (decision D4): the hosts of every document captured so far plus the configured
    portal hosts, extendable with config.toml [docs].allowed_hosts_extra;
  * every address the host resolves to is public (private, loopback, link-local and cloud-metadata, CGNAT,
    multicast, reserved, IPv6 ULA and IPv4-mapped addresses are refused).
Redirects are followed by hand, at most MAX_HOPS, and each hop passes the same checks *before* it is requested.
The reply must be HTTP 200 and look like a document (magic bytes). Portal error pages and HTML are refused.
Known residual risk: DNS can change between the check and the connection (rebinding). Every hop is re-checked.
"""
import ipaddress
import os
import re
import socket
import time
import urllib.parse

import requests

MAX_HOPS = 5
CONNECT_TIMEOUT, READ_TIMEOUT = 10, 30
OVERALL_TIMEOUT = 60  # the whole download, all hops: a portal that trickles bytes cannot hold a worker for minutes
LOCAL_MAX_BYTES = 50 * 1024 * 1024
SERVERLESS_MAX_BYTES = 4 * 1024 * 1024   # Vercel caps function responses at about 4.5 MB
UA = {"User-Agent": "tender-dashboard/1.0 (document download)"}
LOCAL_FILES = {"NIC_2025_Final.pdf"}      # the only relative document value that may be served

HTTP_HOSTS = frozenset({"nid.edu", "www.nid.edu"})
DOC_HOSTS = frozenset({
    # hosts of documents captured up to 2026-11-26 (local database)
    "apeda.gov.in", "bidplus.gem.gov.in", "cochinshipyard.in", "content.dgft.gov.in", "dea.gov.in", "dfccil.com",
    "main.ecgc.in", "mpeda.gov.in", "nid.edu", "niftem.ac.in", "nirdpr.org.in", "ntpctender.ntpc.co.in",
    "pharmexcil.com", "plexconcil.org", "qciwebsitedata.s3.ap-south-1.amazonaws.com", "static.investindia.gov.in",
    "storage.unitedwebnetwork.com", "teaboard.gov.in", "tenders.bhel.com", "tenders.ongc.co.in", "www.adb.org",
    "www.aiib.org", "www.bis.gov.in", "www.dcmsme.gov.in", "www.dpiit.gov.in", "www.eximbankindia.in", "www.giz.de",
    "www.hindustanpetroleum.com", "www.iift.ac.in", "www.kvic.gov.in", "www.nabard.org", "www.niti.gov.in",
    "www.npcindia.gov.in", "www.nsic.co.in", "www.oil-india.com", "www.sidbi.in", "www.ungm.org", "www.unido.org",
    # sources and portals the scrapers read (documents can come from them)
    "eprocure.gov.in", "gem.gov.in", "search.worldbank.org", "projects.worldbank.org",
    "procurement-notices.undp.org", "www.undp.org", "apps.powergrid.in", "www.powergrid.in", "bharatpetroleum.in",
    "www.bharatpetroleum.in", "bel-india.in", "eprocurebel.co.in", "capexil.org", "coffeeboard.gov.in",
    "coirboard.gov.in", "dcmsme.gov.in", "finmin.nic.in", "gailonline.com", "gjepc.org", "hal-india.co.in",
    "hindustanpetroleum.com", "iift.ac.in", "indianspices.com", "info.eepcindia.org", "www.eepcindia.org",
    "iocl.com", "iocletenders.nic.in", "master-dpiit.digifootprint.gov.in", "msme.gov.in", "ntpc.co.in",
    "qcin.org", "recindia.nic.in", "www.recindia.nic.in", "rubberboard.gov.in", "sailtenders.co.in",
    "tobaccoboard.in", "www.bhel.com", "www.chemexcil.org", "www.dgft.gov.in", "www.ecgc.in", "www.fieo.org",
    "www.intracen.org", "www.investindia.gov.in", "www.makeinindia.com", "www.nid.edu", "www.srtepc.in",
    "www.startupindia.gov.in",
    # NIC-GeP state and PSU portals
    "arunachaltenders.gov.in", "assamtenders.gov.in", "ddtenders.gov.in", "eproc.cgstate.gov.in",
    "eproc.punjab.gov.in", "eproc.rajasthan.gov.in", "eproc2.bihar.gov.in", "eprocure.andaman.gov.in",
    "eprocure.goa.gov.in", "etender.up.nic.in", "etenders.chd.nic.in", "etenders.hry.nic.in",
    "etenders.kerala.gov.in", "govtprocurement.delhi.gov.in", "hptenders.gov.in", "jharkhandtenders.gov.in",
    "jktenders.gov.in", "kppp.karnataka.gov.in", "lakshadweep.gov.in", "mahatenders.gov.in", "manipurtenders.gov.in",
    "meghalayatenders.gov.in", "mizoramtenders.gov.in", "mptenders.gov.in", "nagalandtenders.gov.in",
    "pudutenders.gov.in", "sikkimtender.gov.in", "tender.apeprocurement.gov.in", "tender.nprocure.com",
    "tender.telangana.gov.in", "tenders.ladakh.gov.in", "tendersodisha.gov.in", "tntenders.gov.in",
    "tripuratenders.gov.in", "uktenders.gov.in", "wbtenders.gov.in",
})

MAGIC = [  # (prefix, extension, MIME type)
    (b"%PDF", ".pdf", "application/pdf"),
    (b"PK\x03\x04", ".zip", "application/zip"),
    (b"Rar!\x1a\x07", ".rar", "application/vnd.rar"),
    (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1", ".doc", "application/msword"),
    (b"7z\xbc\xaf\x27\x1c", ".7z", "application/x-7z-compressed"),
    (b"\x89PNG\r\n\x1a\n", ".png", "image/png"),
    (b"\xff\xd8\xff", ".jpg", "image/jpeg"),
]
OFFICE_ZIP = {".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
              ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
              ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation"}
OLE_EXT = {".xls": "application/vnd.ms-excel", ".doc": "application/msword"}


class DocError(Exception):
    """A refused or failed download. status is the HTTP status for the API reply."""

    def __init__(self, status, detail):
        super().__init__(detail)
        self.status, self.detail = status, detail


def allowed_hosts(cfg=None):
    extra = ((cfg or {}).get("docs", {}) or {}).get("allowed_hosts_extra", []) or []
    return DOC_HOSTS | {str(h).strip().lower() for h in extra if str(h).strip()}


def _public(host, port):
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError as e:
        raise DocError(502, f"could not resolve {host}: {type(e).__name__}") from None
    if not infos:
        raise DocError(502, f"could not resolve {host}")
    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split("%")[0])
        if not ip.is_global or ip.is_multicast or ip.is_reserved or ip.is_unspecified:
            raise DocError(403, f"refused: {host} resolves to a non-public address")


def check_url(url, hosts):
    """Raise DocError unless the URL passes the policy. Returns the parsed URL."""
    try:
        p = urllib.parse.urlsplit(url)
    except ValueError:
        raise DocError(403, "refused: unparseable document URL") from None
    host = (p.hostname or "").lower().rstrip(".")
    if p.scheme not in ("http", "https") or not host:
        raise DocError(403, "refused: only http(s) document links are fetched")
    if p.scheme == "http" and host not in HTTP_HOSTS:
        raise DocError(403, f"refused: {host} is only fetched over https")
    if p.username or p.password:
        raise DocError(403, "refused: document links with a user name are not fetched")
    try:
        port = p.port
    except ValueError:
        raise DocError(403, "refused: invalid port") from None
    if port not in (None, 80, 443):
        raise DocError(403, "refused: non-standard port")
    try:
        ipaddress.ip_address(host)
        raise DocError(403, "refused: document links to raw IP addresses are not fetched")
    except ValueError:
        pass
    if host not in hosts:
        raise DocError(403, f"refused: host not on the document allowlist: {host}")
    _public(host, port or (443 if p.scheme == "https" else 80))
    return p


def sniff(head, url):
    """(extension, MIME type) from the first bytes; None when it is not a recognised document."""
    url_ext = os.path.splitext(urllib.parse.urlsplit(url).path)[1].lower()
    for prefix, ext, mime in MAGIC:
        if head.startswith(prefix):
            if ext == ".zip" and url_ext in OFFICE_ZIP:
                return url_ext, OFFICE_ZIP[url_ext]
            if ext == ".doc" and url_ext in OLE_EXT:
                return url_ext, OLE_EXT[url_ext]
            return ext, mime
    return None


def looks_like_html(head):
    h = head[:2048].lstrip().lower()
    return h.startswith((b"<!doctype", b"<html", b"<?xml", b"<head", b"<body")) or b"<html" in h[:512]


def fetch(url, cfg=None, serverless=False, verify=True, session=None):
    """Download a validated document. Returns ("file", body, ext, mime, final_url), or ("redirect", final_url) when
    the file is too big to pass through on serverless. Raises DocError."""
    hosts = allowed_hosts(cfg)
    limit = SERVERLESS_MAX_BYTES if serverless else LOCAL_MAX_BYTES
    s = session or requests.Session()
    current = url
    deadline = time.monotonic() + OVERALL_TIMEOUT
    for _hop in range(MAX_HOPS + 1):
        if time.monotonic() > deadline:
            raise DocError(504, "the portal is too slow to send the document")
        check_url(current, hosts)
        try:
            r = s.get(current, headers=UA, timeout=(CONNECT_TIMEOUT, READ_TIMEOUT), stream=True,
                      allow_redirects=False, verify=verify(current) if callable(verify) else verify)
        except requests.exceptions.SSLError:
            raise DocError(502, "the portal's TLS certificate could not be verified") from None
        except requests.exceptions.Timeout:
            raise DocError(504, "the portal did not answer in time") from None
        except requests.exceptions.RequestException as e:
            raise DocError(502, f"could not reach the portal: {type(e).__name__}") from None
        if r.status_code in (301, 302, 303, 307, 308):
            loc = r.headers.get("Location", "")
            r.close()
            if not loc:
                raise DocError(502, "the portal redirected without a location")
            current = urllib.parse.urljoin(current, loc)
            continue
        try:
            if r.status_code != 200:
                raise DocError(502, f"the portal answered HTTP {r.status_code} instead of the document")
            length = r.headers.get("Content-Length")
            if length and length.isdigit() and int(length) > limit:
                if serverless:
                    return ("redirect", current)
                raise DocError(413, "the document is larger than 50 MB")
            chunks, total = [], 0
            try:
                for chunk in r.iter_content(65536):
                    total += len(chunk)
                    if total > limit:
                        if serverless:
                            return ("redirect", current)
                        raise DocError(413, "the document is larger than 50 MB")
                    if time.monotonic() > deadline:
                        raise DocError(504, "the portal is sending the document too slowly")
                    chunks.append(chunk)
            except requests.exceptions.Timeout:
                raise DocError(504, "the portal stopped sending the document") from None
            except requests.exceptions.RequestException as e:  # reset, broken chunking, bad encoding mid-body
                raise DocError(502, f"the download from the portal broke off: {type(e).__name__}") from None
            body = b"".join(chunks)
        finally:
            r.close()
        kind = sniff(body[:16], current)
        if kind is None:
            if looks_like_html(body):
                raise DocError(502, "the portal returned a web page instead of the document")
            raise DocError(502, "the portal returned something that is not a recognised document")
        return ("file", body, kind[0], kind[1], current)
    raise DocError(502, "too many redirects")


_SAFE = re.compile(r"[^A-Za-z0-9._-]+")


def filename(reference, title, which, ext):
    base = (reference or title or "tender").strip()
    base = _SAFE.sub("_", base).strip("._")[:70] or "tender"
    return f"{base}_{which}{ext}"


def content_disposition(name):
    ascii_name = name.encode("ascii", "replace").decode("ascii").replace("?", "_").replace('"', "")
    return f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{urllib.parse.quote(name)}"


def valid_doc_value(v):
    """True for the document values upsert may store: http(s) URLs, or the one bundled local file."""
    if not v:
        return True
    v = str(v).strip()
    if re.match(r"(?i)^https?://", v):
        return True
    return v.lstrip("/") in LOCAL_FILES
