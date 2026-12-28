"""The state behind the page's State filter: the stored place, else the state portal the tender came from."""
import tomllib

import pytest
import tenders as T
from conftest import TD


@pytest.mark.parametrize("row, state", [
    ({"source": "Arunachal GeP", "location": ""}, "Arunachal Pradesh"),   # the owner's screenshot of 2026-12-28
    ({"source": "JK GeP", "location": None}, "Jammu and Kashmir"),
    ({"source": "Nagaland GeP", "location": "Nagaland"}, "Nagaland"),
    ({"source": "WB GeP", "location": "Assam"}, "Assam"),                 # what the notice says comes first
    ({"source": "CPPP", "location": "Pune"}, "Maharashtra"),
    ({"source": "World Bank", "location": "India"}, ""),
    ({"source": "GeM", "location": ""}, ""),
    ({}, ""),
])
def test_state_of(row, state):
    assert T.state_of(row) == state


@pytest.mark.skipif(not (TD / "config.toml").exists(), reason="config.toml is kept out of the repository")
def test_every_state_portal_names_its_state():
    cfg = tomllib.loads((TD / "config.toml").read_text(encoding="utf-8"))
    names = [p["name"] for p in cfg["stategep"]["portals"] if p["name"].endswith(" GeP")]
    assert len(names) > 20 and [n for n in names if not T.state_of({"source": n})] == []
