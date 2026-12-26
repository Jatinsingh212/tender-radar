"""Responses are compressed before they leave the server (2026-12-26). Vercel counts what the function sends to its CDN
as Fast Origin Transfer; the free plan includes 10 GB a month, and going over it blocked the site on 2026-12-25."""
import tenders as T


def _fill(n=300):
    con = T.db()
    for i in range(n):
        T.upsert(con, {"id": f"x:{i}", "source": "Test", "title": f"Consultancy study number {i} for the ministry",
                       "link": f"https://a.gov.in/{i}"}, now=1000 + i)
    con.commit()
    con.close()


def _wire_size(r):
    return r.num_bytes_downloaded  # what travelled, before httpx unpacked it


def test_the_tender_list_is_compressed(client):
    c, _ = client
    _fill()
    packed = c.get("/api/data", headers={"Accept-Encoding": "gzip"})
    plain = c.get("/api/data", headers={"Accept-Encoding": "identity"})
    assert packed.status_code == plain.status_code == 200
    assert packed.headers["content-encoding"] == "gzip" and "content-encoding" not in plain.headers
    assert len(packed.json()["opps"]) == len(plain.json()["opps"]) == 300
    assert _wire_size(packed) * 4 < len(plain.content)


def test_an_unchanged_list_still_answers_304_without_a_body(client):
    c, _ = client
    _fill(5)
    tag = c.get("/api/data", headers={"Accept-Encoding": "gzip"}).headers["etag"]
    again = c.get("/api/data", headers={"Accept-Encoding": "gzip", "If-None-Match": tag})
    assert again.status_code == 304 and again.content == b""


def test_the_page_is_compressed_and_keeps_its_security_headers(client):
    c, _ = client
    r = c.get("/", headers={"Accept-Encoding": "gzip"})
    assert r.status_code == 200 and r.headers["content-encoding"] == "gzip"
    assert r.headers["x-frame-options"] == "DENY" and r.headers["x-content-type-options"] == "nosniff"
    assert "Tender Radar" in r.text
