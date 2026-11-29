"""TLS verification policy for every outbound portal request (plan Phase 1 item 3: SEC-3, SRC-2).

Verification is ON for every host. Two explicit exceptions exist, both off unless configured:
  * certs/extra-ca.pem, if present: extra intermediate certificates for portals that send an incomplete chain. They
    are combined with certifi's roots, so normal hosts keep working.
  * config.toml [tls].insecure_hosts: hosts fetched WITHOUT verification. Each use is logged. Keep the list empty
    or minimal. It is never applied to World Bank, ADB, UNDP, GeM, Vercel, Blob or Telegram.
Browser pages (Playwright) follow the same list through ignore_https_errors(). TLS verification is never switched
off globally, and urllib3 warnings are not silenced.
"""
import logging
import os
import urllib.parse

log = logging.getLogger("tender_radar.tls")
HERE = os.path.dirname(os.path.abspath(__file__))
EXTRA_CA = os.path.join(HERE, "certs", "extra-ca.pem")
NEVER_INSECURE = ("worldbank.org", "adb.org", "undp.org", "gem.gov.in", "vercel.com", "vercel-storage.com",
                  "vercel.app", "telegram.org")
_insecure = set()
_bundle = None


def configure(cfg):
    """Load [tls].insecure_hosts from the config (called once per refresh)."""
    global _insecure
    hosts = {str(h).strip().lower() for h in ((cfg or {}).get("tls", {}) or {}).get("insecure_hosts", []) if str(h).strip()}
    _insecure = {h for h in hosts if not any(h == d or h.endswith("." + d) for d in NEVER_INSECURE)}


def _combined_bundle():
    """certifi roots plus certs/extra-ca.pem, written once to a temp file (requests needs one bundle path)."""
    global _bundle
    if _bundle is None:
        import certifi
        import tempfile
        with open(certifi.where(), "rb") as f:
            roots = f.read()
        with open(EXTRA_CA, "rb") as f:
            extra = f.read()
        fd, path = tempfile.mkstemp(prefix="tender_radar_ca_", suffix=".pem")
        with os.fdopen(fd, "wb") as f:
            f.write(roots + b"\n" + extra)
        _bundle = path
    return _bundle


def verify_for(url_or_host):
    """The value for requests' verify= for this URL or host: True, a CA bundle path, or False (listed hosts only)."""
    host = url_or_host
    if "://" in str(url_or_host):
        host = urllib.parse.urlsplit(url_or_host).hostname or ""
    host = str(host).lower()
    if host in _insecure:
        log.warning("TLS verification skipped for %s (listed in [tls].insecure_hosts)", host)
        return False
    if os.path.exists(EXTRA_CA):
        return _combined_bundle()
    return True


def ignore_https_errors(url_or_host):
    """Playwright's ignore_https_errors= for this URL: True only for a host listed in [tls].insecure_hosts (logged by
    verify_for). Browser pages check certificates like every other request."""
    return verify_for(url_or_host) is False


# certificate and handshake failures as requests/urllib3, libcurl (curl_cffi) and Chromium (Playwright) word them
TLS_ERROR_MARKERS = ("CERTIFICATE_VERIFY_FAILED", "SSL certificate problem", "net::ERR_CERT_", "net::ERR_SSL_")


def is_tls_error(exc):
    import requests
    return isinstance(exc, requests.exceptions.SSLError) or any(m in str(exc) for m in TLS_ERROR_MARKERS)
