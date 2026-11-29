"""The Phase 0 tools: secret detection (synthetic strings only), fixture scrubbing and the fixture TOML writer."""
import tomllib

import pytest

import make_fixtures as MF
import secrets_inventory as S

FAKE = "Zx9" + "q" * 29 + "TEST"  # synthetic 36-character value (>= 32, so fragments are searched too)
Q, FILLER = b'"', b"abcd" * 5  # positive cases are assembled at run time so this file never matches the pre-commit scan


@pytest.mark.parametrize("text,expected", [
    (b"push_key = " + Q + FILLER + Q, True),
    (Q + b"CRON_SECRET" + Q + b": " + Q + FILLER + Q, True),
    (b"CRON_SECRET=" + FILLER, True),
    (b"-----BEGIN RSA " + b"PRIVATE KEY-----", True),
    (b"   vapid_private_key=VAPID_PRIVATE,", False),
    (b'CRON_SECRET = os.environ.get("CRON_SECRET", "")', False),
    (b'push_key = cfg.get("push", {}).get("push_key", "")', False),
    (b'push_key = "[REDACTED]"', False),
    (b"CRON_SECRET=[REDACTED]", False),
])
def test_token_patterns(text, expected):
    assert bool(S.scan_bytes(text, {})) is expected


def test_value_scan_reports_labels_and_counts_only():
    needles = S.needles({"demo:secret": FAKE})
    assert set(needles) == {FAKE, FAKE[:16], FAKE[-16:]}
    hits = S.scan_bytes(f"a {FAKE} b {FAKE[:16]}".encode(), needles)  # one full leak plus one truncated leak
    assert set(hits) == {"value:demo:secret"} and hits["value:demo:secret"] >= 2
    assert FAKE not in repr(hits) and FAKE[:16] not in repr(hits)
    assert S.scan_bytes(b"nothing to see", needles) == {}


def test_credential_source_files_are_recognised():
    assert S.is_source_file(S.TD + "/config.toml")
    assert S.is_source_file(S.TD + "/.env.secrets")
    assert not S.is_source_file(S.ROOT + "/README.md")


def test_portal_page_scrubbing():
    page = ('<input type="hidden" name="tokenSecret" value="abc123secret"/>'
            '<input value="zzz999token" name="tokenSecret" type="hidden">'
            '<a href="/nicgep/app?component=x&amp;sp=S1234abcd&amp;session=T">t</a>')
    out = MF.TOKEN_A.sub(lambda m: m.group(1) + "SCRUBBED" + m.group(3), page)
    out = MF.TOKEN_B.sub(lambda m: m.group(1) + "SCRUBBED" + m.group(3), out)
    out = MF.SP.sub(lambda m: m.group(1) + "SCRUBBED", out)
    assert "abc123secret" not in out and "zzz999token" not in out and "S1234abcd" not in out
    assert out.count("SCRUBBED") == 3 and "session=T" in out


def test_fixture_toml_writer_round_trips():
    cfg = {"port": 8090, "gem": {"enabled": True, "keywords": ["a", "b \"q\""]},
           "notify": {"desktop": False, "deadlines": {"days_before": [7, 3, 1], "min_relevance": 25}},
           "stategep": {"portals": [{"name": "TN GeP", "base": "https://tntenders.gov.in"}]}}
    text = "\n".join(MF._toml(cfg)) + "\n"
    assert tomllib.loads(text) == cfg
