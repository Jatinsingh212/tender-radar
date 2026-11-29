"""Value-blind inventory of Tender Radar's credential values.

Values are loaded into memory only, so other tools can look for them in files or redact them. Nothing here prints,
logs or returns a value in a form meant for display: callers get counts and labels such as
"config.toml:push.push_key". Never add a code path that prints a value.

Sources: tender_dashboard/config.toml, config.local.toml, root gem_watch.toml (keys ending in key/token/secret/
password), the .env* files in the root and tender_dashboard/, and any .vercel_deploy_token file.
"""
import os
import re
import tomllib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TD = os.path.join(ROOT, "tender_dashboard")
MIN_LEN = 8
SECRET_KEY = re.compile(r"(^|_)(key|token|secret|password|passwd|pwd)$", re.I)

CREDENTIAL_TOML = [os.path.join(TD, "config.toml"), os.path.join(TD, "config.local.toml"),
                   os.path.join(ROOT, "gem_watch.toml")]
ENV_FILES = [os.path.join(d, n) for d in (ROOT, TD)
             for n in (".env", ".env.local", ".env.secrets", ".env.production", ".env.development")]
TOKEN_FILES = [os.path.join(d, ".vercel_deploy_token") for d in (ROOT, TD)]
# Files that legitimately hold the values: never scanned as leaks, never redacted.
SOURCE_FILES = {os.path.normcase(os.path.abspath(p)) for p in CREDENTIAL_TOML + ENV_FILES + TOKEN_FILES}

PATTERNS = {
    "jwt": re.compile(rb"eyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"),
    "vercel_blob_token": re.compile(rb"vercel_blob_rw_[A-Za-z0-9]{10,}"),
    "telegram_bot_token": re.compile(rb"\b\d{8,10}:[A-Za-z0-9_-]{30,}\b"),
    "private_key": re.compile(rb"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    # a quoted literal assigned to a secret-named key: push_key = "....", "CRON_SECRET": "...."
    "secret_assignment": re.compile(
        rb"(?i)\b(push_key|cron_secret|tender_push_key|blob_read_write_token|vapid_private[a-z_]*|"
        rb"tender_session_secret|tender_login_password)\b[\"']?\s*[:=]\s*[\"'][A-Za-z0-9+/_\-]{12,}[\"']"),
    # an .env-style line: CRON_SECRET=.... (unquoted, whole line), so code such as key=VARIABLE does not match
    "secret_env_line": re.compile(
        rb"(?im)^\s*(push_key|cron_secret|tender_push_key|blob_read_write_token|vapid_private[a-z_]*|"
        rb"tender_session_secret|tender_login_password)\s*=\s*[A-Za-z0-9+/_\-]{12,}\s*$"),
    "bearer_literal": re.compile(rb"Bearer\s+[A-Za-z0-9._\-]{24,}"),
}


def _walk(obj, path=()):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield from _walk(v, path + (str(k),))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from _walk(v, path + (str(i),))
    else:
        yield path, obj


def load():
    """Return {label: value} for every known credential value. Labels are safe to print; values are not."""
    found = {}
    for fp in CREDENTIAL_TOML:
        if not os.path.exists(fp):
            continue
        try:
            with open(fp, "rb") as f:
                data = tomllib.load(f)
        except Exception:
            continue
        for path, v in _walk(data):
            if path and SECRET_KEY.search(path[-1]) and isinstance(v, str) and len(v.strip()) >= MIN_LEN:
                found[f"{os.path.basename(fp)}:{'.'.join(path)}"] = v.strip()
    for fp in ENV_FILES:
        if not os.path.exists(fp):
            continue
        with open(fp, encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                v = v.strip().strip('"').strip("'")
                if len(v) >= MIN_LEN:
                    found[f"{os.path.basename(fp)}:{k.strip()}"] = v
    for fp in TOKEN_FILES:
        if os.path.exists(fp):
            with open(fp, encoding="utf-8", errors="replace") as f:
                v = f.read().strip()
            if len(v) >= MIN_LEN:
                found[os.path.basename(fp)] = v
    return found


def needles(values):
    """{search string: label}: every full value, plus a 16-character prefix and suffix of long values."""
    out = {}
    for label, v in values.items():
        out.setdefault(v, label)
        if len(v) >= 32:
            out.setdefault(v[:16], label)
            out.setdefault(v[-16:], label)
    return out


def scan_bytes(data, needle_map):
    """Return {detector: count} for one blob. Only counts leave this function."""
    hits = {}
    for needle, label in needle_map.items():
        n = data.count(needle.encode("utf-8"))
        if n:
            key = f"value:{label}"
            hits[key] = hits.get(key, 0) + n
    for name, rx in PATTERNS.items():
        n = len(rx.findall(data))
        if n:
            hits[f"pattern:{name}"] = n
    return hits


def is_source_file(path):
    return os.path.normcase(os.path.abspath(path)) in SOURCE_FILES
